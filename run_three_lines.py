"""Reproducible, resumable experiments on the three-line photovoltaic layout."""

import argparse
import csv
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import product
from pathlib import Path

from run_experiments import HEADER


ROOT = Path(__file__).resolve().parent
SEEDS = (17, 42, 83, 127, 251, 307, 419, 521, 631, 743)
FIELDS = HEADER + ["exit_code", "error"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cars", type=int, nargs="+", default=list(range(6, 61, 6)))
    parser.add_argument("--modes", nargs="+", choices=("a", "assign", "full"),
                        default=("a", "assign", "full"))
    parser.add_argument("--seeds", type=int, nargs="+", default=SEEDS)
    parser.add_argument("--batches", type=int, default=360)
    parser.add_argument("--speed", type=float, default=0.8)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--output", type=Path, default=ROOT / "three_line_results.csv")
    args = parser.parse_args()
    binary = ROOT / "build" / ("pv_agv.exe" if os.name == "nt" else "pv_agv")
    layout = ROOT / "layout_three_lines.txt"
    existing = []
    if args.output.exists():
        with args.output.open(newline="", encoding="utf-8") as file:
            existing = list(csv.DictReader(file))
    completed = {(r["mode"], int(r["cars"]), int(r["seed"]), int(r["batches"]), float(r["speed"]))
                 for r in existing if r["exit_code"] in ("0", "1")}
    cases = [(m, c, s, args.batches, args.speed) for m, c, s in
             product(args.modes, args.cars, args.seeds)
             if (m, c, s, args.batches, args.speed) not in completed]

    def run(case):
        mode, cars, seed, batches, speed = case
        command = [str(binary), str(layout), mode, str(cars), str(batches), str(speed), str(seed)]
        try:
            process = subprocess.run(command, text=True, capture_output=True, timeout=args.timeout)
            values = process.stdout.strip().split(",")
            if len(values) == len(HEADER):
                record = dict(zip(HEADER, values))
            else:
                record = dict(mode=mode, cars=cars, seed=seed, batches=batches, speed=speed)
            record.update(exit_code=process.returncode, error=process.stderr.strip())
            return record
        except subprocess.TimeoutExpired:
            return dict(mode=mode, cars=cars, seed=seed, batches=batches, speed=speed,
                        exit_code=124, error=f"wall-clock timeout after {args.timeout}s")

    with args.output.open("a", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        if not existing:
            writer.writeheader()
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(run, case) for case in cases]
            for index, future in enumerate(as_completed(futures), 1):
                record = future.result()
                writer.writerow(record)
                file.flush()
                print(f"{index}/{len(cases)} {record['mode']} {record['cars']} "
                      f"seed={record['seed']} exit={record['exit_code']}", flush=True)


if __name__ == "__main__":
    main()
