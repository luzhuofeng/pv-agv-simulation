"""Replay finished battery runs only to (re)write their per-run trace files.

Reads the CSV rows (which carry the exact invocation parameters), re-runs the
simulator with --trace into a per-capacity directory, and writes the new trace
path back into the trace_file column. Used to repair the trace directory after
the sensitivity runs reused file names.
"""

import argparse
import csv
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BINARY = ROOT / "build" / ("pv_agv.exe" if os.name == "nt" else "pv_agv")
LAYOUT = ROOT / "layout_three_lines.txt"
HORIZON = {"shift": 28800.0, "orders": 172800.0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--study", choices=tuple(HORIZON), required=True)
    parser.add_argument("--cars", type=int, nargs="+")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--battery-wh", type=float, required=True)
    parser.add_argument("--trace-dir", type=Path, required=True)
    args = parser.parse_args()
    args.trace_dir.mkdir(parents=True, exist_ok=True)
    with args.csv.open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    selected = [r for r in rows if r.get("exit_code") in ("0", "1")]
    if args.cars:
        selected = [r for r in selected if int(float(r["cars"])) in args.cars]
    battery_tag = f"_b{str(args.battery_wh).replace('.', 'p')}wh"

    def run(row):
        trace = args.trace_dir / f"trace_{args.study}_{row['mode']}_{row['cars']}_"
        trace = trace.with_name(trace.name + f"{row['seed']}{battery_tag}.csv")
        command = [str(BINARY), str(LAYOUT), row["mode"], row["cars"], row["batches"],
                   row["speed"], row["seed"], f"--horizon={HORIZON[args.study]}",
                   f"--battery-wh={args.battery_wh}", f"--trace={trace}"]
        result = subprocess.run(command, capture_output=True, text=True, timeout=1800)
        return row, str(trace), result.returncode

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(run, row) for row in selected]
        done = 0
        for future in futures:
            row, trace, code = future.result()
            row["trace_file"] = trace
            done += 1
            if code not in (0, 1):
                print(f"REPLAY FAILED exit={code} {row['mode']} cars={row['cars']} "
                      f"seed={row['seed']}")
            if done % 25 == 0:
                print(f"{done}/{len(selected)} replayed", flush=True)
    with args.csv.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(selected)} replayed into {args.trace_dir}; {args.csv} trace_file updated")


if __name__ == "__main__":
    main()
