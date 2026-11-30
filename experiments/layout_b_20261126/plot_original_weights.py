"""Redraw original-layout congestion weights using matched road coordinates."""

import csv
import math
import argparse
from itertools import product
from pathlib import Path

from plot_layout_experiment import (
    HERE, MUTED, ROAD_METRICS, draw_road_bars, heading, save, style, widest_changes,
)
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap, Normalize, TwoSlopeNorm


SOURCE = HERE / "图表" / "Z轴放大版" / "60辆_逐路段对照.csv"
OUT = HERE / "图表" / "原图三维_Z轴放大版"
WEIGHTS = (0.0, 0.75, 1.5)
METRICS = ("entries", "peak_pct", "shift_occupancy_pct")


def original_roads():
    roads = {w: {} for w in WEIGHTS}
    with SOURCE.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if int(row["cars"]) != 60:
                raise ValueError("Expected original-layout data from 60 vehicles")
            w = float(row["weight"])
            key = ((int(row["x0_m"]), int(row["y0_m"])),
                   (int(row["x1_m"]), int(row["y1_m"])))
            if key in roads[w]:
                raise ValueError(f"Duplicate road {key} at weight {w}")
            values = {metric: float(row[f"{metric}_original"]) for metric in METRICS}
            if any(not math.isfinite(v) or v < 0 for v in values.values()):
                raise ValueError(f"Invalid road metrics {key} at weight {w}")
            roads[w][key] = values
    segments = sorted(roads[0])
    if len(segments) != 256 or any(data.keys() != roads[0].keys() for data in roads.values()):
        raise ValueError("Need 256 matched public segments at all three weights")
    return segments, roads


def make_view(segments, roads, spec, out, *, absolute_only=False):
    field, title, unit, diff_unit, increment, cmap = spec
    values = {w: np.array([roads[w][key][field] for key in segments]) for w in WEIGHTS}
    cap = increment * math.ceil(max(group.max() for group in values.values()) / increment)
    if absolute_only:
        fig = plt.figure(figsize=(15.8, 7.7), facecolor="white")
        heading(fig, f"原地图 · {title}三维对照",
                "60 辆 AGV  ·  8 小时班次  ·  四个配对复测种子  ·  256 条公开路段")
        for i, (weight, group) in enumerate(values.items()):
            left = 0.034 + 0.323 * i
            ax = fig.add_axes((left, 0.137, 0.291, 0.668), projection="3d")
            draw_road_bars(ax, segments, group, Normalize(0, cap), plt.get_cmap(cmap))
            fig.text(left + 0.1455, 0.841, f"系数 {weight:g}（{unit}）",
                     ha="center", fontsize=12, weight="bold")
        fig.text(0.055, 0.065, "三图共用 Z 轴刻度、色标和视角。每根柱对应同一物理路段。",
                 fontsize=10, color=MUTED)
        save(fig, out, f"60辆_原地图_{title}_系数对照")
        return
    changes = {w: values[w] - values[0] for w in WEIGHTS[1:]}
    step = 1 if field == "peak_pct" else 50
    dcap = max(step, step * math.ceil(max(np.abs(group).max() for group in changes.values()) / step))
    fig = plt.figure(figsize=(15.8, 10.7), facecolor="white")
    heading(fig, f"原地图 · {title}三维对照",
            "60 辆 AGV  ·  8 小时班次  ·  同一组四个复测种子  ·  256 条公开路段")
    delta_cmap = LinearSegmentedColormap.from_list(
        "original_map_weights", [(0, "#125aab"), (0.39, "#8bbbd8"), (0.5, "#eef1f3"),
                                 (0.61, "#ec9d7a"), (1, "#b72825")])
    for i, (weight, group) in enumerate(values.items()):
        left = 0.034 + 0.323 * i
        ax = fig.add_axes((left, 0.493, 0.291, 0.345), projection="3d")
        draw_road_bars(ax, segments, group, Normalize(0, cap), plt.get_cmap(cmap))
        fig.text(left + 0.1455, 0.841, f"系数 {weight:g}（{unit}）",
                 ha="center", fontsize=12, weight="bold")
    for i, (weight, group) in enumerate(changes.items()):
        left = 0.028 + 0.492 * i
        ax = fig.add_axes((left, 0.137, 0.458, 0.315), projection="3d")
        diff_norm = TwoSlopeNorm(vmin=-dcap, vcenter=0, vmax=dcap)
        draw_road_bars(ax, segments, group, diff_norm, delta_cmap, diff_view=True)
        fig.text(left + 0.229, 0.468, f"系数 {weight:g} − 系数 0（{diff_unit}）",
                 ha="center", fontsize=12, weight="bold")
        low, high = widest_changes(group, segments)
        fig.text(left + 0.046, 0.083, f"最大下降  {low} {diff_unit}", fontsize=9.5)
        fig.text(left + 0.046, 0.058, f"最大上升  {high} {diff_unit}", fontsize=9.5)
    fig.text(0.055, 0.027, "上排共用绝对值刻度。下排使用同一对称差值刻度放大变化，红柱增加，蓝柱减少。",
             fontsize=10, color=MUTED)
    save(fig, out, f"60辆_原地图_{title}_系数对照_Z轴放大")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--absolute-only", action="store_true")
    args = parser.parse_args()
    segments, roads = original_roads()
    args.out.mkdir(parents=True, exist_ok=True)
    if not args.absolute_only:
        with (args.out / "60辆_原地图各系数逐路段数据.csv").open(
                "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(("weight", "x0_m", "y0_m", "x1_m", "y1_m", *METRICS,
                             *(f"{metric}_delta_vs_0" for metric in METRICS)))
            for w, (a, b) in product(WEIGHTS, segments):
                data = roads[w][a, b]
                writer.writerow((w, *a, *b, *(data[m] for m in METRICS),
                                 *(data[m] - roads[0][a, b][m] for m in METRICS)))
    style()
    for spec in ROAD_METRICS:
        make_view(segments, roads, spec, args.out, absolute_only=args.absolute_only)


if __name__ == "__main__":
    main()
