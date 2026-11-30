"""Evaluate two layouts with matched B-group congestion settings."""

import argparse
import math
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import product
from pathlib import Path
from statistics import mean


HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "congestion_abc_20261126"
HIGH = HERE.parent / "high_fleet_b_20261126"
sys.path[:0] = [str(PRIOR), str(HIGH)]
from run_matrix import (HEADER, ROOT, eligible_tracks, freeze_config, read_json,
                        run_case, sha256, write_json, write_table)
from run_high_fleet import audit_trace


CARS = (48, 60, 64)
WEIGHTS = (0.0, 0.75, 1.5)
SEEDS = (419, 521, 631, 743)
MODIFIED = HERE / "layout_parallel_oneway.txt"
MODIFIED_GRID = HERE / "layout_parallel_oneway_grid.csv"
PARAMETERS = {"batches": 1200, "speed_m_s": 0.8, "horizon_s": 28800.0,
              "battery_wh": 600.0, "window_s": 30.0, "occupancy_bin_s": 60.0}
METRICS = (
    "finished", "throughput_batches_h", "road_approach_wait_s", "road_wait_per_batch_s",
    "distance_per_batch_m", "road_peak_occupancy", "road_density_veh_per_m",
    "spatial_sd_road_occupancy", "waiting_s", "moving_s", "route_refusals",
)



def inputs(binary):
    if not binary.is_file():
        raise FileNotFoundError(f"Build pv_agv first: {binary}")
    layouts = {
        "original": (ROOT / "layout_three_lines.txt", ROOT / "layout_three_lines_grid.csv"),
        "modified": (MODIFIED, MODIFIED_GRID),
    }
    geometry = {name: eligible_tracks(grid) for name, (_, grid) in layouts.items()}
    for name, tracks in geometry.items():
        if not tracks:
            raise ValueError(f"No public roads in {name} layout")
    return layouts, geometry


def validate_case(folder, row, binary, layout, cars, weight, seed):
    expected = [str(binary), str(layout), "full", str(cars), str(PARAMETERS["batches"]),
                str(PARAMETERS["speed_m_s"]), str(seed)]
    command = read_json(folder / "command.json")
    if command[:7] != expected:
        raise ValueError(f"Simulator or positional parameters differ: {folder}")
    trace = folder / "traffic.csv"
    options = dict(option.split("=", 1) for option in command[7:])
    if len(options) != len(command) - 7:
        raise ValueError(f"Duplicate simulator flags: {folder}")
    if Path(options.pop("--traffic-csv")) != trace:
        raise ValueError(f"Trace path differs: {folder}")
    if float(options.pop("--horizon")) != PARAMETERS["horizon_s"]:
        raise ValueError(f"Horizon differs: {folder}")
    if float(options.pop("--battery-wh")) != PARAMETERS["battery_wh"]:
        raise ValueError(f"Battery differs: {folder}")
    if (float(options.pop("--congestion-weight", 0)) != weight or
        float(options.pop("--congestion-window", PARAMETERS["window_s"])) != PARAMETERS["window_s"] or
        options):
        raise ValueError(f"Congestion or simulator flags differ: {folder}")
    if (row["mode"] != "full" or int(row["cars"]) != cars or int(row["seed"]) != seed or
        int(row["batches"]) != PARAMETERS["batches"] or float(row["speed"]) != PARAMETERS["speed_m_s"]):
        raise ValueError(f"Simulator summary parameters differ: {folder}")
    fields = (folder / "stdout.txt").read_text(encoding="utf-8").strip().split(",")
    if len(fields) != len(HEADER) or any(
        str(row[key]) != value for key, value in zip(HEADER, fields)
    ):
        raise ValueError(f"Raw stdout and cached summary differ: {folder}")
    if sha256(trace) != row["traffic_sha256"]:
        raise ValueError(f"Traffic trace hash differs: {trace}")
    return trace


def execute(case, out, binary, layouts, geometry, timeout):
    name, cars, weight, seed = case
    layout, grid = layouts[name]
    tracks = geometry[name]
    group = out / name / f"weight_{weight:g}"
    group.mkdir(parents=True, exist_ok=True)
    config = {**PARAMETERS, "binary": str(binary), "layout": str(layout), "weight": weight,
              "gate_track": None, "headway_s": 0.0}
    row = run_case(config, group, ("B", cars, seed), tracks, timeout)
    folder = group / f"B_{cars}_{seed}"
    origin = "simulated"
    trace = validate_case(folder, row, binary, layout, cars, weight, seed)
    finished = int(row["finished"])
    valid = (finished > 0 and abs(float(row["makespan_s"]) - PARAMETERS["horizon_s"]) < 0.001
             and all(int(row[key]) == 0 for key in
                     ("reservation_conflicts", "stalls", "deadlock_events", "exit_code")))
    metrics = audit_trace(trace, tracks, row)
    return {
        "layout": name, "weight": weight, "origin": origin, "valid": int(valid),
        "grid_path": str(grid), "traffic_path": str(trace), "command_path": str(folder / "command.json"),
        "road_length_m": sum(math.dist(*track["endpoints"]) for track in tracks.values()),
        "road_wait_per_batch_s": float(row["road_approach_wait_s"]) / finished if finished else "",
        "distance_per_batch_m": float(row["moving_s"]) * PARAMETERS["speed_m_s"] / finished
                                if finished else "",
        **row, **metrics,
    }


def compare(rows, out):
    index = {(r["layout"], int(r["cars"]), r["weight"], int(r["seed"])): r for r in rows}
    pairs, summary = [], []
    for cars, weight in product(CARS, WEIGHTS):
        group = []
        for seed in SEEDS:
            identity = (cars, weight, seed)
            original = index.get(("original", *identity))
            modified = index.get(("modified", *identity))
            valid = bool(original and modified and original["valid"] and modified["valid"])
            pair = {"cars": cars, "weight": weight, "seed": seed, "valid_pair": int(valid)}
            for metric in METRICS:
                pair[f"{metric}_original"] = float(original[metric]) if original and original["valid"] else ""
                pair[f"{metric}_modified"] = float(modified[metric]) if modified and modified["valid"] else ""
                pair[f"{metric}_delta"] = float(modified[metric]) - float(original[metric]) if valid else ""
            pairs.append(pair)
            if valid:
                group.append(pair)
        combined = {"cars": cars, "weight": weight, "pairs": len(group), "planned_pairs": len(SEEDS)}
        for metric in METRICS:
            for side in ("original", "modified", "delta"):
                key = f"{metric}_{side}"
                combined[key] = mean(row[key] for row in group) if group else ""
            deltas = [row[f"{metric}_delta"] for row in group]
            combined[f"{metric}_delta_min"] = min(deltas) if group else ""
            combined[f"{metric}_delta_max"] = max(deltas) if group else ""
        summary.append(combined)
    write_table(out / "paired.csv", pairs)
    write_table(out / "paired_summary.csv", summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True, help="Built pv_agv executable")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--out", type=Path, default=HERE / "results")
    args = parser.parse_args()
    if min(args.jobs, args.timeout) < 1:
        parser.error("jobs and timeout must be positive")
    out = args.out.resolve()
    binary = args.binary.resolve()
    layouts, geometry = inputs(binary)
    cases = [(name, cars, weight, seed) for cars, weight, seed in product(CARS, WEIGHTS, SEEDS)
             for name in ("modified", "original")]
    freeze_config(out, {
        **PARAMETERS, "binary": str(binary), "binary_sha256": sha256(binary),
        "layouts": {name: {"path": str(layout), "sha256": sha256(layout),
                           "grid_path": str(grid), "grid_sha256": sha256(grid)}
                    for name, (layout, grid) in layouts.items()},
        "cars": list(CARS), "weights": list(WEIGHTS), "seeds": list(SEEDS),
        "runner_sha256": sha256(Path(__file__)),
        "case_runner_sha256": sha256(PRIOR / "run_matrix.py"),
        "trace_audit_sha256": sha256(HIGH / "run_high_fleet.py"),
        "paired_delta": "modified minus original",
    })
    results, failed = [], []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(execute, case, out, binary, layouts, geometry,
                               args.timeout): case for case in cases}
        for future in as_completed(futures):
            name, cars, weight, seed = futures[future]
            try:
                row = future.result()
            except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as err:
                failed.append({"layout": name, "cars": cars, "weight": weight,
                               "seed": seed, "error": str(err)})
                print(f"{name} {cars} {weight:g} {seed}: {err}", file=sys.stderr, flush=True)
            else:
                results.append(row)
                print(f"{len(results)}/{len(cases)} {name} {cars} {weight:g} {seed}: "
                      f"{row['finished']} finished, {row['origin']}, valid={row['valid']}", flush=True)
            write_json(out / "progress.json", {"planned": len(cases), "collected": len(results),
                                                "exceptions": len(failed)})
    results.sort(key=lambda r: (int(r["cars"]), r["weight"], int(r["seed"]), r["layout"]))
    write_table(out / "runs.csv", results)
    compare(results, out)
    valid = sum(row["valid"] for row in results)
    write_json(out / "status.json", {"planned": len(cases), "collected": len(results), "valid": valid,
                                     "reused": sum(row["origin"] == "reused" for row in results),
                                     "simulated": sum(row["origin"] == "simulated" for row in results),
                                     "failed": failed})
    print(f"Completed {len(results)}/{len(cases)} cases, {valid} valid.", flush=True)
    if valid != len(cases):
        raise SystemExit("Some cases failed or were invalid; see results/status.json")


if __name__ == "__main__":
    main()
