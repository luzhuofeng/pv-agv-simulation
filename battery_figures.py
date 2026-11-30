"""Two comparison figures for the battery-enabled experiments."""

import argparse
import csv
import statistics
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent


def load(path):
    with path.open(newline="", encoding="utf-8") as file:
        return [r for r in csv.DictReader(file) if r.get("exit_code") in ("0", "1")]


def num(row, key):
    try:
        return float(row[key])
    except (KeyError, ValueError):
        return 0.0


def series(rows, metric):
    buckets = defaultdict(list)
    for row in rows:
        if row["mode"] != "full":
            continue
        buckets[int(float(row["cars"]))].append(num(row, metric))
    counts = sorted(buckets)
    return counts, [statistics.fmean(buckets[c]) for c in counts], \
        [statistics.pstdev(buckets[c]) if len(buckets[c]) > 1 else 0.0 for c in counts]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shift", type=Path, default=ROOT / "shift_battery_600wh.csv")
    parser.add_argument("--orders", type=Path, default=ROOT / "orders_battery_600wh.csv")
    parser.add_argument("--baseline-shift", type=Path, default=ROOT / "shift_results.csv")
    parser.add_argument("--baseline-orders", type=Path, default=ROOT / "orders_results.csv")
    parser.add_argument("--out", type=Path, default=ROOT)
    args = parser.parse_args()
    plt.rcParams.update({"font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"],
                         "axes.unicode_minus": False, "figure.dpi": 120, "savefig.dpi": 300,
                         "axes.grid": True, "grid.alpha": 0.3})

    battery = load(args.shift)
    baseline = load(args.baseline_shift)
    figure, (left, right) = plt.subplots(1, 2, figsize=(12.6, 5.0))
    counts, means, stds = series(baseline, "throughput_batches_h")
    left.plot(counts, means, color="#1f5fa8", marker="o", label="基线：无电量模型")
    left.fill_between(counts, [m - s for m, s in zip(means, stds)],
                      [m + s for m, s in zip(means, stds)], color="#1f5fa8", alpha=0.12)
    counts, means, stds = series(battery, "throughput_batches_h")
    left.plot(counts, means, color="#d1495b", marker="^", label="电量模型：600 Wh（满电启动，30% 触发充电）")
    left.fill_between(counts, [m - s for m, s in zip(means, stds)],
                      [m + s for m, s in zip(means, stds)], color="#d1495b", alpha=0.12)
    left.set_title("8 小时班次产出率：电量模型 vs 基线")
    left.set_xlabel("AGV 数量 / 台")
    left.set_ylabel("产出率 / (批/h)")
    left.legend(loc="upper left")

    counts, means, stds = series(battery, "charging_time_s")
    makespans = {c: m for c, m, _ in [series(battery, "makespan_s")]}[0] if False else None
    occupancy = []
    for c in counts:
        group = [num(r, "charging_time_s") for r in battery if int(float(r["cars"])) == c]
        ms = statistics.fmean(num(r, "makespan_s") for r in battery
                              if int(float(r["cars"])) == c)
        occupancy.append(statistics.fmean(group) / (c * ms))
    right.plot(counts, occupancy, color="#2f8f4e", marker="s",
               label="充电占用率 = 累计充电时间 / (车数 × 观察时长)")
    starts, _, _ = series(battery, "charge_starts")
    right.plot(counts, starts, color="#7f6a9e", marker="D", linestyle="--",
               label="平均充电启动次数（右轴）")
    right.set_title("充电占用随车队规模的变化（8 小时班次）")
    right.set_xlabel("AGV 数量 / 台")
    right.set_ylabel("充电占用率")
    right.legend(loc="upper right")
    figure.tight_layout()
    figure.savefig(args.out / "fig_battery_shift.png", bbox_inches="tight")
    plt.close(figure)

    if args.orders.exists():
        battery_o = load(args.orders)
        baseline_o = load(args.baseline_orders)
        figure, (left, right) = plt.subplots(1, 2, figsize=(12.6, 5.0))
        counts, means, stds = series(baseline_o, "makespan_s")
        left.plot(counts, [v / 3600 for v in means], color="#1f5fa8", marker="o",
                  label="基线：无电量模型")
        counts, means, stds = series(battery_o, "makespan_s")
        left.plot(counts, [v / 3600 for v in means], color="#d1495b", marker="^",
                  label="电量模型：600 Wh")
        left.set_title("360 批订单完工时间：电量模型 vs 基线")
        left.set_xlabel("AGV 数量 / 台")
        left.set_ylabel("完工时间 / h")
        left.legend(loc="upper right")
        occupancy = []
        for c in counts:
            group = [num(r, "charging_time_s") for r in battery_o if int(float(r["cars"])) == c]
            ms = statistics.fmean(num(r, "makespan_s") for r in battery_o
                                  if int(float(r["cars"])) == c)
            occupancy.append(statistics.fmean(group) / (c * ms) if ms else 0.0)
        right.plot(counts, occupancy, color="#2f8f4e", marker="s",
                   label="充电占用率")
        right.set_title("充电占用随车队规模的变化（360 批订单）")
        right.set_xlabel("AGV 数量 / 台")
        right.set_ylabel("充电占用率")
        right.legend(loc="upper right")
        figure.tight_layout()
        figure.savefig(args.out / "fig_battery_orders.png", bbox_inches="tight")
        plt.close(figure)
    print("figures written to", args.out)


if __name__ == "__main__":
    main()
