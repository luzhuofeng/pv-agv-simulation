"""Draw the figures used by the LaTeX report.

All figures come from the raw CSVs produced by run_study.py, so they can be
regenerated without rerunning the simulator. Each curve carries its own colour,
marker, legend entry and (where seeds differ) a +/-1 standard deviation band.
"""

import argparse
import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parent
MODES = ("full", "assign", "a", "b")
STYLE = {
    "full": dict(label="完整策略（W25 指派 + 改进 A*）", color="#1f5fa8", marker="o", ls="-"),
    "assign": dict(label="基础路径规划（W25 指派 + 基础搜索）", color="#d1495b", marker="s", ls="--"),
    "a": dict(label="基础指派（P22 方案 A 顺序）", color="#2f8f4e", marker="^", ls="-."),
    "b": dict(label="简化基准（仅计划投料）", color="#7f6a9e", marker="D", ls=":"),
}
DIFFUSION_CAPACITY_PER_HOUR = 9 * 3600.0 / 322.0
MODE_LABEL = {mode: STYLE[mode]["label"] for mode in STYLE}


def setup():
    plt.rcParams.update({
        "font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"],
        "axes.unicode_minus": False,
        "figure.dpi": 120,
        "savefig.dpi": 300,
        "axes.grid": True,
        "grid.alpha": 0.3,
        "axes.titlesize": 13,
        "axes.labelsize": 11,
        "legend.fontsize": 9,
        "legend.framealpha": 0.9,
        "lines.linewidth": 1.8,
    })


def load(path):
    with path.open(newline="", encoding="utf-8") as file:
        return [row for row in csv.DictReader(file) if row.get("exit_code") in ("0", "1")]


def num(row, key):
    try:
        return float(row[key])
    except (KeyError, ValueError):
        return 0.0


def series(rows, mode, metric):
    """Return (car counts, means, stds) for one mode and metric."""
    buckets = defaultdict(list)
    for row in rows:
        if row["mode"] != mode:
            continue
        buckets[int(float(row["cars"]))].append(num(row, metric))
    counts = sorted(buckets)
    means = [statistics.fmean(buckets[c]) for c in counts]
    stds = [statistics.pstdev(buckets[c]) if len(buckets[c]) > 1 else 0.0 for c in counts]
    return counts, means, stds


def knee(counts, means, fraction=0.10):
    """Fleet size where the marginal gain falls below fraction of the best gain."""
    if len(means) < 3:
        return None
    gains = [means[i + 1] - means[i] for i in range(len(means) - 1)]
    best = max(gains)
    for index, gain in enumerate(gains):
        if gain < fraction * best:
            return counts[index], best
    return counts[-1], best


def draw_curve(ax, rows, metric, title, ylabel, modes=MODES, scale=1.0,
               reference=None, reference_label=None):
    handles = []
    for mode in modes:
        counts, means, stds = series(rows, mode, metric)
        if not counts:
            continue
        means = [value * scale for value in means]
        stds = [value * scale for value in stds]
        style = STYLE[mode]
        ax.fill_between(counts, [m - s for m, s in zip(means, stds)],
                        [m + s for m, s in zip(means, stds)],
                        color=style["color"], alpha=0.13, linewidth=0)
        line, = ax.plot(counts, means, color=style["color"], marker=style["marker"],
                        linestyle=style["ls"], label=style["label"], markersize=6,
                        markeredgecolor="white", markeredgewidth=0.6)
        handles.append(line)
    if reference is not None:
        ax.axhline(reference, color="#444444", linestyle=(0, (4, 3)), linewidth=1.4)
        ax.annotate(reference_label or f"{reference:.1f}", xy=(0.02, reference),
                    xycoords=("axes fraction", "data"), xytext=(2, 4),
                    textcoords="offset points", fontsize=9, color="#444444")
    ax.set_title(title)
    ax.set_xlabel("AGV 数量 / 台")
    ax.set_ylabel(ylabel)
    ax.set_xticks(sorted({int(c) for c in series(rows, "full", metric)[0]} |
                         {int(c) for c in series(rows, modes[0], metric)[0]}))
    ax.legend(handles=handles, loc="best")
    return handles


def figure_shift(rows, out):
    counts, means, _ = series(rows, "full", "finished")
    figure, axes = plt.subplots(figsize=(9.2, 5.6))
    draw_curve(axes, rows, "finished",
               "8 小时班次产能随 AGV 数量的变化（10 个随机种子均值 ±1σ）",
               "8 小时内完成批数 / 批",
               reference=DIFFUSION_CAPACITY_PER_HOUR * 8,
               reference_label=f"扩散瓶颈理论产能 {DIFFUSION_CAPACITY_PER_HOUR * 8:.0f} 批/8h")
    point = knee(counts, means)
    if point:
        fleet = point[0]
        value = statistics.fmean([v for c, v in zip(counts, means) if c == fleet])
        axes.annotate(f"产出拐点 ≈ {fleet} 台",
                      xy=(fleet, value), xytext=(-96, -52), textcoords="offset points",
                      fontsize=10, arrowprops={"arrowstyle": "->", "color": "#333333"},
                      bbox={"boxstyle": "round,pad=0.3", "fc": "#fff4d6", "ec": "#c8a04a"})
    figure.tight_layout()
    figure.savefig(out / "fig_shift_finished.png", bbox_inches="tight")
    plt.close(figure)


def figure_marginal(rows, out):
    figure, axes = plt.subplots(figsize=(9.2, 5.2))
    for mode in MODES:
        counts, means, _ = series(rows, mode, "finished")
        if len(counts) < 2:
            continue
        gains = [(counts[i + 1], means[i + 1] - means[i]) for i in range(len(counts) - 1)]
        style = STYLE[mode]
        axes.plot([g[0] for g in gains], [g[1] for g in gains], color=style["color"],
                  marker=style["marker"], linestyle=style["ls"], label=style["label"],
                  markersize=6, markeredgecolor="white")
    axes.axhline(0, color="#555555", linewidth=1)
    axes.set_title("每增加 6 台 AGV 带来的增量产能（8 小时班次）")
    axes.set_xlabel("新增车队的终点规模 / 台")
    axes.set_ylabel("增量完成批数 / 批")
    axes.set_xticks(sorted({int(float(r["cars"])) for r in rows}))
    axes.legend(loc="best")
    figure.tight_layout()
    figure.savefig(out / "fig_shift_marginal.png", bbox_inches="tight")
    plt.close(figure)


def figure_utilization(rows, out):
    figure, axes = plt.subplots(figsize=(9.4, 5.4))
    counts = sorted({int(float(r["cars"])) for r in rows})
    width = 0.2
    for index, mode in enumerate(("full", "assign", "a")):
        util, empty, wait = [], [], []
        for cars in counts:
            group = [r for r in rows if r["mode"] == mode and int(float(r["cars"])) == cars]
            makespan = statistics.fmean(num(r, "makespan_s") for r in group)
            capacity = cars * makespan
            moving = sum(num(r, "moving_s") for r in group)
            util.append(moving / capacity)
            empty.append(sum(num(r, "empty_moving_s") for r in group) / moving if moving else 0)
            wait.append(sum(num(r, "waiting_s") for r in group) / capacity)
        style = STYLE[mode]
        offset = (index - 1) * width
        axes.bar([c + offset for c in counts], [u * (1 - e) for u, e in zip(util, empty)],
                 width=width, color=style["color"], alpha=0.95,
                 label=f"{style['label']}：载货行驶占比")
        axes.bar([c + offset for c in counts], [u * e for u, e in zip(util, empty)],
                 width=width, bottom=[u * (1 - e) for u, e in zip(util, empty)],
                 color=style["color"], alpha=0.45, hatch="//",
                 label=f"{style['label']}：空驶占比")
        axes.plot([c + offset for c in counts], wait, linestyle="", marker="_",
                  markersize=9, markeredgewidth=2, color=style["color"],
                  label=f"{style['label']}：等待占比")
    axes.set_title("车队时间构成：载货行驶 / 空驶 / 等待（占车队总可用时间的比例）")
    axes.set_xlabel("AGV 数量 / 台")
    axes.set_ylabel("占车队总时间比例")
    axes.set_xticks(counts)
    axes.legend(loc="upper left", fontsize=7.5, ncol=1)
    figure.tight_layout()
    figure.savefig(out / "fig_shift_utilization.png", bbox_inches="tight")
    plt.close(figure)


def figure_bottleneck(rows, out):
    figure, (left, right) = plt.subplots(1, 2, figsize=(12.6, 5.0))
    for axes, metric, title, label in (
            (left, "diffusion_starved_s", "扩散瓶颈：入口缺料停机（J_PV 近似口径）",
             "每台扩散机缺料 / (s/h)"),
            (right, "diffusion_blocked_s", "扩散瓶颈：出口缺空篮停机",
             "每台扩散机阻塞 / (s/h)")):
        for mode in MODES:
            counts, values = [], []
            for cars in sorted({int(float(r["cars"])) for r in rows}):
                group = [r for r in rows if r["mode"] == mode and int(float(r["cars"])) == cars]
                if not group:
                    continue
                makespan = statistics.fmean(num(r, "makespan_s") for r in group)
                total = sum(num(r, metric) for r in group)
                counts.append(cars)
                values.append(total / (9.0 * makespan) * 3600.0 / len(group))
            style = STYLE[mode]
            axes.plot(counts, values, color=style["color"], marker=style["marker"],
                      linestyle=style["ls"], label=style["label"], markersize=6,
                      markeredgecolor="white")
        axes.set_title(title)
        axes.set_xlabel("AGV 数量 / 台")
        axes.set_ylabel(label)
        axes.set_ylim(bottom=0)
        axes.legend(loc="best")
    figure.tight_layout()
    figure.savefig(out / "fig_shift_bottleneck.png", bbox_inches="tight")
    plt.close(figure)


def figure_efficiency(rows, out):
    figure, (left, right) = plt.subplots(1, 2, figsize=(12.6, 5.0))
    for mode in MODES:
        counts, empty, wait, tardy = [], [], [], []
        for cars in sorted({int(float(r["cars"])) for r in rows}):
            group = [r for r in rows if r["mode"] == mode and int(float(r["cars"])) == cars]
            if not group:
                continue
            makespan = statistics.fmean(num(r, "makespan_s") for r in group)
            moving = sum(num(r, "moving_s") for r in group)
            counts.append(cars)
            empty.append(sum(num(r, "empty_moving_s") for r in group) / moving if moving else 0)
            wait.append(sum(num(r, "waiting_s") for r in group) / (cars * makespan))
            deliveries = sum(num(r, "deliveries") for r in group)
            tardy.append(sum(num(r, "tardiness_s") for r in group) / deliveries if deliveries else 0)
        style = STYLE[mode]
        left.plot(counts, empty, color=style["color"], marker=style["marker"],
                  linestyle=style["ls"], label=style["label"], markersize=6,
                  markeredgecolor="white")
        right.plot(counts, tardy, color=style["color"], marker=style["marker"],
                   linestyle=style["ls"], label=style["label"], markersize=6,
                   markeredgecolor="white")
    left.set_title("空驶里程占比（空驶 / 总行驶）")
    left.set_xlabel("AGV 数量 / 台")
    left.set_ylabel("空驶占比")
    left.set_ylim(0, 1)
    left.legend(loc="best")
    right.set_title("平均单任务拖期（Σ[C_m−ℓ_m]+ / 交付次数）")
    right.set_xlabel("AGV 数量 / 台")
    right.set_ylabel("平均拖期 / s")
    right.set_ylim(bottom=0)
    right.legend(loc="best")
    figure.tight_layout()
    figure.savefig(out / "fig_shift_efficiency.png", bbox_inches="tight")
    plt.close(figure)


def figure_refusals(rows, out):
    figure, (left, right) = plt.subplots(1, 2, figsize=(12.6, 5.0))
    for mode in MODES:
        counts, refusals, unassigned = [], [], []
        for cars in sorted({int(float(r["cars"])) for r in rows}):
            group = [r for r in rows if r["mode"] == mode and int(float(r["cars"])) == cars]
            if not group:
                continue
            counts.append(cars)
            refusals.append(statistics.fmean(num(r, "route_refusals") for r in group))
            unassigned.append(statistics.fmean(num(r, "unassigned_rounds") for r in group))
        style = STYLE[mode]
        left.plot(counts, refusals, color=style["color"], marker=style["marker"],
                  linestyle=style["ls"], label=style["label"], markersize=6,
                  markeredgecolor="white")
        right.plot(counts, unassigned, color=style["color"], marker=style["marker"],
                   linestyle=style["ls"], label=style["label"], markersize=6,
                   markeredgecolor="white")
    left.set_title("路径申请失败次数（取货/送货/回程规划失败）")
    left.set_xlabel("AGV 数量 / 台")
    left.set_ylabel("平均失败次数 / 次")
    left.set_yscale("symlog")
    left.legend(loc="best")
    right.set_title("“有任务、有空车但全部规划失败”的派单周期数")
    right.set_xlabel("AGV 数量 / 台")
    right.set_ylabel("平均周期数 / 次")
    right.set_yscale("symlog")
    right.legend(loc="best")
    figure.tight_layout()
    figure.savefig(out / "fig_shift_refusals.png", bbox_inches="tight")
    plt.close(figure)


def figure_orders(rows, out):
    figure, (left, right) = plt.subplots(1, 2, figsize=(12.6, 5.0))
    for mode in MODES:
        counts, makespans, complete = [], [], []
        for cars in sorted({int(float(r["cars"])) for r in rows}):
            group = [r for r in rows if r["mode"] == mode and int(float(r["cars"])) == cars]
            if not group:
                continue
            counts.append(cars)
            makespans.append(statistics.fmean(num(r, "makespan_s") for r in group) / 3600.0)
            complete.append(statistics.fmean(num(r, "complete") for r in group))
        style = STYLE[mode]
        left.plot(counts, makespans, color=style["color"], marker=style["marker"],
                  linestyle=style["ls"], label=style["label"], markersize=6,
                  markeredgecolor="white")
        right.plot(counts, complete, color=style["color"], marker=style["marker"],
                   linestyle=style["ls"], label=style["label"], markersize=6,
                   markeredgecolor="white")
    left.set_title("完成 360 批订单的完工时间")
    left.set_xlabel("AGV 数量 / 台")
    left.set_ylabel("完工时间 / h")
    left.set_ylim(bottom=0)
    left.legend(loc="upper right")
    right.set_title("订单完工率（10 个种子中完成全部 360 批的比例）")
    right.set_xlabel("AGV 数量 / 台")
    right.set_ylabel("完工率")
    right.set_ylim(0, 1.05)
    right.set_xticks(sorted({int(float(r["cars"])) for r in rows}))
    right.legend(loc="lower right")
    figure.tight_layout()
    figure.savefig(out / "fig_orders_completion.png", bbox_inches="tight")
    plt.close(figure)


def figure_orders_throughput(rows, out):
    figure, axes = plt.subplots(figsize=(9.2, 5.4))
    for mode in MODES:
        counts, values, completed = [], [], []
        for cars in sorted({int(float(r["cars"])) for r in rows}):
            group = [r for r in rows if r["mode"] == mode and int(float(r["cars"])) == cars
                     and int(float(r["complete"])) == 1]
            if not group:
                continue
            counts.append(cars)
            values.append(statistics.fmean(360.0 * 3600.0 / num(r, "makespan_s") for r in group))
            completed.append(mode)
        style = STYLE[mode]
        axes.plot(counts, values, color=style["color"], marker=style["marker"],
                  linestyle=style["ls"], label=style["label"] + "（仅含完成种子）",
                  markersize=6, markeredgecolor="white")
    axes.axhline(DIFFUSION_CAPACITY_PER_HOUR, color="#444444", linestyle=(0, (4, 3)),
                 linewidth=1.4)
    axes.annotate(f"扩散瓶颈理论产能 {DIFFUSION_CAPACITY_PER_HOUR:.1f} 批/h",
                  xy=(0.02, DIFFUSION_CAPACITY_PER_HOUR), xycoords=("axes fraction", "data"),
                  xytext=(2, 4), textcoords="offset points", fontsize=9, color="#444444")
    axes.set_title("全订单完工后的实际产出率")
    axes.set_xlabel("AGV 数量 / 台")
    axes.set_ylabel("产出率 / (批/h)")
    axes.set_ylim(bottom=0)
    axes.legend(loc="lower right")
    figure.tight_layout()
    figure.savefig(out / "fig_orders_throughput.png", bbox_inches="tight")
    plt.close(figure)


def figure_diagnostics(rows, out):
    categories = [("stalls", "stalls（1500 s 无进展）"),
                  ("deadlock_events", "等待关系成环"),
                  ("idle_stalls", "无任务可做"),
                  ("refused_stalls", "全部规划失败"),
                  ("quiet_events", "长时间无交付"),
                  ("reservation_conflicts", "预约冲突")]
    counts = []
    for key, _ in categories:
        counts.append(sum(num(r, key) for r in rows))
    figure, axes = plt.subplots(figsize=(9.6, 4.6))
    bars = axes.bar([label for _, label in categories], counts, color="#4c72b0", alpha=0.85)
    for bar, value in zip(bars, counts):
        axes.annotate(f"{int(value)}", xy=(bar.get_x() + bar.get_width() / 2, bar.get_height()),
                      xytext=(0, 3), textcoords="offset points", ha="center", fontsize=10)
    axes.set_title("全部实验（主扫描 + 加密 + 返程接单对照）合计的诊断事件计数（共 "
                   f"{len(rows)} 次运行）")
    axes.set_ylabel("事件数 / 次")
    axes.set_ylim(0, max(counts + [1]) * 1.18)
    plt.setp(axes.get_xticklabels(), rotation=18, ha="right")
    figure.tight_layout()
    figure.savefig(out / "fig_diagnostics.png", bbox_inches="tight")
    plt.close(figure)


def figure_curves(directory, out):
    """Average cumulative output and hourly rate from per-run curve CSVs."""
    files = sorted(Path(directory).glob("curve_*.csv"))
    if not files:
        return
    buckets = defaultdict(lambda: defaultdict(list))
    for path in files:
        parts = path.stem.split("_")
        mode, cars = parts[1], int(parts[2])
        with path.open(newline="", encoding="utf-8") as file:
            for row in csv.DictReader(file):
                buckets[(mode, cars)][float(row["time_s"]) / 3600.0].append(
                    float(row["finished"]))
    figure, (left, right) = plt.subplots(1, 2, figsize=(12.8, 5.2))
    colors = plt.cm.viridis([i / max(len({k[1] for k in buckets}) - 1, 1)
                             for i in range(len({k[1] for k in buckets}))])
    palette = {cars: color for cars, color in
               zip(sorted({k[1] for k in buckets}), colors)}
    markers = ["o", "s", "^", "D", "v", "P", "X", "h", "*"]
    for index, key in enumerate(sorted(buckets, key=lambda k: (k[1], k[0]))):
        mode, cars = key
        series_by_time = buckets[key]
        times = sorted(series_by_time)
        means = [statistics.fmean(series_by_time[t]) for t in times]
        left.plot(times, means, color=palette[cars], linewidth=1.8,
                  label=f"{cars} 台 AGV（{MODE_LABEL[mode]}）")
        left.plot(times[::1], means[::1], linestyle="", marker=markers[index % len(markers)],
                  markersize=5, color=palette[cars], markeredgecolor="white",
                  markeredgewidth=0.5)
        hours = means[0] if means else 0.0
        rates = [0.0] + [means[i] - means[i - 1] for i in range(1, len(means))]
        right.plot(times[1:], rates[1:], color=palette[cars], linewidth=1.6,
                   marker=markers[index % len(markers)], markersize=4.5,
                   markeredgecolor="white", markeredgewidth=0.5,
                   label=f"{cars} 台 AGV")
    left.plot([0, 8], [0, DIFFUSION_CAPACITY_PER_HOUR * 8], color="#444444",
              linestyle=(0, (4, 3)), linewidth=1.4)
    left.annotate("扩散瓶颈理论上限", xy=(6.2, DIFFUSION_CAPACITY_PER_HOUR * 6.2),
                  xytext=(-120, -18), textcoords="offset points", fontsize=9,
                  color="#444444", arrowprops={"arrowstyle": "->", "color": "#444444"})
    left.set_title("8 小时班次累计产出曲线（3 个随机种子均值）")
    left.set_xlabel("班次时间 / h")
    left.set_ylabel("累计完成批数 / 批")
    left.set_xlim(0, 8)
    left.set_ylim(bottom=0)
    left.legend(loc="upper left", fontsize=7.5)
    right.axhline(DIFFUSION_CAPACITY_PER_HOUR, color="#444444", linestyle=(0, (4, 3)),
                  linewidth=1.3)
    right.annotate(f"瓶颈产能 {DIFFUSION_CAPACITY_PER_HOUR:.0f} 批/h", xy=(0.03, DIFFUSION_CAPACITY_PER_HOUR),
                   xycoords=("axes fraction", "data"), xytext=(2, 4),
                   textcoords="offset points", fontsize=9, color="#444444")
    right.set_title("每小时产出（累计曲线的差分）")
    right.set_xlabel("班次时间 / h")
    right.set_ylabel("产出 / (批/h)")
    right.set_xlim(0, 8)
    right.set_ylim(bottom=0)
    right.legend(loc="lower right", fontsize=7.5, ncol=2)
    figure.tight_layout()
    figure.savefig(out / "fig_shift_curves.png", bbox_inches="tight")
    plt.close(figure)


def figure_chain(shift, chain_shift, orders, chain_orders, out):
    """Baseline (park return only) versus return-trip dispatch (--chain)."""
    if not chain_shift:
        return
    figure, (left, right) = plt.subplots(1, 2, figsize=(12.6, 5.2))
    style_base = dict(color="#1f5fa8", marker="o", linestyle="-")
    style_chain = dict(color="#d1495b", marker="^", linestyle="--")
    counts, means, stds = series(shift, "full", "finished")
    _, chain_means, chain_stds = series(chain_shift, "full", "finished")
    left.plot(counts, means, label="基线：仅停靠位派单", **style_base)
    left.fill_between(counts, [m - s for m, s in zip(means, stds)],
                      [m + s for m, s in zip(means, stds)], color=style_base["color"], alpha=0.12)
    left.plot(counts, chain_means, label="修正后：返程接单（--chain）", **style_chain)
    left.fill_between(counts, [m - s for m, s in zip(chain_means, chain_stds)],
                      [m + s for m, s in zip(chain_means, chain_stds)],
                      color=style_chain["color"], alpha=0.12)
    left.set_title("8 小时班次：完成批数（返程接单前后对照）")
    left.set_xlabel("AGV 数量 / 台")
    left.set_ylabel("完成批数 / 批")
    left.set_xticks(counts)
    left.legend(loc="upper left")
    counts, means, stds = series(orders, "full", "makespan_s")
    _, chain_means, chain_stds = series(chain_orders, "full", "makespan_s")
    right.plot(counts, [v / 3600 for v in means], label="基线：仅停靠位派单", **style_base)
    right.fill_between(counts, [(m - s) / 3600 for m, s in zip(means, stds)],
                       [(m + s) / 3600 for m, s in zip(means, stds)],
                       color=style_base["color"], alpha=0.12)
    right.plot(counts, [v / 3600 for v in chain_means], label="修正后：返程接单（--chain）",
               **style_chain)
    right.fill_between(counts, [(m - s) / 3600 for m, s in zip(chain_means, chain_stds)],
                       [(m + s) / 3600 for m, s in zip(chain_means, chain_stds)],
                       color=style_chain["color"], alpha=0.12)
    right.set_title("360 批订单：完工时间（返程接单前后对照）")
    right.set_xlabel("AGV 数量 / 台")
    right.set_ylabel("完工时间 / h")
    right.set_xticks(counts)
    right.legend(loc="upper right")
    figure.tight_layout()
    figure.savefig(out / "fig_chain.png", bbox_inches="tight")
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shift", type=Path, default=ROOT / "shift_results.csv")
    parser.add_argument("--orders", type=Path, default=ROOT / "orders_results.csv")
    parser.add_argument("--shift-chain", type=Path, default=ROOT / "shift_chain_results.csv")
    parser.add_argument("--orders-chain", type=Path, default=ROOT / "orders_chain_results.csv")
    parser.add_argument("--shift-refine", type=Path, default=ROOT / "shift_refine_results.csv")
    parser.add_argument("--orders-refine", type=Path, default=ROOT / "orders_refine_results.csv")
    parser.add_argument("--curves", type=Path, default=ROOT / "report" / "curves")
    parser.add_argument("--out", type=Path, default=ROOT / "report" / "figures")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    setup()
    shift = load(args.shift)
    orders = load(args.orders)
    figure_shift(shift, args.out)
    figure_marginal(shift, args.out)
    figure_utilization(shift, args.out)
    figure_bottleneck(shift, args.out)
    figure_efficiency(shift, args.out)
    figure_refusals(shift, args.out)
    figure_orders(orders, args.out)
    figure_orders_throughput(orders, args.out)
    all_rows = list(shift + orders)
    for extra in (args.shift_chain, args.orders_chain, args.shift_refine, args.orders_refine):
        if extra.exists():
            all_rows += load(extra)
    figure_diagnostics(all_rows, args.out)
    chain_shift = load(args.shift_chain) if args.shift_chain.exists() else []
    chain_orders = load(args.orders_chain) if args.orders_chain.exists() else []
    figure_chain(shift, chain_shift, orders, chain_orders, args.out)
    if args.curves.exists():
        figure_curves(args.curves, args.out)
    print(f"figures written to {args.out}")


if __name__ == "__main__":
    main()
