"""Generate the LaTeX tables used by the report from the raw result CSVs."""

import argparse
import csv
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODES = ("full", "assign", "a", "b")
MODE_TEX = {
    "full": "完整策略",
    "assign": "基础路径规划",
    "a": "基础指派",
    "b": "简化基准",
}


def load(path):
    with path.open(newline="", encoding="utf-8") as file:
        return [row for row in csv.DictReader(file) if row.get("exit_code") in ("0", "1")]


def num(row, key):
    try:
        return float(row[key])
    except (KeyError, ValueError):
        return 0.0


def group(rows, mode, cars):
    return [r for r in rows if r["mode"] == mode and int(float(r["cars"])) == cars]


def mean_sd(values):
    if not values:
        return 0.0, 0.0
    if len(values) == 1:
        return values[0], 0.0
    return statistics.fmean(values), statistics.pstdev(values)


def counts(rows):
    return sorted({int(float(r["cars"])) for r in rows})


def derived(rows):
    """Aggregate one mode/fleet group into the reported quantities."""
    makespan = statistics.fmean(num(r, "makespan_s") for r in rows)
    cars = int(float(rows[0]["cars"]))
    capacity = cars * makespan if makespan else 0.0
    runs = len(rows)
    moving = sum(num(r, "moving_s") for r in rows) / runs
    empty = sum(num(r, "empty_moving_s") for r in rows) / runs
    deliveries = sum(num(r, "deliveries") for r in rows)
    return {
        "makespan": makespan,
        "utilization": moving / capacity if capacity else 0.0,
        "empty_share": empty / moving if moving else 0.0,
        "waiting_share": sum(num(r, "waiting_s") for r in rows) / runs / capacity if capacity else 0.0,
        "starved_per_hour": sum(num(r, "diffusion_starved_s") for r in rows) / runs
        / (9.0 * makespan) * 3600.0 if makespan else 0.0,
        "blocked_per_hour": sum(num(r, "diffusion_blocked_s") for r in rows) / runs
        / (9.0 * makespan) * 3600.0 if makespan else 0.0,
        "tardy_per_batch": sum(num(r, "tardiness_s") for r in rows) / deliveries if deliveries else 0.0,
        "finished": statistics.fmean(num(r, "finished") for r in rows),
        "throughput": statistics.fmean(num(r, "throughput_batches_h") for r in rows),
        "completion": statistics.fmean(num(r, "complete") for r in rows),
        "refusals": statistics.fmean(num(r, "route_refusals") for r in rows),
        "unassigned": statistics.fmean(num(r, "unassigned_rounds") for r in rows),
        "pending": statistics.fmean(num(r, "pending_tasks") for r in rows),
    }


def table_shift_detail(rows, mode, caption, label):
    lines = [
        r"\begin{table}[htbp]\centering\small",
        rf"\caption{{{caption}}}\label{{{label}}}",
        r"\begin{tabular}{rrrrrrrrrrr}\toprule",
        r"AGV & 完成批数 & 产出率 & 利用率 & 空驶占比 & 等待占比 & 缺料 & 阻塞 & 拖期 & 失败 & 无指派对 \\",
        r" & /批 & /(批/h) & & & & /(s/h) & /(s/h) & /(s/批) & /次 & 周期数 \\",
        r"\midrule",
    ]
    for cars in counts(rows):
        subset = group(rows, mode, cars)
        if not subset:
            continue
        stats = derived(subset)
        lines.append(
            f"{cars} & {stats['finished']:.1f} & {stats['throughput']:.2f} & "
            f"{stats['utilization']:.3f} & {stats['empty_share']:.3f} & "
            f"{stats['waiting_share']:.3f} & {stats['starved_per_hour']:.0f} & "
            f"{stats['blocked_per_hour']:.0f} & {stats['tardy_per_batch']:.0f} & "
            f"{stats['refusals']:.0f} & {stats['unassigned']:.0f} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}", ""]
    return "\n".join(lines)


def table_compare(rows, metric, caption, label, fmt="{:.1f}", modes=MODES):
    lines = [
        r"\begin{table}[htbp]\centering\small",
        rf"\caption{{{caption}}}\label{{{label}}}",
        r"\begin{tabular}{r" + "r" * len(modes) + r"}\toprule",
        "AGV 数量 / 台 & " + " & ".join(MODE_TEX[m] for m in modes) + r" \\",
        r"\midrule",
    ]
    for cars in counts(rows):
        cells = []
        for mode in modes:
            subset = group(rows, mode, cars)
            if not subset:
                cells.append("--")
                continue
            if metric == "makespan_hours":
                value = derived(subset)["makespan"] / 3600.0
                cells.append(fmt.format(value))
            elif metric == "completion":
                cells.append(fmt.format(derived(subset)["completion"]))
            else:
                value = statistics.fmean(num(r, metric) for r in subset)
                cells.append(fmt.format(value))
        lines.append(f"{cars} & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}", ""]
    return "\n".join(lines)


def table_compare_sd(rows, metric, caption, label, scale=1.0, digits=1):
    """Mean over seeds with the seed standard deviation in brackets."""
    lines = [
        r"\begin{table}[htbp]\centering\small",
        rf"\caption{{{caption}}}\label{{{label}}}",
        r"\begin{tabular}{r" + "r" * len(MODES) + r"}\toprule",
        "AGV 数量 / 台 & " + " & ".join(MODE_TEX[m] for m in MODES) + r" \\",
        r"\midrule",
    ]
    for cars in counts(rows):
        cells = []
        for mode in MODES:
            subset = group(rows, mode, cars)
            if not subset:
                cells.append("--")
                continue
            mean, sd = mean_sd([num(r, metric) * scale for r in subset])
            cells.append(f"{mean:.{digits}f} ({sd:.{digits}f})")
        lines.append(f"{cars} & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shift", type=Path, default=ROOT / "shift_results.csv")
    parser.add_argument("--orders", type=Path, default=ROOT / "orders_results.csv")
    parser.add_argument("--shift-chain", type=Path, default=ROOT / "shift_chain_results.csv")
    parser.add_argument("--orders-chain", type=Path, default=ROOT / "orders_chain_results.csv")
    parser.add_argument("--refine", type=Path, default=ROOT / "shift_refine_results.csv")
    parser.add_argument("--orders-refine", type=Path, default=ROOT / "orders_refine_results.csv")
    parser.add_argument("--out", type=Path, default=ROOT / "report" / "tables")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    shift = load(args.shift)
    orders = load(args.orders)

    def chain_table(chain_shift, chain_orders):
        lines = [
            r"\begin{table}[htbp]\centering\footnotesize",
            r"\caption{返程接单（--chain）与基线的同条件对照（完整策略，10 个随机种子均值）}"
            r"\label{tab:chain}",
            r"\begin{tabular}{rrrrrrrr}\toprule",
            r"AGV & 基线批数 & 接单批数 & 提升 & 基线完工/h & 接单完工/h & 缩短 & 接单次数 \\",
            r" & /批 & /批 & & & & & /次 \\",
            r"\midrule",
        ]
        for cars in counts(shift):
            base = group(shift, "full", cars)
            chained = group(chain_shift, "full", cars)
            if not base or not chained:
                continue
            finished_b = derived(base)["finished"]
            finished_c = derived(chained)["finished"]
            makespan_b = derived(group(orders, "full", cars))["makespan"] / 3600.0
            makespan_c = derived(group(chain_orders, "full", cars))["makespan"] / 3600.0
            chains = statistics.fmean(num(r, "chained_trips") for r in chained)
            lines.append(
                f"{cars} & {finished_b:.1f} & {finished_c:.1f} & "
                f"{100 * (finished_c - finished_b) / finished_b:+.1f}\\% & "
                f"{makespan_b:.2f} & {makespan_c:.2f} & "
                f"{100 * (makespan_b - makespan_c) / makespan_b:+.1f}\\% & {chains:.0f} \\\\")
        lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}", ""]
        return "\n".join(lines)

    files = {
        "tab_shift_full.tex": table_shift_detail(
            shift, "full", "8 小时班次：完整策略的产出与车队指标（10 个随机种子均值）",
            "tab:shiftfull"),
        "tab_shift_modes_finished.tex": table_compare(
            shift, "finished", "8 小时班次完成批数：四种策略对比（均值）", "tab:shiftmodesfinished"),
        "tab_orders_makespan.tex": table_compare_sd(
            orders, "makespan_s", "360 批订单完工时间 / h：四种策略对比（均值与种子标准差）",
            "tab:ordersmakespan", scale=1 / 3600.0, digits=2),
        "tab_orders_completion.tex": table_compare(
            orders, "completion", "360 批订单完工率：四种策略对比", "tab:orderscompletion",
            fmt="{:.1f}"),
        "tab_orders_full.tex": table_shift_detail(
            orders, "full", "360 批订单：完整策略的完工与车队指标（10 个随机种子均值）",
            "tab:ordersfull"),
    }
    if args.refine.exists():
        refine = load(args.refine)
        files["tab_refine.tex"] = table_compare(
            refine, "finished", "拐点附近以 2 台为步长的加密扫描：8 小时完成批数",
            "tab:refine")
    if args.orders_refine.exists():
        orders_refine = load(args.orders_refine)
        files["tab_refine_orders.tex"] = table_compare_sd(
            orders_refine, "makespan_s", "拐点附近以 2 台为步长的加密扫描：360 批订单完工时间 / h",
            "tab:refineorders", scale=1 / 3600.0, digits=2)
    if args.shift_chain.exists() and args.orders_chain.exists():
        files["tab_chain.tex"] = chain_table(load(args.shift_chain), load(args.orders_chain))
    for name, content in files.items():
        if not content:
            continue
        (args.out / name).write_text(content, encoding="utf-8")
        print(f"written {args.out / name}")


if __name__ == "__main__":
    main()
