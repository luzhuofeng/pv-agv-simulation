"""Aggregate the battery-enabled experiments (per fleet size, over seeds).

Derived quantities:
  charge_occupancy = charging_time_s / (cars * makespan_s)   fleet fraction charging
  energy_consumed_wh = cars*capacity + charging_time_s*chargeW/3600 - final_wh_sum
  observed_min_wh    = minimum over vehicles of (charge_start wh, battery_final wh)
The trace CSV of each run provides per-vehicle charge events; the run CSV provides
the aggregates. Both must agree with the config snapshot.
"""

import argparse
import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CAPACITY = 600.0
CHARGE_W = 500.0


def num(row, key):
    try:
        return float(row[key])
    except (KeyError, ValueError):
        return 0.0


def load(path):
    with path.open(newline="", encoding="utf-8") as file:
        return [r for r in csv.DictReader(file) if r.get("exit_code") in ("0", "1")]


def trace_stats(path):
    """Per-vehicle statistics from one run's trace file."""
    if not path:
        return None
    trace = Path(path)
    if not trace.exists():
        return None
    starts = defaultdict(list)
    ends = defaultdict(list)
    finals = defaultdict(float)
    last_time = 0.0
    with trace.open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            last_time = float(row["time"])
            vehicle = int(row["vehicle"])
            if row["event"] == "charge_start":
                wh = float(row["note"].split("=")[1])
                starts[vehicle].append((last_time, wh))
            elif row["event"] == "charge_end":
                ends[vehicle].append(last_time)
            elif row["event"] == "battery_final":
                finals[vehicle] = float(row["note"].split("=")[1])
    observed_min = min(
        [wh for events in starts.values() for _, wh in events]
        + list(finals.values()) or [CAPACITY])
    charge_time = 0.0
    for vehicle, events in starts.items():
        for index, (begin, _) in enumerate(events):
            end = ends[vehicle][index] if index < len(ends[vehicle]) else last_time
            charge_time += max(0.0, end - begin)
    return {
        "cycles": sum(len(v) for v in starts.values()),
        "charge_time_s": charge_time,
        "observed_min_wh": observed_min,
        "final_wh_mean": statistics.fmean(finals.values()) if finals else CAPACITY,
        "final_wh_min": min(finals.values()) if finals else CAPACITY,
        "unfinished_charges": sum(len(v) for v in starts.values())
        - sum(len(v) for v in ends.values()),
    }


def summarize(rows, trace_column="trace_file"):
    groups = defaultdict(list)
    for row in rows:
        groups[int(float(row["cars"]))].append(row)
    out = []
    for cars in sorted(groups):
        group = groups[cars]
        runs = len(group)
        makespan = statistics.fmean(num(r, "makespan_s") for r in group)
        finished = statistics.fmean(num(r, "finished") for r in group)
        throughput = statistics.fmean(num(r, "throughput_batches_h") for r in group)
        charging_time = statistics.fmean(num(r, "charging_time_s") for r in group)
        final_sum = statistics.fmean(num(r, "final_wh_sum") for r in group)
        energy_consumed = cars * CAPACITY + charging_time * CHARGE_W / 3600.0 - final_sum
        trace_rows = [trace_stats(r.get(trace_column)) for r in group]
        trace_rows = [t for t in trace_rows if t]
        observed_min = min((t["observed_min_wh"] for t in trace_rows), default=CAPACITY)
        record = {
            "cars": cars,
            "runs": runs,
            "complete_rate": statistics.fmean(num(r, "complete") for r in group),
            "makespan_h": makespan / 3600.0,
            "finished_mean": finished,
            "throughput_mean_h": throughput,
            "throughput_sd_h": statistics.pstdev(
                [num(r, "throughput_batches_h") for r in group]) if runs > 1 else 0.0,
            "fleet_utilization": statistics.fmean(
                [num(r, "moving_s") for r in group]) / (cars * makespan) if makespan else 0.0,
            "empty_share": sum(num(r, "empty_moving_s") for r in group)
            / sum(num(r, "moving_s") for r in group) if sum(num(r, "moving_s") for r in group) else 0.0,
            "starved_per_hour": statistics.fmean(
                [num(r, "diffusion_starved_s") for r in group]) / (9 * makespan) * 3600 if makespan else 0.0,
            "blocked_per_hour": statistics.fmean(
                [num(r, "diffusion_blocked_s") for r in group]) / (9 * makespan) * 3600 if makespan else 0.0,
            "charge_starts_mean": statistics.fmean(num(r, "charge_starts") for r in group),
            "charge_completions_mean": statistics.fmean(num(r, "charge_completions") for r in group),
            "charging_time_s_mean": charging_time,
            "charge_occupancy": charging_time / (cars * makespan) if makespan else 0.0,
            "charging_at_end_mean": statistics.fmean(num(r, "charging_at_end") for r in group),
            "final_wh_min_mean": statistics.fmean(num(r, "final_wh_min") for r in group),
            "final_wh_sum_mean": final_sum,
            "observed_min_wh": observed_min,
            "energy_consumed_wh_mean": energy_consumed,
            "battery_prescreen_mean": statistics.fmean(num(r, "battery_prescreen_refusals") for r in group),
            "battery_plan_refusals_mean": statistics.fmean(num(r, "battery_plan_refusals") for r in group),
            "unassigned_rounds_mean": statistics.fmean(num(r, "unassigned_rounds") for r in group),
            "stalls_total": int(sum(num(r, "stalls") for r in group)),
            "conflicts_total": int(sum(num(r, "reservation_conflicts") for r in group)),
            "trace_cycles_mean": statistics.fmean([t["cycles"] for t in trace_rows]) if trace_rows else 0,
            "trace_charge_time_s_mean": statistics.fmean(
                [t["charge_time_s"] for t in trace_rows]) if trace_rows else 0,
            "trace_unfinished_charges_mean": statistics.fmean(
                [t["unfinished_charges"] for t in trace_rows]) if trace_rows else 0,
        }
        out.append(record)
    return out


def markdown(records, columns, formats, baseline=None):
    header = "| " + " | ".join(columns) + " |"
    rule = "|" + "|".join(["---"] * len(columns)) + "|"
    lines = [header, rule]
    for record in records:
        cells = []
        for column in columns:
            value = record[column]
            if column == "throughput_delta_pct" and baseline:
                base = {b["cars"]: b["throughput_mean_h"] for b in baseline}
                if record["cars"] in base and base[record["cars"]]:
                    value = 100 * (record["throughput_mean_h"] - base[record["cars"]]) / base[record["cars"]]
            cells.append(formats.get(column, "{}").format(value))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def per_vehicle_rows(rows, trace_column="trace_file"):
    """One row per (cars, seed, vehicle) with per-vehicle battery facts."""
    out = []
    for row in rows:
        path = row.get(trace_column)
        if not path:
            continue
        trace = Path(path)
        if not trace.exists():
            continue
        starts = defaultdict(list)
        ends = defaultdict(list)
        finals = {}
        last_time = 0.0
        with trace.open(newline="", encoding="utf-8") as file:
            for event in csv.DictReader(file):
                last_time = float(event["time"])
                vehicle = int(event["vehicle"])
                if event["event"] == "charge_start":
                    starts[vehicle].append((last_time, float(event["note"].split("=")[1])))
                elif event["event"] == "charge_end":
                    ends[vehicle].append(last_time)
                elif event["event"] == "battery_final":
                    finals[vehicle] = float(event["note"].split("=")[1])
        for vehicle in range(int(float(row["cars"]))):
            charge_time = 0.0
            for index, (begin, wh) in enumerate(starts.get(vehicle, [])):
                end = ends[vehicle][index] if index < len(ends.get(vehicle, [])) else last_time
                charge_time += max(0.0, end - begin)
            observed = [wh for _, wh in starts.get(vehicle, [])] + (
                [finals[vehicle]] if vehicle in finals else [])
            out.append({
                "cars": int(float(row["cars"])),
                "seed": row["seed"],
                "vehicle": vehicle,
                "charge_cycles": len(starts.get(vehicle, [])),
                "charge_time_s": charge_time,
                "charging_at_end": len(starts.get(vehicle, [])) - len(ends.get(vehicle, [])),
                "final_wh": finals.get(vehicle, CAPACITY),
                "observed_min_wh": min(observed) if observed else CAPACITY,
            })
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shift", type=Path, default=ROOT / "shift_battery_600wh.csv")
    parser.add_argument("--orders", type=Path, default=ROOT / "orders_battery_600wh.csv")
    parser.add_argument("--baseline-shift", type=Path, default=ROOT / "shift_results.csv")
    parser.add_argument("--baseline-orders", type=Path, default=ROOT / "orders_results.csv")
    parser.add_argument("--out", type=Path, default=ROOT)
    args = parser.parse_args()

    columns = ["cars", "runs", "complete_rate", "makespan_h", "finished_mean",
               "throughput_mean_h", "fleet_utilization", "empty_share",
               "starved_per_hour", "blocked_per_hour",
               "charge_starts_mean", "charging_time_s_mean", "charge_occupancy",
               "charging_at_end_mean", "observed_min_wh", "final_wh_min_mean",
               "energy_consumed_wh_mean", "battery_prescreen_mean",
               "battery_plan_refusals_mean", "unassigned_rounds_mean",
               "stalls_total", "conflicts_total"]
    formats = {"complete_rate": "{:.2f}", "makespan_h": "{:.2f}", "finished_mean": "{:.1f}",
               "throughput_mean_h": "{:.2f}", "fleet_utilization": "{:.3f}",
               "empty_share": "{:.3f}", "starved_per_hour": "{:.0f}",
               "blocked_per_hour": "{:.0f}", "charge_starts_mean": "{:.1f}",
               "charging_time_s_mean": "{:.0f}", "charge_occupancy": "{:.3f}",
               "charging_at_end_mean": "{:.1f}", "observed_min_wh": "{:.1f}",
               "final_wh_min_mean": "{:.1f}", "energy_consumed_wh_mean": "{:.0f}",
               "battery_prescreen_mean": "{:.0f}", "battery_plan_refusals_mean": "{:.0f}",
               "unassigned_rounds_mean": "{:.0f}"}

    for name, path, baseline_path in (
            ("shift_battery_600wh", args.shift, args.baseline_shift),
            ("orders_battery_600wh", args.orders, args.baseline_orders)):
        if not path.exists():
            print(f"{path} missing, skipped")
            continue
        rows = load(path)
        records = summarize(rows)
        target = path.with_name(path.stem + "_summary.csv")
        with target.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=list(records[0].keys()))
            writer.writeheader()
            writer.writerows(records)
        per_vehicle = per_vehicle_rows(rows)
        if per_vehicle:
            vehicle_target = path.with_name(path.stem + "_per_vehicle.csv")
            with vehicle_target.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=list(per_vehicle[0].keys()))
                writer.writeheader()
                writer.writerows(per_vehicle)
            print(f"per-vehicle battery table -> {vehicle_target} ({len(per_vehicle)} rows)")
        baseline = summarize(load(baseline_path)) if baseline_path.exists() else None
        print(f"\n# {name} ({path.name} -> {target.name})")
        print(markdown(records, columns, formats, baseline))
    print("\nsummary files written to", args.out)


if __name__ == "__main__":
    main()
