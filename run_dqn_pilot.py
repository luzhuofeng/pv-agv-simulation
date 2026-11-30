"""Train one policy and run the six paired 8-hour DQN pilot cases."""

import argparse
import csv
import subprocess
from pathlib import Path

from compare_routing import read_cases, recorded
from run_dqn_matrix import audit, command


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    args = parser.parse_args()
    cars = (6, 42, 60)
    seeds = (17, 42)
    args.out.mkdir(parents=True, exist_ok=True)
    weights = args.out / "improved.weights"
    if not weights.is_file():
        train = [str(args.binary.resolve()), "layout_three_lines.txt", "full",
                 "12", "200", "0.8", "1701", "--horizon=10800", "--battery-wh=600",
                 f"--dqn-train={weights}", f"--dump={args.out / 'train_dump.txt'}"]
        print("Training on seed 1701", flush=True)
        with (args.out / "train.log").open("w", encoding="utf-8") as log:
            log.write(subprocess.list2cmdline(train) + "\n")
            log.flush()
            result = subprocess.run(train, stdout=log, stderr=subprocess.STDOUT)
            log.write(f"training_exit={result.returncode}\n")
        if result.returncode not in (0, 1) or not weights.is_file():
            raise RuntimeError("training did not produce a usable checkpoint; see train.log")
    candidate = args.out / "pilot.csv"
    traces = args.out / "pilot_traces"
    command("run_study.py", "--study", "shift", "--cars", *cars, "--seeds", *seeds,
            "--modes", "full", "--jobs", 3, "--battery-wh", 600, "--binary", args.binary,
            "--dqn", weights, "--output", candidate, "--trace-dir", traces,
            "--dump-dir", args.out / "pilot_dumps")
    baseline = args.out / "pilot_astar.csv"
    rows = read_cases(args.baseline)
    paired = [rows[("full", fleet, seed)] for fleet in cars for seed in seeds]
    with baseline.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(paired[0]))
        writer.writeheader()
        writer.writerows(paired)
    command("compare_routing.py", "--baseline", baseline, "--candidate", candidate,
            "--study", "shift", "--output", args.out / "pilot_comparison.md")
    if not audit(baseline, candidate, 600, args.out / "pilot_audit.txt"):
        raise SystemExit(1)
    for key, row in sorted(read_cases(candidate).items()):
        if recorded(row):
            print(f"{key}: A*={rows[key]['finished']} DQN={row['finished']} "
                  f"stalls={row['stalls']} deadlocks={row['deadlock_events']} "
                  f"conflicts={row['reservation_conflicts']}")


if __name__ == "__main__":
    main()
