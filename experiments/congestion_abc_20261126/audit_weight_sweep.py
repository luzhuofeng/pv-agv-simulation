"""Recalculate road density and dispersion from the executed movement traces."""

import csv
from collections import defaultdict
from statistics import mean, pstdev

from run_matrix import ROOT, eligible_tracks, read_json, sha256, write_table
from sweep_weight import OUT


def audit(stage_name):
    stage = OUT / stage_name
    config = read_json(stage / "config.json")
    tracks = eligible_tracks(ROOT / "layout_three_lines_grid.csv")
    with (stage / "runs.csv").open(newline="", encoding="utf-8") as stream:
        records = list(csv.DictReader(stream))
    expected = {(cars, seed, weight) for cars in config["cars"]
                for seed in config["seeds"] for weight in config["weights"]}
    assert len(records) == len(expected)
    observed = set()
    metrics = defaultdict(list)
    for row in records:
        cars, seed, weight = int(row["cars"]), int(row["seed"]), float(row["weight"])
        observed.add((cars, seed, weight))
        path = (stage / f"weight_{weight:g}" / f"{row['variant']}_{cars}_{seed}" / "traffic.csv")
        assert sha256(path) == row["traffic_sha256"], path
        command = read_json(path.with_name("command.json"))
        assert not any(arg.startswith("--entry-") for arg in command)
        assert next((float(arg.split("=")[1]) for arg in command
                     if arg.startswith("--congestion-weight=")), 0.0) == weight
        if row["exit_code"] != "0" or abs(float(row["makespan_s"]) - config["horizon_s"]) > 0.001:
            continue
        occupied = defaultdict(float)
        entries = defaultdict(int)
        road_wait = 0.0
        with path.open(newline="", encoding="utf-8") as stream:
            reader = csv.reader(stream)
            assert next(reader) == ["track", "begin_s", "end_s", "wait_s"]
            for track, begin, end, wait in reader:
                track = int(track)
                if track in tracks:
                    occupied[track] += float(end) - float(begin)
                    entries[track] += 1
                    road_wait += float(wait)
        assert abs(road_wait - float(row["road_approach_wait_s"])) < 1e-6, path
        exposure = [occupied[k] / config["horizon_s"] for k in tracks]
        metrics[cars, weight].append((mean(exposure), pstdev(exposure),
                                      pstdev([entries[k] for k in tracks])))
    assert expected == observed
    summary = [{"cars": cars, "weight": weight, "valid_traces": len(group),
                "mean_vehicles_per_public_road_m": mean(row[0] for row in group),
                "spatial_stdev_average_occupancy": mean(row[1] for row in group),
                "spatial_stdev_track_entries": mean(row[2] for row in group)}
               for (cars, weight), group in sorted(metrics.items())]
    write_table(stage / "road_density_audit.csv", summary)
    print(f"{stage_name}: checked {len(records)} raw traces, {len(tracks)} public one-metre tracks")


if __name__ == "__main__":
    audit("screen")
    audit("holdout")
