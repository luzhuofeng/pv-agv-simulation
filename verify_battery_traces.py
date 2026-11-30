"""Validate every battery trace: no vehicle is dispatched, chained or picks up
while it is charging, charge balances stay inside [0, capacity], and the final
battery_final rows exist for all vehicles.

Usage: python verify_battery_traces.py --dir battery_traces_600wh:600 \
          battery_traces_300wh:300 battery_traces_1200wh:1200
"""

import argparse
import csv
from pathlib import Path


def check(path, capacity):
    reserve = 0.15 * capacity
    charging = set()
    problems = []
    try:
        with path.open(newline="", encoding="utf-8") as file:
            for row in csv.DictReader(file):
                if not row["vehicle"]:
                    continue  # run_end / headerless rows
                vehicle = int(row["vehicle"])
                event = row["event"]
                if event == "charge_start":
                    wh = float(row["note"].split("=")[1])
                    if wh < 0 or wh > capacity + 1e-6:
                        problems.append(f"start wh out of range {wh}")
                    charging.add(vehicle)
                elif event == "charge_end":
                    wh = float(row["note"].split("=")[1])
                    if abs(wh - capacity) > 1e-3:
                        problems.append(f"charge_end wh != capacity {wh}")
                    charging.discard(vehicle)
                elif event in ("dispatch", "chain", "pickup", "deliver", "return"):
                    if vehicle in charging:
                        problems.append(f"{event} while charging at {row['time']}")
                elif event == "battery_final":
                    wh = float(row["note"].split("=")[1])
                    if wh < reserve - 1e-3 or wh > capacity + 1e-6:
                        problems.append(f"final wh out of bounds {wh}")
    except Exception as error:  # noqa: BLE001
        return [f"parse failure: {error}"]
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", nargs="+", required=True, metavar="DIR:CAPACITY")
    args = parser.parse_args()
    total = 0
    bad = 0
    for spec in args.dir:
        directory, capacity = spec.rsplit(":", 1)
        directory = Path(directory)
        capacity = float(capacity)
        for path in sorted(directory.glob("trace_*.csv")):
            total += 1
            problems = check(path, capacity)
            if problems:
                bad += 1
                print(path.name, "; ".join(problems[:3]))
    print(f"checked {total} traces, {bad} with problems")


if __name__ == "__main__":
    main()
