"""Print the per-fleet-size aggregate table for one study CSV (console helper)."""

import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path


def num(row, key):
    try:
        return float(row[key])
    except (KeyError, ValueError):
        return 0.0


def main(path):
    rows = [r for r in csv.DictReader(open(path, encoding="utf-8"))
            if r.get("exit_code") in ("0", "1")]
    groups = defaultdict(list)
    for row in rows:
        groups[(row["mode"], int(float(row["cars"])))].append(row)
    head = ("mode  cars runs compl  makespan_h   thru  util empty wait  starve  blocked "
            " both  tardy  refus  unass  stall deadl  quiet")
    print(head)
    for key in sorted(groups, key=lambda k: (k[0] != "full", k[0], k[1])):
        group = groups[key]
        runs = len(group)
        makespan = statistics.fmean(num(r, "makespan_s") for r in group)
        cars = key[1]
        capacity = cars * makespan
        moving = statistics.fmean(num(r, "moving_s") for r in group)
        empty = statistics.fmean(num(r, "empty_moving_s") for r in group)
        deliveries = statistics.fmean(num(r, "deliveries") for r in group)
        starved = statistics.fmean(num(r, "diffusion_starved_s") for r in group)
        blocked = statistics.fmean(num(r, "diffusion_blocked_s") for r in group)
        both = statistics.fmean(num(r, "diffusion_both_s") for r in group)
        waiting = statistics.fmean(num(r, "waiting_s") for r in group)
        print(
            f"{key[0]:6s} {cars:4d} {runs:4d} "
            f"{statistics.fmean(num(r, 'complete') for r in group):5.2f} "
            f"{makespan / 3600:10.2f} "
            f"{statistics.fmean(num(r, 'throughput_batches_h') for r in group):6.2f} "
            f"{moving / capacity if capacity else 0:5.3f} "
            f"{empty / moving if moving else 0:5.3f} "
            f"{waiting / capacity if capacity else 0:5.3f} "
            f"{starved / (9 * makespan) * 3600:7.0f} "
            f"{blocked / (9 * makespan) * 3600:7.0f} "
            f"{both / (9 * makespan) * 3600:5.0f} "
            f"{deliveries and statistics.fmean(num(r, 'tardiness_s') for r in group) / deliveries:6.0f} "
            f"{statistics.fmean(num(r, 'route_refusals') for r in group):6.0f} "
            f"{statistics.fmean(num(r, 'unassigned_rounds') for r in group):6.0f} "
            f"{sum(num(r, 'stalls') for r in group):5.0f} "
            f"{sum(num(r, 'deadlock_events') for r in group):5.0f} "
            f"{sum(num(r, 'quiet_events') for r in group):5.0f}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
