"""Enlarge the four road-load views and map paired differences."""

import csv
import math
from pathlib import Path

from plot_road_load import OUT, WEIGHTS, draw, font_manager, np, plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.colors import Normalize, TwoSlopeNorm
from matplotlib.ticker import PercentFormatter


DETAIL = OUT / "放大与差值"
COUNTS = "mean_traversals_per_shift"
PEAK = "mean_peak_60s_occupancy"
METRICS = (
    (COUNTS, "班次通行量", "次／班", "YlGnBu", 500),
    (PEAK, "60 秒峰值占用", "百分点", "YlOrRd", 0.1),
)


def read_rows():
    source = OUT / "60辆逐路段负载.csv"
    with source.open(encoding="utf-8-sig", newline="") as file:
        records = list(csv.DictReader(file))
    by_weight = {weight: {} for weight in WEIGHTS}
    for record in records:
        row = {key: float(value) for key, value in record.items()}
        track = int(row["track"])
        group = by_weight[row["weight"]]
        if track in group:
            raise ValueError(f"Duplicate track {track}")
        group[track] = row
    reference, treatment = (by_weight[w] for w in WEIGHTS)
    if len(reference) != 256 or reference.keys() != treatment.keys():
        raise ValueError("The two views must cover the same 256 public tracks")
    deltas = []
    for track, baseline in reference.items():
        candidate = treatment[track]
        if any(baseline[key] != candidate[key] for key in ("x0", "x1", "y0", "y1")):
            raise ValueError(f"Geometry changed for track {track}")
        deltas.append({**baseline, COUNTS: candidate[COUNTS] - baseline[COUNTS],
                       PEAK: 100 * (candidate[PEAK] - baseline[PEAK])})
    return by_weight, deltas


def center(row):
    return (row["x0"] + row["x1"]) / 2, (row["y0"] + row["y1"]) / 2


def caption(fig, title, subtitle):
    fig.text(0.055, 0.945, title, fontsize=21, weight="bold")
    fig.text(0.055, 0.895, subtitle, fontsize=10.5, color="#425a6c")


def unit_value(value, is_peak):
    return f"{value:.2%}" if is_peak else f"{value:,.2f} 次"


def one_detail(rows, weight, metric, title, cmap_name, limit):
    fig = plt.figure(figsize=(10, 7.2), facecolor="white")
    peak = metric == PEAK
    caption(fig, f"{title} · 拥堵系数 {weight:g}",
            "60 辆 AGV · 8 小时班次 · 四个配对复测种子 · 256 条公开路段")
    cmap = plt.get_cmap(cmap_name)
    norm = Normalize(0, limit)
    ax3 = fig.add_axes((0.025, 0.135, 0.86, 0.74), projection="3d")
    draw(ax3, rows, metric, limit, cmap, peak)
    ax3.set(xticks=np.arange(0, 35, 4), yticks=np.arange(4, 29, 4))
    ax3.view_init(elev=38, azim=-60)
    cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap),
                      cax=fig.add_axes((0.885, 0.32, 0.018, 0.36)))
    if peak:
        cb.ax.yaxis.set_major_formatter(PercentFormatter(1))
    else:
        cb.set_label("次／班")

    top = max(rows, key=lambda row: row[metric])
    x, y = center(top)
    fig.text(0.055, 0.088,
             f"最高柱对应路段 {int(top['track'])}，中点（{x:g}, {y:g}），"
             f"{unit_value(top[metric], peak)}。", fontsize=10.5)
    if peak:
        definition = "对每条路段和每次仿真取最高完整 60 秒占用率，再跨四次取平均。"
    else:
        total = sum(row[metric] for row in rows)
        definition = f"全网每班平均 {total:,.2f} 次路段通行。一趟运输可经过多条路段。"
    fig.text(0.055, 0.048, definition, fontsize=9.5, color="#425a6c")
    return fig


def difference(deltas):
    fig = plt.figure(figsize=(13, 7.1), facecolor="white")
    caption(fig, "路段负载变化 · 系数 1.5 减 0",
            "60 辆 AGV · 四个配对复测种子 · 红柱向上为增加，蓝柱向下为减少")
    for index, (metric, title, unit, _, _) in enumerate(METRICS):
        left = (0.016, 0.503)[index]
        cap = max(abs(row[metric]) for row in deltas)
        cap = math.ceil(cap / 100) * 100 if metric == COUNTS else math.ceil(cap)
        cmap = plt.get_cmap("RdBu_r")
        norm = TwoSlopeNorm(vmin=-cap, vcenter=0, vmax=cap)
        ax = fig.add_axes((left, 0.19, 0.46, 0.60), projection="3d")
        ax.set_title(f"{title}变化（{unit}）", fontsize=13, y=0.98)
        x0, x1, y0, y1, values = (
            np.array([row[key] for row in deltas]) for key in ("x0", "x1", "y0", "y1", metric)
        )
        width = np.where(x0 == x1, 0.2, 0.68)
        depth = np.where(y0 == y1, 0.2, 0.68)
        for a, b, c, d in zip(x0, x1, y0, y1):
            ax.plot((a, b), (c, d), (0, 0), color="#7f8e9a", linewidth=0.65)
        ax.bar3d((x0 + x1 - width) / 2, (y0 + y1 - depth) / 2, np.minimum(values, 0),
                 width, depth, np.abs(values), color=cmap(norm(values)), shade=True,
                 linewidth=0.12, edgecolor="#687b8833")
        ax.set(xlim=(-1, 35), ylim=(3, 29), zlim=(-cap, cap),
               xticks=(0, 8, 16, 24, 32), yticks=(4, 12, 20, 28),
               zticks=np.linspace(-cap, cap, 5))
        ax.set_xlabel("X（米）")
        ax.set_ylabel("Y（米）")
        ax.set_box_aspect((36, 26, 24))
        ax.set_proj_type("ortho")
        ax.view_init(elev=25, azim=-65)
        ax.tick_params(pad=1, labelsize=9)
        step = 0.04
        low, high = min(deltas, key=lambda r: r[metric]), max(deltas, key=lambda r: r[metric])
        for i, (label, row) in enumerate((("最大降幅", low), ("最大增幅", high))):
            x, y = center(row)
            fig.text(left + 0.04, 0.13 - i * step,
                     f"{label}  路段 {int(row['track'])}（{x:g}, {y:g}）  {row[metric]:+.2f} {unit}",
                     fontsize=10)
    fig.text(0.055, 0.033, "路网线位于零平面。比较的是同一路段、同一时间口径下的变化。",
             fontsize=9.5, color="#425a6c")
    return fig


def main():
    by_weight, deltas = read_rows()
    font = Path("C:/Windows/Fonts/msyh.ttc")
    if font.exists():
        font_manager.fontManager.addfont(str(font))
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=str(font)).get_name()
    plt.rcParams.update({"pdf.fonttype": 42, "text.color": "#162736"})
    DETAIL.mkdir(exist_ok=True)
    with PdfPages(DETAIL / "60辆路网负载放大与差值.pdf") as pdf:
        for metric, title, _, cmap, step in METRICS:
            limit = step * math.ceil(max(row[metric] for group in by_weight.values()
                                        for row in group.values()) / step)
            for weight, group in by_weight.items():
                fig = one_detail(list(group.values()), weight, metric, title, cmap, limit)
                fig.savefig(DETAIL / f"{title}_系数{weight:g}.png", dpi=220)
                pdf.savefig(fig)
                plt.close(fig)
        fig = difference(deltas)
        fig.savefig(DETAIL / "路段负载差值.png", dpi=220)
        pdf.savefig(fig)
        plt.close(fig)
    with (DETAIL / "逐路段差值.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("track", "x0_m", "y0_m", "x1_m", "y1_m", "delta_traversals_per_shift",
                         "delta_peak_60s_occupancy_percentage_points"))
        writer.writerows((int(row["track"]), row["x0"], row["y0"], row["x1"], row["y1"],
                          row[COUNTS], row[PEAK]) for row in deltas)


if __name__ == "__main__":
    main()
