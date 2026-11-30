"""Run the paired high-fleet B-group congestion-weight experiment."""

import argparse
import csv
import math
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import product
from pathlib import Path
from statistics import mean, pstdev


HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "congestion_abc_20261126"
sys.path.insert(0, str(PRIOR))
from run_matrix import (
    ROOT, eligible_tracks, freeze_config, read_json, run_case, sha256, write_json, write_table,
)
from sweep_weight import case_valid, compare, selection


CARS = (56, 60, 64)
SCREEN_WEIGHTS = (0, 0.25, 0.5, 0.75, 1, 1.5, 2, 4, 8)
SEEDS = {"screen": (83, 127, 251), "holdout": (419, 521, 631, 743)}
FIXED = {"batches": 1200, "speed_m_s": 0.8, "horizon_s": 28800.0,
         "battery_wh": 600.0, "occupancy_bin_s": 60.0, "window_s": 30.0}


def inputs():
    frozen = read_json(PRIOR / "results" / "formal" / "config.json")
    grid = ROOT / "layout_three_lines_grid.csv"
    paths = {"binary": Path(frozen["binary"]), "layout": Path(frozen["layout"]), "grid": grid}
    for name, path in paths.items():
        if sha256(path) != frozen[name + "_sha256"]:
            raise ValueError(f"{name} changed since the previous B-group experiment")
    if any(frozen[key] != value for key, value in FIXED.items()):
        raise ValueError("The frozen scenario settings differ from this experiment")
    if sha256(PRIOR / "run_matrix.py") != frozen["runner_sha256"]:
        raise ValueError("The frozen simulation runner changed")
    return frozen, eligible_tracks(grid)


def audit_trace(path, tracks, row):
    occupied = defaultdict(float)
    intervals = defaultdict(list)
    wait = 0.0
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream)
        if next(reader) != ["track", "begin_s", "end_s", "wait_s"]:
            raise ValueError(f"Unexpected traffic CSV header in {path}")
        for track, begin, end, delay in reader:
            track, begin, end = int(track), float(begin), float(end)
            if end <= begin:
                continue
            intervals[track].append((begin, end))
            if track in tracks:
                occupied[track] += end - begin
                wait += float(delay)
    if abs(wait - float(row["road_approach_wait_s"])) > 1e-6:
        raise ValueError(f"Road-wait cross-check failed for {path}")
    for track, moves in intervals.items():
        moves.sort()
        if any(a[1] > b[0] + 2e-6 for a, b in zip(moves, moves[1:])):
            raise ValueError(f"Overlapping executed movements on track {track} in {path}")
    duration = float(row["makespan_s"])
    length_m = sum(math.dist(*track["endpoints"]) for track in tracks.values())
    return {
        "road_density_veh_per_m": sum(occupied.values()) / (duration * length_m),
        "spatial_sd_road_occupancy": pstdev(occupied[track] / duration for track in tracks),
    }


def execute(config, stage, case, tracks, timeout):
    cars, weight, seed = case
    group = stage / f"weight_{weight:g}"
    group.mkdir(exist_ok=True)
    row = run_case(dict(config, weight=weight, gate_track=None, headway_s=0),
                   group, ("B", cars, seed), tracks, timeout)
    raw = group / f"B_{cars}_{seed}"
    audit_path = raw / "trace_audit.json"
    cache = read_json(audit_path) if audit_path.exists() else {}
    if cache.get("traffic_sha256") != row["traffic_sha256"]:
        metrics = audit_trace(raw / "traffic.csv", tracks, row)
        cache = {"traffic_sha256": row["traffic_sha256"], "metrics": metrics}
        write_json(audit_path, cache)
    return {"weight": weight, **row, **cache["metrics"]}


def assess(rows):
    summary = compare(rows)
    by_case = {(int(row["cars"]), row["weight"], int(row["seed"])): row for row in rows}
    for record in summary:
        cars, weight = record["cars"], record["weight"]
        pairs = [(row, by_case[cars, 0, seed])
                 for (count, w, seed), row in by_case.items() if (count, w) == (cars, weight)]
        pairs = [(row, baseline) for row, baseline in pairs
                 if case_valid(row) and case_valid(baseline)]
        for metric in ("road_density_veh_per_m", "spatial_sd_road_occupancy"):
            record[metric] = mean(row[metric] for row, _ in pairs) if pairs else ""
            record[metric + "_delta"] = (
                mean(row[metric] - baseline[metric] for row, baseline in pairs) if pairs else ""
            )
    return summary


def run(stage_name, out, config, tracks, jobs, timeout):
    weights = {cars: SCREEN_WEIGHTS for cars in CARS}
    if stage_name == "holdout":
        chosen = read_json(out / "screen" / "selection.json")
        for cars in CARS:
            row = chosen[str(cars)]
            winner = row["winner"]
            candidate = row["alternative"] if winner in (0, 0.75) else winner
            weights[cars] = tuple(sorted({0, 0.75, candidate}))
    stage = out / stage_name
    cases = [(cars, weight, seed) for cars in CARS
             for weight, seed in product(weights[cars], SEEDS[stage_name])]
    freeze_config(stage, {
        **{key: config[key] for key in ("binary", "layout", "binary_sha256", "layout_sha256",
                                        "grid_sha256", "runner_sha256", *FIXED)},
        "sweep_sha256": sha256(Path(__file__)),
        "selection_helper_sha256": sha256(PRIOR / "sweep_weight.py"),
        "weights_by_cars": {str(cars): list(values) for cars, values in weights.items()},
        "seeds": list(SEEDS[stage_name]), "entry_headway_s": 0,
        "selection_rule": "all pairs valid, mean finished >= weight 0, then lowest road wait per batch",
    })
    rows, failed = [], []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(execute, config, stage, case, tracks, timeout): case for case in cases}
        for future in as_completed(futures):
            cars, weight, seed = futures[future]
            try:
                row = future.result()
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                failed.append({"cars": cars, "weight": weight, "seed": seed, "error": str(exc)})
                print(f"{cars} cars, weight {weight:g}, seed {seed}: {exc}", file=sys.stderr, flush=True)
                continue
            rows.append(row)
            print(f"{stage_name} {len(rows)}/{len(cases)} | {cars} cars, weight {weight:g}, "
                  f"seed {seed}: {row['finished']} batches, exit {row['exit_code']}", flush=True)
    rows.sort(key=lambda row: (int(row["cars"]), row["weight"], int(row["seed"])))
    invalid = [{key: row[key] for key in ("cars", "weight", "seed", "exit_code", "makespan_s",
                                         "reservation_conflicts", "stalls", "deadlock_events")}
               for row in rows if not case_valid(row)]
    write_table(stage / "runs.csv", rows)
    write_json(stage / "status.json", {"planned": len(cases), "collected": len(rows),
                                      "valid": len(rows) - len(invalid), "failed": failed,
                                      "invalid": invalid})
    if failed:
        raise RuntimeError(f"{len(failed)} runs failed; see {stage / 'status.json'}")
    summary = assess(rows)
    write_table(stage / "summary.csv", summary)
    decisions = {}
    for cars in CARS:
        fleet = [row for row in summary if row["cars"] == cars]
        baseline = next(row for row in fleet if row["weight"] == 0)
        if baseline["valid_pairs"] != len(SEEDS[stage_name]):
            raise ValueError(f"{cars} cars baseline has invalid runs")
        winner, _ = selection(fleet)
        alternatives = [row for row in fleet if row["weight"] not in (0, 0.75)
                        and row["valid_pairs"] == len(SEEDS[stage_name])]
        if stage_name == "screen" and not alternatives:
            raise ValueError(f"No valid positive alternatives for {cars} cars")
        if alternatives:
            alt_winner, alt_fallback = selection([baseline, *alternatives])
            alternative = alt_winner or alt_fallback
        else:
            alternative = None
        decisions[str(cars)] = {"winner": winner, "alternative": alternative}
    write_json(stage / "selection.json", decisions)
    print(f"{stage_name}: {len(rows) - len(invalid)}/{len(cases)} valid", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("screen", "holdout", "all"), default="all")
    parser.add_argument("--out", type=Path, default=HERE / "results")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=240)
    args = parser.parse_args()
    if min(args.jobs, args.timeout) < 1:
        parser.error("jobs and timeout must be positive")
    config, tracks = inputs()
    stages = ("screen", "holdout") if args.stage == "all" else (args.stage,)
    for name in stages:
        run(name, args.out.resolve(), config, tracks, args.jobs, args.timeout)


if __name__ == "__main__":
    main()
