"""Select a congestion weight at 30 vehicles, then validate on unused seeds."""

import argparse
from pathlib import Path
from statistics import mean

from run_matrix import (HERE, ROOT, eligible_tracks, freeze_config, read_json,
                        run_stage, sha256, write_json, write_table)


OUT = HERE / "weight_sweep"
SCREEN_WEIGHTS = (0, 0.125, 0.25, 0.5, 0.75, 1, 1.5, 2, 4, 8, 10)
SCREEN_SEEDS = (83, 127, 251, 307)
HOLDOUT_SEEDS = (419, 521, 631, 743)


def case_valid(row):
    return (all(int(row[k]) == 0 for k in ("exit_code", "reservation_conflicts", "stalls", "deadlock_events"))
            and abs(float(row["makespan_s"]) - 28800) < 0.001)


def compare(rows):
    baseline = {(r["cars"], r["seed"]): r for r in rows if r["weight"] == 0}
    summary = []
    for cars, weight in sorted({(int(r["cars"]), r["weight"]) for r in rows}):
        group = [r for r in rows if int(r["cars"]) == cars and r["weight"] == weight]
        valid = [r for r in group if case_valid(r) and case_valid(baseline[r["cars"], r["seed"]])]
        row = {"cars": cars, "weight": weight, "runs": len(group), "valid_pairs": len(valid)}
        if valid:
            refs = [baseline[r["cars"], r["seed"]] for r in valid]
            measures = {
                "finished": lambda r: float(r["finished"]),
                "road_wait_s": lambda r: float(r["road_approach_wait_s"]),
                "road_wait_per_batch_s": lambda r: float(r["road_approach_wait_s"]) / int(r["finished"]),
                "vehicle_wait_s": lambda r: float(r["waiting_s"]),
                "peak_60s_occupancy": lambda r: float(r["road_peak_occupancy"]),
                "distance_m_per_batch": lambda r: 0.8 * float(r["moving_s"]) / int(r["finished"]),
            }
            for metric, measure in measures.items():
                values = [measure(r) for r in valid]
                deltas = [v - measure(b) for v, b in zip(values, refs)]
                row[metric] = mean(values)
                row[metric + "_delta"] = mean(deltas)
                row[metric + "_delta_min"] = min(deltas)
                row[metric + "_delta_max"] = max(deltas)
            row["road_wait_wins"] = sum(measures["road_wait_per_batch_s"](r)
                                       < measures["road_wait_per_batch_s"](b) for r, b in zip(valid, refs))
        else:
            for metric in ("finished", "road_wait_s", "road_wait_per_batch_s", "vehicle_wait_s",
                           "peak_60s_occupancy", "distance_m_per_batch"):
                for suffix in ("", "_delta", "_delta_min", "_delta_max"):
                    row[metric + suffix] = ""
            row["road_wait_wins"] = 0
        summary.append(row)
    return summary


def selection(summary):
    positive = [r for r in summary if r["weight"] > 0 and r["valid_pairs"] == r["runs"]]
    eligible = [r for r in positive if r["finished_delta"] >= 0 and r["road_wait_per_batch_s_delta"] < 0]
    ranking = sorted(eligible, key=lambda r: (r["road_wait_per_batch_s"], -r["finished"], r["weight"]))
    return (ranking[0]["weight"] if ranking else 0,
            ranking[1]["weight"] if len(ranking) > 1 else
            min((r for r in positive if not ranking or r["weight"] != ranking[0]["weight"]),
                key=lambda r: (-r["finished"], r["road_wait_per_batch_s"], r["weight"]),
                default={"weight": 0})["weight"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("screen", "holdout"), required=True)
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("jobs must be positive")
    original = read_json(HERE / "results" / "formal" / "config.json")
    binary, layout = Path(original["binary"]), Path(original["layout"])
    grid = ROOT / "layout_three_lines_grid.csv"
    for name, path in (("binary", binary), ("layout", layout), ("grid", grid)):
        if sha256(path) != original[name + "_sha256"]:
            raise ValueError(f"{name} changed since the baseline experiment")
    tracks = eligible_tracks(grid)
    stage = OUT / args.stage
    if args.stage == "screen":
        weights, cars, seeds = SCREEN_WEIGHTS, (30,), SCREEN_SEEDS
    else:
        picked = read_json(OUT / "screen" / "selection.json")
        weights = tuple(sorted({0, picked["winner"], picked["challenger"]}))
        cars, seeds = (12, 30, 48), HOLDOUT_SEEDS
    freeze_config(stage, {
        "weights": list(weights), "cars": list(cars), "seeds": list(seeds),
        "binary_sha256": original["binary_sha256"], "layout_sha256": original["layout_sha256"],
        "window_s": original["window_s"], "horizon_s": original["horizon_s"],
        "sweep_sha256": sha256(Path(__file__)),
        "rule": "all pairs valid, mean finished >= baseline, then lowest road approach wait per completed batch",
    })
    all_rows = []
    for weight in weights:
        config = dict(original, gate_track=None, headway_s=0, weight=weight,
                      variants=["B" if weight else "A"], cars=list(cars), seeds=list(seeds))
        folder = stage / f"weight_{weight:g}"
        all_rows.extend({"weight": weight, **r} for r in run_stage(config, folder, tracks, args.jobs, 1800))
        write_table(stage / "runs.csv", all_rows)
    summary = compare(all_rows)
    write_table(stage / "summary.csv", summary)
    if args.stage == "screen":
        winner, challenger = selection(summary)
        write_json(stage / "selection.json", {"winner": winner, "challenger": challenger})
        print(f"Screen selection: {winner:g}; holdout challenger: {challenger:g}", flush=True)
    print(f"{args.stage}: {len(all_rows)} runs", flush=True)


if __name__ == "__main__":
    main()
