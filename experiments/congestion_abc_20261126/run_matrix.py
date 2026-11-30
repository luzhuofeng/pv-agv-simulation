"""Run paired congestion experiments. Use pilot, formal, then analysis."""

import argparse
import csv
import hashlib
import json
import math
import os
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import product
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from run_experiments import HEADER


def write_json(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_table(path, rows):
    if not rows:
        return
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(path)


def eligible_tracks(grid):
    """Exclude parking, device berths, and any edge attached to them."""
    with grid.open(encoding="utf-8-sig", newline="") as handle:
        nodes = {int(r["node"]): r for r in csv.DictReader(handle) if int(r["node"]) >= 0}
    tracks = {}
    for node, row in nodes.items():
        for direction in ("north", "east", "south", "west"):
            other = int(row[direction])
            track = int(row[f"{direction}_track"])
            if other < 0 or track < 0 or row["kind"] != "road" or nodes[other]["kind"] != "road":
                continue
            if track not in tracks:
                tracks[track] = {"track": track, "endpoints": sorted([
                    [int(nodes[n]["x"]), int(nodes[n]["y"])] for n in (node, other)
                ]), "directions": 0}
            tracks[track]["directions"] += 1
    return tracks


def traffic_stats(path, end_time, tracks, gate, headway, bin_seconds):
    by_track = defaultdict(lambda: {"entries": 0, "occupied_s": 0.0, "approach_wait_s": 0.0})
    bins = defaultdict(float)
    gate_starts = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"track", "begin_s", "end_s", "wait_s"}
        if not required <= set(reader.fieldnames or []):
            raise ValueError(f"Missing traffic fields in {path}")
        for record in reader:
            track = int(record["track"])
            begin, end, wait = (float(record[key]) for key in ("begin_s", "end_s", "wait_s"))
            if not all(map(math.isfinite, (begin, end, wait))) or begin < 0 or end < begin or wait < 0:
                raise ValueError(f"Invalid traffic interval in {path}: {record}")
            if end > end_time + 0.002:
                raise ValueError(f"Traffic exceeds observation horizon in {path}: {record}")
            end = min(end_time, end)
            if end <= begin:
                continue
            if track == gate:
                gate_starts.append(begin)
            summary = by_track[track]
            summary["entries"] += 1
            summary["occupied_s"] += end - begin
            summary["approach_wait_s"] += wait
            if track not in tracks:
                continue
            first = int(begin // bin_seconds)
            last = int(end // bin_seconds)
            for index in range(first, last + 1):
                overlap = min(end, (index + 1) * bin_seconds) - max(begin, index * bin_seconds)
                if overlap > 0:
                    bins[track, index] += overlap
    gate_starts.sort()
    gaps = [later - earlier for earlier, later in zip(gate_starts, gate_starts[1:])]
    violations = sum(gap < headway - 0.002 for gap in gaps) if headway else 0
    hotspots = {track: 0.0 for track in tracks}
    peak = 0.0
    for (track, index), occupied in bins.items():
        width = min(bin_seconds, end_time - index * bin_seconds)
        # Use complete periods to avoid overstating intensity in a brief final partial bin.
        if width + 0.0001 < bin_seconds:
            continue
        ratio = occupied / width
        if ratio > 1.002:
            raise ValueError(f"Road track {track} exceeds single capacity in {path}")
        peak = max(peak, min(1.0, ratio))
        if ratio >= 0.8:
            hotspots[track] += width
    gate_stat = by_track.get(gate, {})
    metrics = {
        "road_peak_occupancy": peak,
        "road_high_occupancy_track_s": sum(hotspots.values()),
        "road_approach_wait_s": sum(by_track[t]["approach_wait_s"] for t in by_track if t in tracks),
        "gate_entries": gate_stat.get("entries", 0),
        "gate_occupied_s": gate_stat.get("occupied_s", 0.0),
        "gate_approach_wait_s": gate_stat.get("approach_wait_s", 0.0),
        "gate_high_occupancy_s": hotspots.get(gate, 0.0),
        "gate_min_entry_gap_s": min(gaps) if gaps else "",
        "gate_headway_violations": violations,
    }
    return metrics, by_track, hotspots


def freeze_config(stage, config):
    stage.mkdir(parents=True, exist_ok=True)
    path = stage / "config.json"
    if path.exists() and read_json(path) != config:
        raise ValueError(f"Experiment settings differ from {path}; use a new --out")
    if not path.exists():
        write_json(path, config)


def run_case(config, stage, case, tracks, timeout):
    variant, cars, seed = case
    folder = stage / f"{variant}_{cars}_{seed}"
    folder.mkdir(exist_ok=True)
    result_path = folder / "result.json"
    traffic = folder / "traffic.csv"
    if result_path.exists():
        cached = read_json(result_path)
        if traffic.exists() and cached["traffic_sha256"] == sha256(traffic):
            return cached
    command = [config["binary"], config["layout"], "full", str(cars), str(config["batches"]),
               str(config["speed_m_s"]), str(seed), f"--horizon={config['horizon_s']}",
               f"--battery-wh={config['battery_wh']}", f"--traffic-csv={traffic}"]
    if variant in ("B", "C"):
        command.extend((f"--congestion-weight={config['weight']}",
                        f"--congestion-window={config['window_s']}"))
    gate = config["gate_track"]
    headway = config["headway_s"] if variant == "C" else 0.0
    if variant == "C":
        command.extend((f"--entry-track={gate}", f"--entry-headway={headway}"))
    write_json(folder / "command.json", command)
    started = time.perf_counter()
    with (folder / "stdout.txt").open("wb") as stdout, (folder / "stderr.txt").open("wb") as stderr:
        result = subprocess.run(command, cwd=ROOT, stdout=stdout, stderr=stderr, timeout=timeout)
    wall = time.perf_counter() - started
    lines = (folder / "stdout.txt").read_text(encoding="utf-8").strip().splitlines()
    fields = lines[-1].split(",") if lines else []
    if result.returncode not in (0, 1) or len(fields) != len(HEADER):
        raise RuntimeError(f"{case}: exit {result.returncode}, {len(fields)} stdout fields; see {folder}")
    row = dict(zip(HEADER, fields))
    if (row["mode"], int(row["cars"]), int(row["seed"])) != ("full", cars, seed):
        raise ValueError(f"Unexpected stdout identity for {case}: see {folder}")
    metrics, _, _ = traffic_stats(traffic, float(row["makespan_s"]), tracks, gate, headway,
                                  config["occupancy_bin_s"])
    data = {"variant": variant, **row, **metrics, "exit_code": result.returncode,
            "wall_s": round(wall, 4), "traffic_sha256": sha256(traffic)}
    write_json(result_path, data)
    return data


def run_stage(config, stage, tracks, jobs, timeout):
    freeze_config(stage, config)
    cases = list(product(config["variants"], config["cars"], config["seeds"]))
    results, failures = [], []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        tasks = {pool.submit(run_case, config, stage, case, tracks, timeout): case for case in cases}
        for task in as_completed(tasks):
            try:
                row = task.result()
                results.append(row)
                print(f"{row['variant']} {row['cars']} cars seed {row['seed']}: "
                      f"{row['finished']} finished in {row['wall_s']:.2f}s wall "
                      f"(exit {row['exit_code']})", flush=True)
            except (OSError, ValueError, subprocess.SubprocessError, RuntimeError) as exc:
                failures.append({"case": list(tasks[task]), "error": str(exc)})
                print(f"{tasks[task]}: {exc}", file=sys.stderr, flush=True)
    results.sort(key=lambda r: (int(r["cars"]), int(r["seed"]), r["variant"]))
    write_table(stage / "runs.csv", results)
    write_json(stage / "status.json", {"planned": len(cases), "collected": len(results), "failed": failures})
    if failures:
        raise RuntimeError(f"{len(failures)} experiment runs failed. See {stage / 'status.json'}")
    return results


def choose_gate(stage, config, results, tracks, explicit):
    # Compare simulated hours on the same scale, then average scenarios equally.
    observed = defaultdict(list)
    valid = [r for r in results if int(r["exit_code"]) == 0 and float(r["makespan_s"]) > 0]
    if not valid:
        raise RuntimeError("No valid pilot runs are available for gate selection")
    for row in valid:
        duration = float(row["makespan_s"])
        _, by_track, hotspots = traffic_stats(stage / f"A_{row['cars']}_{row['seed']}" / "traffic.csv",
                                                duration, tracks, None, 0, config["occupancy_bin_s"])
        for track in tracks:
            data = by_track.get(track, {})
            observed[track].append((data.get("approach_wait_s", 0.0) * 3600 / duration,
                                    data.get("occupied_s", 0.0) / duration,
                                    hotspots[track] / duration,
                                    data.get("entries", 0)))
    ranking = []
    for track, samples in observed.items():
        if sum(row[3] > 0 for row in samples) < len(valid):
            continue
        ranking.append({**tracks[track], "pilot_runs": len(valid),
                        "runs_with_wait": sum(row[0] > 0 for row in samples),
                        "mean_wait_s_per_hour": statistics.mean(row[0] for row in samples),
                        "mean_occupancy": statistics.mean(row[1] for row in samples),
                        "mean_high_occupancy_fraction": statistics.mean(row[2] for row in samples),
                        "entries": sum(row[3] for row in samples)})
    ranking.sort(key=lambda r: (-r["runs_with_wait"], -r["mean_wait_s_per_hour"],
                               -r["mean_occupancy"], r["track"]))
    write_table(stage / "track_ranking.csv", ranking)
    selected = next((r for r in ranking if r["track"] == explicit), None) if explicit is not None else (
        ranking[0] if ranking else None)
    if selected is None:
        raise ValueError("Entry track must be a road-to-road resource used by all valid pilot cases")
    gate = {**selected, "selection": "explicit" if explicit is not None else "pilot ranking",
            "pilot_seeds": config["seeds"], "planned_pilot_runs": len(results),
            "binary_sha256": config["binary_sha256"], "layout_sha256": config["layout_sha256"],
            "grid_sha256": config["grid_sha256"]}
    write_json(stage / "gate.json", gate)
    print(f"Pilot gate: physical track {selected['track']} endpoints {selected['endpoints']}", flush=True)


def analyze(stage):
    with (stage / "runs.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    by_case = {(int(r["cars"]), int(r["seed"]), r["variant"]): r for r in rows}
    if len(rows) != len(by_case):
        raise ValueError("Duplicate formal case identity")
    config = read_json(stage / "config.json")
    expected = set(product(config["cars"], config["seeds"], config["variants"]))
    if set(by_case) != expected:
        raise ValueError("Formal runs do not cover the frozen experiment matrix")
    measures = ("finished", "throughput_batches_h", "moving_s", "waiting_s", "diffusion_starved_s",
                "diffusion_blocked_s", "road_approach_wait_s", "road_high_occupancy_track_s",
                "gate_entries", "gate_occupied_s", "gate_approach_wait_s", "gate_high_occupancy_s",
                "route_refusals", "charge_starts", "battery_plan_refusals", "wall_s")
    paired = []
    for cars, seed in product(config["cars"], config["seeds"]):
        for control, variant in (("A", "B"), ("B", "C"), ("A", "C")):
            a, b = by_case[cars, seed, control], by_case[cars, seed, variant]
            valid = (a["exit_code"] == b["exit_code"] == "0"
                     and all(float(r[key]) == 0 for r in (a, b) for key in
                             ("reservation_conflicts", "stalls", "deadlock_events", "gate_headway_violations")))
            paired.append({"cars": cars, "seed": seed, "comparison": f"{variant}-{control}",
                           "valid_pair": int(valid),
                           **{m: float(b[m]) - float(a[m]) for m in measures}})
    summary = []
    for cars, comparison in product(config["cars"], ("B-A", "C-B", "C-A")):
        group = [r for r in paired if r["cars"] == cars and r["comparison"] == comparison]
        valid = [r for r in group if r["valid_pair"]]
        for metric in measures:
            values = [r[metric] for r in valid]
            summary.append({"cars": cars, "comparison": comparison, "metric": metric,
                            "total_pairs": len(group), "valid_pairs": len(valid),
                            "mean_delta": statistics.mean(values) if values else "",
                            "min_delta": min(values) if values else "", "max_delta": max(values) if values else ""})
    write_table(stage / "paired.csv", paired)
    write_table(stage / "paired_summary.csv", summary)
    write_json(stage / "validity.json", {
        "runs": len(rows), "invalid_runs": [
            {k: r[k] for k in ("variant", "cars", "seed", "exit_code", "reservation_conflicts",
                               "stalls", "deadlock_events", "gate_headway_violations")}
            for r in rows if r["exit_code"] != "0" or any(float(r[k]) for k in
                ("reservation_conflicts", "stalls", "deadlock_events", "gate_headway_violations"))],
        "valid_pairs": sum(r["valid_pair"] for r in paired), "total_pairs": len(paired),
        "note": "Mean deltas use paired valid runs only. Invalid runs and every raw result remain in runs.csv."})


def main():
    binary_name = "pv_agv.exe" if os.name == "nt" else "pv_agv"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("pilot", "formal", "analysis"), required=True)
    parser.add_argument("--binary", type=Path, default=ROOT / "build_congestion_abc" / binary_name)
    parser.add_argument("--out", type=Path, default=HERE / "results")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--cars", nargs="+", type=int, default=[12, 30, 48])
    parser.add_argument("--pilot-seeds", nargs="+", type=int, default=[17, 42])
    parser.add_argument("--formal-seeds", nargs="+", type=int, default=[83, 127, 251, 307])
    parser.add_argument("--batches", type=int, default=1200)
    parser.add_argument("--horizon", type=float, default=28800.0)
    parser.add_argument("--battery-wh", type=float, default=600.0)
    parser.add_argument("--speed", type=float, default=0.8)
    parser.add_argument("--weight", type=float, default=2.0, help="dimensionless occupancy multiplier")
    parser.add_argument("--window", type=float, default=30.0)
    parser.add_argument("--headway", type=float, default=2.5)
    parser.add_argument("--entry-track", type=int, help="override pilot ranking with a used public track")
    parser.add_argument("--occupancy-bin", type=float, default=60.0)
    args = parser.parse_args()
    out = args.out.resolve()
    if args.stage == "analysis":
        analyze(out / "formal")
        return
    quantities = (args.horizon, args.battery_wh, args.speed, args.weight, args.window,
                  args.headway, args.occupancy_bin)
    if (not all(math.isfinite(x) and x > 0 for x in quantities) or
            min(args.jobs, args.timeout, args.batches, *args.cars) <= 0 or
            any(len(a) != len(set(a)) for a in (args.cars, args.pilot_seeds, args.formal_seeds)) or
            set(args.pilot_seeds) & set(args.formal_seeds)):
        parser.error("Use positive finite settings, unique fleet sizes and disjoint pilot/formal seeds")
    binary = args.binary.resolve()
    layout = ROOT / "layout_three_lines.txt"
    grid = ROOT / "layout_three_lines_grid.csv"
    if not binary.is_file():
        parser.error(f"Simulator not found: {binary}")
    tracks = eligible_tracks(grid)
    config = {"binary": str(binary), "binary_sha256": sha256(binary), "layout": str(layout),
              "layout_sha256": sha256(layout), "grid_sha256": sha256(grid), "runner_sha256": sha256(Path(__file__)),
              "cars": args.cars, "batches": args.batches, "speed_m_s": args.speed,
              "horizon_s": args.horizon, "battery_wh": args.battery_wh,
              "occupancy_bin_s": args.occupancy_bin, "style": "fixed-horizon production shift",
              "weight": args.weight, "window_s": args.window, "headway_s": args.headway}
    if args.stage == "pilot":
        stage = out / "pilot"
        config.update(variants=["A"], seeds=args.pilot_seeds, gate_track=None,
                      explicit_gate_track=args.entry_track)
        results = run_stage(config, stage, tracks, args.jobs, args.timeout)
        choose_gate(stage, config, results, tracks, args.entry_track)
    else:
        gate = read_json(out / "pilot" / "gate.json")
        pilot = read_json(out / "pilot" / "config.json")
        shared = ("binary_sha256", "layout_sha256", "grid_sha256", "runner_sha256", "cars", "batches",
                  "speed_m_s", "horizon_s", "battery_wh", "occupancy_bin_s", "weight", "window_s", "headway_s")
        if (any(config[k] != pilot[k] for k in shared) or set(args.formal_seeds) & set(gate["pilot_seeds"])
                or args.entry_track not in (None, gate["track"])):
            parser.error("Formal matrix differs from frozen pilot inputs or reuses pilot seeds")
        stage = out / "formal"
        config.update(variants=["A", "B", "C"], seeds=args.formal_seeds, gate_track=gate["track"],
                      gate_sha256=sha256(out / "pilot" / "gate.json"))
        run_stage(config, stage, tracks, args.jobs, args.timeout)
        analyze(stage)


if __name__ == "__main__":
    main()
