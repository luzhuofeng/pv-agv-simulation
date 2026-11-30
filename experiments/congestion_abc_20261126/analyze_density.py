"""Independently audit and summarize the frozen formal experiment."""

import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

from run_matrix import eligible_tracks, sha256


HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def analyze():
    formal = RESULTS / "formal"
    config = json.loads((formal / "config.json").read_text(encoding="utf-8"))
    for name in ("binary", "layout"):
        assert sha256(Path(config[name])) == config[f"{name}_sha256"], name
    grid = Path(config["layout"]).with_name("layout_three_lines_grid.csv")
    assert sha256(grid) == config["grid_sha256"]
    public_tracks = eligible_tracks(grid)
    # The layout defines each physical edge as one metre.
    public_length_m = len(public_tracks)
    groups = defaultdict(dict)
    for row in rows(formal / "runs.csv"):
        key = (int(row["cars"]), int(row["seed"]))
        variant = row["variant"]
        assert variant not in groups[key], (key, variant)
        case = formal / f"{variant}_{key[0]}_{key[1]}"
        assert sha256(case / "traffic.csv") == row["traffic_sha256"], case
        row["valid"] = (
            all(row[field] == "0" for field in ("exit_code", "reservation_conflicts", "stalls",
                                               "deadlock_events", "gate_headway_violations"))
            and abs(float(row["makespan_s"]) - config["horizon_s"]) < 0.001
        )
        occupied = defaultdict(float)
        intervals = defaultdict(list)
        for move in rows(case / "traffic.csv"):
            track = int(move["track"])
            begin, end = float(move["begin_s"]), float(move["end_s"])
            occupied[track] += end - begin
            intervals[track].append((begin, end))
        for track, movements in intervals.items():
            movements.sort()
            assert all(a[1] <= b[0] + 2e-6 for a, b in zip(movements, movements[1:])), (case, track)
        if variant == "C":
            gate = config["gate_track"]
            movements = intervals[gate]
            assert all(b[0] - a[0] >= config["headway_s"] - 2e-6
                       for a, b in zip(movements, movements[1:])), case
        row["mean_public_road_vehicles_per_m"] = sum(occupied[t] for t in public_tracks) / (
            config["horizon_s"] * public_length_m)
        groups[key][variant] = row

    assert set(groups) == {(cars, seed) for cars in config["cars"] for seed in config["seeds"]}
    assert all(set(pair) == {"A", "B", "C"} for pair in groups.values())
    metrics = (
        "finished", "throughput_batches_h", "waiting_s", "moving_s", "diffusion_starved_s",
        "road_peak_occupancy", "road_high_occupancy_track_s", "road_approach_wait_s",
        "gate_entries", "gate_approach_wait_s", "gate_high_occupancy_s",
        "mean_public_road_vehicles_per_m",
    )
    summary = []
    for cars in config["cars"]:
        pairs = [group for (count, _), group in groups.items()
                 if count == cars and all(row["valid"] for row in group.values())]
        if not pairs:
            continue
        for metric in metrics:
            values = {arm: [float(pair[arm][metric]) for pair in pairs] for arm in "ABC"}
            delta_b = [b - a for a, b in zip(values["A"], values["B"])]
            delta_c = [c - b for b, c in zip(values["B"], values["C"])]
            summary.append({
                "cars": cars, "metric": metric, "valid_triplets": len(pairs),
                **{arm: round(mean(value), 8) for arm, value in values.items()},
                "B_minus_A": round(mean(delta_b), 8),
                "B_minus_A_min": round(min(delta_b), 8),
                "B_minus_A_max": round(max(delta_b), 8),
                "C_minus_B": round(mean(delta_c), 8),
                "C_minus_B_min": round(min(delta_c), 8),
                "C_minus_B_max": round(max(delta_c), 8),
            })
    with (formal / "independent_summary.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    valid = sum(row["valid"] for group in groups.values() for row in group.values())
    print(f"{valid}/{sum(map(len, groups.values()))} full-shift valid runs on {public_length_m} public road metres")


if __name__ == "__main__":
    analyze()
