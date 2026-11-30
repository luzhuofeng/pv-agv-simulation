"""Run the fleet-size sweep, algorithm comparisons and speed sensitivity."""

import argparse
import csv
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path


ROOT = Path(__file__).resolve().parent
HEADER = (
    "mode cars batches speed seed complete makespan_s finished throughput_batches_h "
    "diffusion_starved_s diffusion_blocked_s diffusion_both_s moving_s waiting_s "
    "tardiness_s route_refusals stalls reservation_conflicts deliveries tray_returns "
    "empty_moving_s unfinished_batches pending_tasks refusal_pickup refusal_delivery "
    "refusal_return refusal_energy deadlock_events idle_stalls refused_stalls quiet_events "
    "unassigned_rounds t10_s t90_s steady_throughput_batches_h busy_at_end "
    "chained_trips chain_refusals charge_starts charge_completions charging_time_s "
    "charging_at_end final_wh_min final_wh_sum battery_prescreen_refusals battery_plan_refusals"
).split()
SEEDS = (17, 42, 83, 127, 251)


def scenarios(suite):
    if suite == "expanded":
        cases = set(product(("full",), range(12, 25), (0.8,), SEEDS))
        cases.update(product(("b", "a", "assign"), (16, 20, 24), (0.8,), SEEDS))
        return sorted(cases)
    cases = set(product(("full",), range(1, 13), (0.8,), SEEDS))
    cases.update(product(("b", "a", "assign"), (3, 6, 9, 12), (0.8,), SEEDS))
    cases.update(product(("full",), (6, 9, 12), (0.6, 1.0), SEEDS[:3]))
    return sorted(cases)


def run_case(binary, layout, case):
    mode, cars, speed, seed = case
    result = subprocess.run(
        [str(binary), str(layout), mode, str(cars), "120", str(speed), str(seed)],
        capture_output=True, text=True, timeout=180,
    )
    fields = result.stdout.strip().split(",")
    if result.returncode not in (0, 1) or len(fields) != len(HEADER):
        raise RuntimeError(f"{case}: exit {result.returncode}: {result.stderr.strip()}")
    return fields


def expanded_layout(directory):
    extra = []
    for x in range(16, 20):
        extra.extend((f"SPUR {x} 2 3", f"PARK {x} 3"))
    for x in range(1, 9):
        extra.extend((f"SPUR {x} 5 6", f"PARK {x} 5"))
    layout = Path(directory) / "layout_expanded.txt"
    base = (ROOT / "layout.txt").read_text(encoding="utf-8")
    layout.write_text(base + "\n" + "\n".join(extra) + "\n", encoding="utf-8")
    return layout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default_binary = "pv_agv.exe" if os.name == "nt" else "pv_agv"
    parser.add_argument("--binary", type=Path, default=ROOT / "build" / default_binary)
    parser.add_argument("--suite", choices=("base", "expanded"), default="base")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    cases = scenarios(args.suite)
    output = args.output or ROOT / ("benchmarks.csv" if args.suite == "base" else "benchmarks_expanded.csv")
    with tempfile.TemporaryDirectory() as directory, ThreadPoolExecutor(max_workers=args.jobs) as pool:
        layout = ROOT / "layout.txt" if args.suite == "base" else expanded_layout(directory)
        results = list(pool.map(lambda case: run_case(args.binary.resolve(), layout, case), cases))
    with output.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(HEADER)
        writer.writerows(results)
    print(f"{len(results)} scenarios saved to {output}")


if __name__ == "__main__":
    main()
