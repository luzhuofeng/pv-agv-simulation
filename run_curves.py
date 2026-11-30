"""Collect production curves for a few fleet sizes (one 8-hour day per run).

Each run writes its own CSV through the simulator's --curve option; make_figures.py
then averages them per fleet size.
"""

import argparse
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEEDS = (17, 42, 83)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cars", type=int, nargs="+", default=[6, 12, 18, 24, 30, 36, 42, 60])
    parser.add_argument("--modes", nargs="+", default=["full"])
    parser.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    parser.add_argument("--batches", type=int, default=1200)
    parser.add_argument("--speed", type=float, default=0.8)
    parser.add_argument("--horizon", type=float, default=28800.0)
    parser.add_argument("--sample", type=float, default=600.0)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--out", type=Path, default=ROOT / "report" / "curves")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    binary = ROOT / "build" / ("pv_agv.exe" if os.name == "nt" else "pv_agv")
    layout = ROOT / "layout_three_lines.txt"

    def run(case):
        mode, cars, seed = case
        target = args.out / f"curve_{mode}_{cars}_{seed}.csv"
        if target.exists():
            return target.name
        subprocess.run([str(binary), str(layout), mode, str(cars), str(args.batches),
                        str(args.speed), str(seed), f"--horizon={args.horizon}",
                        f"--sample={args.sample}", f"--curve={target}"],
                       capture_output=True, text=True, timeout=1800)
        return target.name

    cases = [(m, c, s) for m in args.modes for c in args.cars for s in args.seeds]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for name in pool.map(run, cases):
            print(name, flush=True)
    print(f"curves in {args.out}")


if __name__ == "__main__":
    main()
