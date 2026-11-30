"""Plot like-for-like layout effects and three-dimensional public-road loads."""

import argparse
import csv
import math
import sys
from collections import defaultdict
from itertools import product
from pathlib import Path
from statistics import mean

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap, Normalize, TwoSlopeNorm
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator
from mpl_toolkits.mplot3d.art3d import Line3DCollection

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "high_fleet_b_20261126"))
from plot_road_load import eligible_tracks, sha256, track_load

LAYOUTS = ("original", "modified")
MAP_LABEL = {"original": "原地图", "modified": "改造地图"}
MAP_COLORS = {"original": "#477b9e", "modified": "#c47133"}
SEED_COUNT = 4
HORIZON = 28800.0
PEAK_WINDOW = 60.0
METRICS = (
    ("finished", "完工量", "批／班", 1),
    ("road_wait_per_batch_s", "单批道路等待", "秒／批", 1),
    ("distance_per_batch_m", "单批累计车程", "米／批", 1),
    ("road_peak_occupancy", "班次最高道路占用", "百分点", 100),
)
ROAD_METRICS = (
    ("peak_pct", "路段60秒峰值占用", "%", "百分点", 10, "YlOrRd"),
    ("entries", "路段班次通行量", "次／班", "次／班", 500, "YlGnBu"),
)
INK = "#142c41"
MUTED = "#536979"


def style():
    font = Path("C:/Windows/Fonts/msyh.ttc")
    if font.exists():
        font_manager.fontManager.addfont(str(font))
        family = font_manager.FontProperties(fname=str(font)).get_name()
        plt.rcParams["font.family"] = family
    plt.rcParams.update({
        "font.size": 10, "axes.labelcolor": INK, "text.color": INK,
        "axes.spines.top": False, "axes.spines.right": False,
        "pdf.fonttype": 42, "axes.unicode_minus": False,
    })


def read_runs(path):
    by_key = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            key = row["layout"], int(row["cars"]), float(row["weight"]), int(row["seed"])
            if (key in by_key or key[0] not in LAYOUTS or
                    abs(float(row["makespan_s"]) - HORIZON) > 0.001 or
                    any(int(row[field]) != 0 for field in
                        ("exit_code", "reservation_conflicts", "stalls", "deadlock_events"))):
                raise ValueError(f"Unexpected, duplicate or invalid simulation: {key}")
            by_key[key] = row
    if not by_key:
        raise ValueError("No paired runs available")
    _, cars, weights, seeds = (sorted(set(values)) for values in zip(*by_key))
    if len(seeds) != SEED_COUNT or set(by_key) != set(product(LAYOUTS, cars, weights, seeds)):
        raise ValueError("The runs must form a complete four-seed paired layout matrix")
    return by_key, cars, weights, seeds


def heading(fig, title, sub):
    fig.text(0.055, 0.955, title, fontsize=20, weight="bold", va="top")
    fig.text(0.055, 0.895, sub, fontsize=10, color=MUTED, va="top")


def save(fig, directory, name):
    for suffix in ("png", "pdf"):
        fig.savefig(directory / f"{name}.{suffix}", dpi=250, facecolor="white")
    plt.close(fig)


def heatmaps(directory, runs, cars, weights, seeds):
    fig, axes = plt.subplots(2, 2, figsize=(10.9, 7.5), facecolor="white")
    fig.subplots_adjust(left=0.11, right=0.95, top=0.79, bottom=0.13, wspace=0.36, hspace=0.62)
    heading(fig, "改图对完工和道路效率的影响",
            "8 小时班次  ·  单元格均为同车数、同系数、同种子的配对差值均值")
    cmap = plt.get_cmap("RdBu_r")
    for ax, (field, text, unit, scale) in zip(axes.flat, METRICS):
        matrix = np.array([
            [mean(scale * (float(runs["modified", car, weight, seed][field]) -
                           float(runs["original", car, weight, seed][field]))
                  for seed in seeds) for weight in weights] for car in cars
        ])
        limit = max(float(np.max(np.abs(matrix))), 0.01)
        im = ax.imshow(matrix, cmap=cmap, vmin=-limit, vmax=limit, aspect="auto")
        ax.set_title(f"{text}变化（{unit}）", fontsize=11.5, pad=8)
        ax.set(xticks=np.arange(len(weights)), yticks=np.arange(len(cars)),
               xticklabels=[f"{w:g}" for w in weights], yticklabels=cars,
               xlabel="拥堵系数", ylabel="车数（辆）")
        ax.set_xticks(np.arange(len(weights) + 1) - 0.5, minor=True)
        ax.set_yticks(np.arange(len(cars) + 1) - 0.5, minor=True)
        ax.grid(which="minor", color="white", linewidth=1)
        ax.tick_params(which="minor", bottom=False, left=False)
        for y, x in np.ndindex(matrix.shape):
            v = matrix[y, x]
            label = f"{v:+.2f}" if abs(v) >= 0.005 else "0.00"
            ax.text(x, y, label, ha="center", va="center", weight="bold",
                    color="white" if abs(v) >= 0.62 * limit else INK)
        fig.colorbar(im, ax=ax, pad=0.04, fraction=0.055, ticks=(-limit, 0, limit),
                     format=lambda value, _: f"{value:+.2f}")
    fig.text(0.055, 0.026,
             "差值 = 改造地图 − 原地图。红色为数值增加，蓝色为数值减少。每格 4 个配对班次。",
             fontsize=9, color=MUTED)
    save(fig, directory, "01_完工与道路效率差值")


def absolute_chart(directory, runs, cars, weights, seeds):
    fig, axes = plt.subplots(2, len(cars), figsize=(11.5, 6.2), sharey="row", facecolor="white")
    fig.subplots_adjust(left=0.105, right=0.98, top=0.76, bottom=0.15, wspace=0.25, hspace=0.47)
    heading(fig, "车队规模与拥堵系数对完工和等待的影响",
            "点为四个班次均值  ·  误差线覆盖这四次观测的最小值至最大值")
    handles = [Line2D([], [], marker="o" if layout == "original" else "s",
                      color=MAP_COLORS[layout], label=MAP_LABEL[layout],
                      linestyle="--" if layout == "original" else "-")
               for layout in LAYOUTS]
    fig.legend(handles=handles, loc="upper right", bbox_to_anchor=(0.98, 0.865),
               ncol=2, frameon=False)
    x = np.arange(len(weights))
    for i, (field, label, unit, _) in enumerate(METRICS[:2]):
        for j, car in enumerate(cars):
            ax = axes[i, j]
            for layout, shape, shift in zip(LAYOUTS, ("o", "s"), (-0.045, 0.045)):
                values = [[float(runs[layout, car, w, s][field]) for s in seeds] for w in weights]
                center = np.array([mean(group) for group in values])
                low = center - np.array([min(group) for group in values])
                high = np.array([max(group) for group in values]) - center
                ax.errorbar(x + shift, center, yerr=(low, high), marker=shape, markersize=4.5,
                            color=MAP_COLORS[layout], linestyle="--" if shape == "o" else "-",
                            linewidth=1.3, capsize=3)
            ax.set(xlim=(-0.35, len(weights) - 0.65), xticks=x,
                   xticklabels=[f"{w:g}" for w in weights], axisbelow=True)
            ax.grid(axis="y", color="#dce4e9", linewidth=0.75)
            ax.yaxis.set_major_locator(MaxNLocator(5))
            if j == 0:
                ax.set_ylabel(f"{label}（{unit}）")
            if i == 0:
                ax.set_title(f"{car} 辆", fontsize=11.5, pad=8)
            else:
                ax.set_xlabel("拥堵系数")
    fig.text(0.055, 0.027, "上下两行分别统一纵轴尺度。道路等待按完工批次归一化。",
             fontsize=9, color=MUTED)
    save(fig, directory, "02_完工与等待对照")


def road_keys(grid_path):
    return {track: tuple(tuple(endpoint) for endpoint in row["endpoints"])
            for track, row in eligible_tracks(grid_path).items()}


def aggregate_roads(runs, car, weights, seeds):
    grid_paths = {}
    for layout in LAYOUTS:
        paths = {Path(runs[layout, car, w, seed]["grid_path"]) for w, seed in product(weights, seeds)}
        if len(paths) != 1:
            raise ValueError(f"Multiple grid exports for {layout}")
        grid_paths[layout] = paths.pop()
    keys = {layout: road_keys(path) for layout, path in grid_paths.items()}
    segments = sorted(set(keys["original"].values()))
    if (set(segments) != set(keys["modified"].values()) or
            any(len(by_track) != len(segments) for by_track in keys.values())):
        raise ValueError("Physical public-road geometries differ or contain duplicate segments")
    road_length = sum(math.dist(*segment) for segment in segments)
    data = {}
    for weight, layout in product(weights, LAYOUTS):
        by_segment = defaultdict(list)
        id_to_segment = keys[layout]
        for seed in seeds:
            row = runs[layout, car, weight, seed]
            path = Path(row["traffic_path"])
            if sha256(path) != row["traffic_sha256"]:
                raise ValueError(f"Trace changed since simulation: {path}")
            counts, occupied, peaks = track_load(path, id_to_segment, HORIZON, PEAK_WINDOW)
            density = sum(occupied.values()) / (HORIZON * road_length)
            if (not math.isclose(max(peaks.values()), float(row["road_peak_occupancy"]),
                                 rel_tol=0, abs_tol=1e-8) or
                    not math.isclose(density, float(row["road_density_veh_per_m"]),
                                     rel_tol=0, abs_tol=1e-10)):
                raise ValueError(f"Traffic-trace aggregates disagree with simulation: {path}")
            for track, segment in id_to_segment.items():
                by_segment[segment].append((counts[track], 100 * peaks[track],
                                            100 * occupied[track] / HORIZON))
        data[weight, layout] = {
            segment: dict(zip(("entries", "peak_pct", "shift_occupancy_pct"),
                              (mean(column) for column in zip(*by_segment[segment]))))
            for segment in segments
        }
        print(f"Road traces checked: {car} cars, weight {weight:g}, {layout}, {len(seeds)} runs",
              flush=True)
    return segments, data, grid_paths


def write_roads(path, car, weights, segments, data):
    metrics = ("entries", "peak_pct", "shift_occupancy_pct")
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        columns = [f"{metric}_{kind}" for metric in metrics for kind in (*LAYOUTS, "delta")]
        writer.writerow(["cars", "weight", "x0_m", "y0_m", "x1_m", "y1_m", *columns])
        for weight, (a, b) in product(weights, segments):
            values = []
            for metric in metrics:
                orig, modified = (data[weight, layout][a, b][metric] for layout in LAYOUTS)
                values.extend((orig, modified, modified - orig))
            writer.writerow([car, weight, *a, *b, *values])


def draw_road_bars(ax, segments, values, norm, cmap, *, diff_view=False):
    segment_xy = np.array(segments)
    center = segment_xy.mean(axis=1)
    vertical = segment_xy[:, 0, 0] == segment_xy[:, 1, 0]
    dx = np.where(vertical, 0.26, 0.73)
    dy = np.where(vertical, 0.73, 0.26)
    ax.add_collection3d(Line3DCollection(
        [[(*a, 0), (*b, 0)] for a, b in segments], colors="#8d9ead", linewidths=0.7))
    visible = np.abs(values) > 1e-9
    if np.any(visible):
        ax.bar3d(
            (center[:, 0] - dx / 2)[visible], (center[:, 1] - dy / 2)[visible],
            np.minimum(values, 0)[visible], dx[visible], dy[visible], np.abs(values)[visible],
            color=cmap(norm(values[visible])), shade=True, linewidth=0.15, edgecolor="#59718444",
        )
    x_min, y_min = segment_xy.min(axis=(0, 1))
    x_max, y_max = segment_xy.max(axis=(0, 1))
    ax.set(xlim=(x_min - 0.7, x_max + 0.7), ylim=(y_min - 0.7, y_max + 0.7),
           zlim=(norm.vmin, norm.vmax), xlabel="X（米）", ylabel="Y（米）")
    ax.set_proj_type("ortho")
    ax.set_box_aspect((x_max - x_min, y_max - y_min, 52 if diff_view else 34))
    ax.view_init(elev=29, azim=-60)
    ax.tick_params(pad=0, labelsize=8.5)
    if diff_view:
        ax.set_zticks(np.linspace(norm.vmin, norm.vmax, 5))
    else:
        ax.zaxis.set_major_locator(MaxNLocator(5))
    ax.xaxis.set_major_locator(MaxNLocator(5, integer=True))
    ax.yaxis.set_major_locator(MaxNLocator(5, integer=True))
    for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
        axis.set_pane_color((0.96, 0.97, 0.98, 1))


def widest_changes(values, segments):
    def describe(index):
        a, b = segments[index]
        return f"({a[0]},{a[1]}) 至 ({b[0]},{b[1]}) {values[index]:+.2f}"

    lower = int(np.argmin(values))
    upper = int(np.argmax(values))
    return describe(lower), describe(upper)


def road_view(directory, car, weight, weights, segments, data, spec, *, absolute_only=False):
    field, title, unit, diff_unit, increment, color = spec
    orig, new = (np.array([data[weight, layout][key][field] for key in segments])
                 for layout in LAYOUTS)
    # Shared across both maps and all tested coefficients for the chosen fleet.
    cap = max(v[field] for per_segment in data.values() for v in per_segment.values())
    cap = max(increment, increment * math.ceil(cap / increment))
    if absolute_only:
        fig = plt.figure(figsize=(12.4, 7.5), facecolor="white")
        heading(fig, f"{title}三维对照",
                f"{car} 辆 AGV  ·  拥堵系数 {weight:g}  ·  四个配对班次均值  ·  {len(segments)} 条公开路段")
        for left, label, values in ((0.044, "原地图", orig), (0.515, "改造地图", new)):
            ax = fig.add_axes((left, 0.147, 0.44, 0.654), projection="3d")
            draw_road_bars(ax, segments, values, Normalize(0, cap), plt.get_cmap(color))
            fig.text(left + 0.22, 0.829, f"{label}（{unit}）", ha="center",
                     fontsize=12, weight="bold")
        fig.text(0.055, 0.068, "两图共用 Z 轴刻度、色标和视角。每根柱对应同一物理路段。",
                 fontsize=10, color=MUTED)
        save(fig, directory, f"03_{car}辆_系数{weight:g}_{title}_三维并排")
        return
    diff = new - orig
    deltas = [abs(data[w, "modified"][key][field] - data[w, "original"][key][field])
              for w, key in product(weights, segments)]
    step = 1 if field == "peak_pct" else 50
    dcap = max(step, step * math.ceil(max(deltas) / step))
    delta_colors = LinearSegmentedColormap.from_list(
        "road_changes", [(0, "#125aab"), (0.39, "#8bbbd8"), (0.5, "#eef1f3"),
                         (0.61, "#ec9d7a"), (1, "#b72825")])
    fig = plt.figure(figsize=(15.0, 7.8), facecolor="white")
    heading(fig, f"{title}的三维对照",
            f"{car} 辆 AGV  ·  拥堵系数 {weight:g}  ·  四个配对班次均值  ·  {len(segments)} 条公开路段")
    for left, label, values, norm, cmap in (
        (0.03, "原地图", orig, Normalize(0, cap), plt.get_cmap(color)),
        (0.355, "改造地图", new, Normalize(0, cap), plt.get_cmap(color)),
        (0.68, "路段差值", diff, TwoSlopeNorm(vmin=-dcap, vcenter=0, vmax=dcap),
         delta_colors),
    ):
        ax = fig.add_axes((left, 0.145, 0.30, 0.66), projection="3d")
        diff_view = label == "路段差值"
        draw_road_bars(ax, segments, values, norm, cmap, diff_view=diff_view)
        label_unit = diff_unit if diff_view else unit
        fig.text(left + 0.15, 0.82, f"{label}（{label_unit}）", ha="center", fontsize=12, weight="bold")
    low, high = widest_changes(diff, segments)
    fig.text(0.055, 0.102, f"降幅最大  {low} {diff_unit}    ·    增幅最大  {high} {diff_unit}", fontsize=10)
    definition = "每段取每班最高完整 60 秒占用，再对四班求均值。" if field == "peak_pct" else "通行量按路段累计，每次运输可能经过多条路段。"
    fig.text(0.055, 0.063, f"{definition}    左、中共用 Z 轴刻度。右图单独放大差值，红柱增加，蓝柱减少。",
             fontsize=9, color=MUTED)
    save(fig, directory, f"03_{car}辆_系数{weight:g}_{title}_三维对照")


def road_directions(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        roads = {int(row["node"]): row for row in csv.DictReader(handle)
                 if row["kind"] == "road"}
    directions = defaultdict(set)
    for row in roads.values():
        a = int(row["x"]), int(row["y"])
        for column in ("north", "east", "south", "west"):
            neighbor = roads.get(int(row[column]))
            if neighbor:
                b = int(neighbor["x"]), int(neighbor["y"])
                directions[tuple(sorted((a, b)))].add((a, b))
    return directions


def layout_schematic(directory, grid_paths):
    maps = {layout: road_directions(path) for layout, path in grid_paths.items()}
    segments = sorted(maps["original"])
    changed = {key for key in segments if maps["original"][key] != maps["modified"][key]}
    fig, axes = plt.subplots(1, 2, figsize=(11.7, 5.6), facecolor="white")
    heading(fig, "三产线公开路段的方向调整",
            "橙线标出方向有变化的路段  ·  双箭头表示双向通行")
    fig.subplots_adjust(left=0.077, right=0.97, bottom=0.15, top=0.80, wspace=0.28)
    xs, ys = np.array(segments).reshape(-1, 2).T
    for ax, layout in zip(axes, LAYOUTS):
        ax.add_collection(LineCollection(segments, colors="#a0b2c2", linewidths=1.5))
        if changed:
            ax.add_collection(LineCollection(sorted(changed), colors="#ca6b31", linewidths=2.9))
        for key, directions in maps[layout].items():
            # Keep densely adjacent arrows readable by showing one per four unit segments.
            a, b = key
            start = a[1] if a[0] == b[0] else a[0]
            if start % 4 != 1:
                continue
            first, last = next(iter(directions)) if len(directions) == 1 else key
            x, y = first
            dx, dy = last[0] - x, last[1] - y
            color = "#9d471c" if key in changed else "#4a667d"
            symbol = "-|>" if len(directions) == 1 else "<|-|>"
            ax.annotate("", (x + dx * 1.34, y + dy * 1.34), (x - dx * 0.34, y - dy * 0.34),
                        arrowprops={"arrowstyle": symbol, "color": color, "lw": 0.9})
        ax.set(aspect="equal", xlim=(min(xs) - 1.2, max(xs) + 1.2),
               ylim=(max(ys) + 1.2, min(ys) - 1.2), xlabel="X（米）", ylabel="Y（米）")
        ax.set_title(MAP_LABEL[layout], fontsize=12, pad=10)
        ax.grid(alpha=0.18)
    fig.text(0.055, 0.036, f"{len(changed)} 条公开路段改变通行方向。线段位置按两图共同几何绘制。",
             fontsize=9, color=MUTED)
    save(fig, directory, "00_改造前后路网方向")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=HERE / "results" / "runs.csv")
    parser.add_argument("--out", type=Path, default=HERE / "图表")
    parser.add_argument("--cars", type=int, default=60, help="fleet size for 3-D figures")
    parser.add_argument("--road-weight", type=float, action="append",
                        help="select one or more tested weights for road figures")
    parser.add_argument("--road-metric", choices=[spec[0] for spec in ROAD_METRICS],
                        help="select one road metric to plot")
    parser.add_argument("--roads-only", action="store_true",
                        help="skip experiment-wide figures")
    parser.add_argument("--absolute-only", action="store_true",
                        help="show original and modified values without difference panels")
    args = parser.parse_args()
    runs, cars, weights, seeds = read_runs(args.runs)
    if args.cars not in cars:
        raise ValueError("The requested plotting fleet was not simulated")
    road_weights = sorted(set(args.road_weight or weights))
    if not set(road_weights).issubset(weights):
        raise ValueError("A requested plotting weight was not simulated")
    specs = [spec for spec in ROAD_METRICS
             if args.road_metric is None or args.road_metric == spec[0]]
    args.out.mkdir(parents=True, exist_ok=True)
    style()
    segments, road_load, grid_paths = aggregate_roads(runs, args.cars, road_weights, seeds)
    if not args.roads_only:
        layout_schematic(args.out, grid_paths)
        heatmaps(args.out, runs, cars, weights, seeds)
        absolute_chart(args.out, runs, cars, weights, seeds)
    suffix = "" if road_weights == weights else "_系数" + "_".join(f"{w:g}" for w in road_weights)
    if not args.absolute_only:
        write_roads(args.out / f"{args.cars}辆_逐路段对照{suffix}.csv", args.cars, road_weights, segments, road_load)
    display_weights = sorted(road_weights, key=lambda weight: (weight != 0.75, weight))
    for weight, spec in product(display_weights, specs):
        road_view(args.out, args.cars, weight, road_weights, segments, road_load, spec,
                  absolute_only=args.absolute_only)
    print(f"Figures and road comparison: {args.out}")


if __name__ == "__main__":
    main()
