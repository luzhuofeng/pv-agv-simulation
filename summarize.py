"""Aggregate the raw three-line results into per-fleet-size summaries.

Derived quantities (documented in the report):
  fleet_utilization   moving_s / (cars * makespan_s)          share of paid time the fleet drives
  empty_share         empty_moving_s / moving_s               share of driving that carries no basket
  waiting_share       waiting_s / (cars * makespan_s)         share of paid time spent waiting
  starved_per_hour    diffusion_starved_s / (9 * makespan) * 3600  bottleneck input starvation
  blocked_per_hour    diffusion_blocked_s / (9 * makespan) * 3600  bottleneck output congestion
"""

import argparse
import csv
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODE_LABEL = {
    "full": "完整策略(W25指派+改进A*)",
    "assign": "基础路径规划(仅W25指派)",
    "a": "基础指派(P22方案A)",
    "b": "简化基准(仅计划投料)",
}
DEFECTIVE = ("stalls", "reservation_conflicts", "deadlock_events", "refused_stalls",
             "idle_stalls", "quiet_events")


def number(row, key):
    try:
        return float(row[key])
    except (KeyError, TypeError, ValueError):
        return 0.0


def summarize(rows, cars_key_note=""):
    groups = defaultdict(list)
    for row in rows:
        if row.get("exit_code") not in ("0", "1", "0.0", "1.0"):
            continue
        groups[(row["mode"], int(float(row["cars"])))].append(row)
    out = []
    for (mode, cars) in sorted(groups, key=lambda k: (k[0] != "full", k[0], k[1])):
        group = groups[(mode, cars)]
        runs = len(group)
        makespans = [number(r, "makespan_s") for r in group]
        mean_makespan = statistics.fmean(makespans)
        finished = [number(r, "finished") for r in group]
        throughput = [number(r, "throughput_batches_h") for r in group]
        moving = [number(r, "moving_s") for r in group]
        empty = [number(r, "empty_moving_s") for r in group]
        waiting = [number(r, "waiting_s") for r in group]
        starved = [number(r, "diffusion_starved_s") for r in group]
        blocked = [number(r, "diffusion_blocked_s") for r in group]
        both = [number(r, "diffusion_both_s") for r in group]
        tardy = [number(r, "tardiness_s") for r in group]
        deliveries = [number(r, "deliveries") for r in group]
        capacity = cars * mean_makespan if mean_makespan else 0.0
        record = {
            "mode": mode,
            "cars": cars,
            "runs": runs,
            "completion_rate": statistics.fmean(number(r, "complete") for r in group),
            "makespan_mean_s": mean_makespan,
            "makespan_sd_s": statistics.pstdev(makespans) if runs > 1 else 0.0,
            "finished_mean": statistics.fmean(finished),
            "finished_sd": statistics.pstdev(finished) if runs > 1 else 0.0,
            "throughput_mean_h": statistics.fmean(throughput),
            "throughput_sd_h": statistics.pstdev(throughput) if runs > 1 else 0.0,
            "throughput_per_car_h": statistics.fmean(throughput) / cars,
            "fleet_utilization": statistics.fmean(moving) / capacity if capacity else 0.0,
            "empty_share": sum(empty) / sum(moving) if sum(moving) else 0.0,
            "waiting_share": statistics.fmean(waiting) / capacity if capacity else 0.0,
            "starved_per_hour": statistics.fmean(starved) / (9.0 * mean_makespan) * 3600.0 if mean_makespan else 0.0,
            "blocked_per_hour": statistics.fmean(blocked) / (9.0 * mean_makespan) * 3600.0 if mean_makespan else 0.0,
            "both_per_hour": statistics.fmean(both) / (9.0 * mean_makespan) * 3600.0 if mean_makespan else 0.0,
            "tardy_per_batch": sum(tardy) / sum(deliveries) if sum(deliveries) else 0.0,
            "tray_returns_mean": statistics.fmean(number(r, "tray_returns") for r in group),
            "route_refusals_mean": statistics.fmean(number(r, "route_refusals") for r in group),
            "refusal_pickup_mean": statistics.fmean(number(r, "refusal_pickup") for r in group),
            "refusal_delivery_mean": statistics.fmean(number(r, "refusal_delivery") for r in group),
            "refusal_return_mean": statistics.fmean(number(r, "refusal_return") for r in group),
            "unassigned_rounds_mean": statistics.fmean(number(r, "unassigned_rounds") for r in group),
            "pending_tasks_mean": statistics.fmean(number(r, "pending_tasks") for r in group),
            "stalls_total": int(sum(number(r, "stalls") for r in group)),
            "deadlock_events_total": int(sum(number(r, "deadlock_events") for r in group)),
            "conflicts_total": int(sum(number(r, "reservation_conflicts") for r in group)),
            "quiet_events_total": int(sum(number(r, "quiet_events") for r in group)),
            "steady_throughput_mean_h": statistics.fmean(
                number(r, "steady_throughput_batches_h") for r in group),
        }
        out.append(record)
    return out


def markdown(records, columns, formats):
    header = "| " + " | ".join(columns) + " |"
    rule = "|" + "|".join(["---"] * len(columns)) + "|"
    lines = [header, rule]
    for record in records:
        cells = []
        for column in columns:
            value = record[column]
            fmt = formats.get(column, "{}")
            cells.append(fmt.format(value))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", nargs="+", required=True, type=Path)
    parser.add_argument("--label", nargs="+", required=True)
    parser.add_argument("--modes", nargs="+", default=("full", "assign", "a", "b"))
    args = parser.parse_args()
    for path, label in zip(args.input, args.label):
        with path.open(newline="", encoding="utf-8") as file:
            rows = [r for r in csv.DictReader(file) if r.get("mode") in args.modes]
        records = summarize(rows)
        target = path.with_name(path.stem + "_summary.csv")
        with target.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=list(records[0].keys()))
            writer.writeheader()
            writer.writerows(records)
        print(f"# {label} ({path.name} -> {target.name})")
        print(markdown(records,
                       ["mode", "cars", "runs", "completion_rate", "makespan_mean_s",
                        "finished_mean", "throughput_mean_h", "throughput_sd_h",
                        "fleet_utilization", "empty_share", "waiting_share",
                        "blocked_per_hour", "starved_per_hour", "tardy_per_batch",
                        "route_refusals_mean", "stalls_total", "conflicts_total"],
                       {"completion_rate": "{:.2f}", "makespan_mean_s": "{:.1f}",
                        "finished_mean": "{:.1f}", "throughput_mean_h": "{:.2f}",
                        "throughput_sd_h": "{:.2f}", "fleet_utilization": "{:.3f}",
                        "empty_share": "{:.3f}", "waiting_share": "{:.3f}",
                        "blocked_per_hour": "{:.1f}", "starved_per_hour": "{:.1f}",
                        "tardy_per_batch": "{:.1f}", "route_refusals_mean": "{:.1f}"}))
        print()


if __name__ == "__main__":
    main()
