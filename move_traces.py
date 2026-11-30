"""Move the surviving (correct) 600-Wh trace files into the per-capacity
directory with capacity-tagged names, and update the CSVs' trace_file column.

Run after replay_traces.py has restored the overwritten files, so nothing in
battery_traces/ or battery_traces_refine/ is ambiguous any more.
"""

import csv
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TAG = "_b600wh"
TARGET = ROOT / "battery_traces_600wh"
REFINE_TARGET = ROOT / "battery_traces_600wh_refine"
OLD_DIRS = (ROOT / "battery_traces", ROOT / "battery_traces_refine")
REPLAYED_SHIFT_CARS = {6, 12, 30, 42, 60}


def update(path, target_dir, keep):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    moved = 0
    for row in rows:
        if row.get("exit_code") not in ("0", "1"):
            continue
        if not keep(int(float(row["cars"]))):
            continue
        old = Path(row["trace_file"])
        if not old.exists():
            print(f"missing {old} for {row['mode']} {row['cars']} {row['seed']}")
            continue
        study = old.name.split("_")[1]
        new = target_dir / f"trace_{study}_{row['mode']}_{row['cars']}_{row['seed']}{TAG}.csv"
        shutil.move(str(old), str(new))
        row["trace_file"] = str(new)
        moved += 1
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{path.name}: moved {moved} traces -> {target_dir.name}")


def main():
    TARGET.mkdir(exist_ok=True)
    REFINE_TARGET.mkdir(exist_ok=True)
    update(ROOT / "shift_battery_600wh.csv", TARGET,
           lambda cars: cars not in REPLAYED_SHIFT_CARS)
    update(ROOT / "orders_battery_600wh.csv", TARGET, lambda cars: True)
    update(ROOT / "shift_battery_600wh_refine.csv", REFINE_TARGET, lambda cars: True)
    update(ROOT / "orders_battery_600wh_refine.csv", REFINE_TARGET, lambda cars: True)
    for directory in OLD_DIRS:
        leftover = list(directory.glob("trace_*.csv"))
        for path in leftover:
            path.unlink()
        directory.rmdir()
        print(f"cleaned {directory}")


if __name__ == "__main__":
    main()
