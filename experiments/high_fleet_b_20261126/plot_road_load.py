"""Plot executed road load for the paired 60-vehicle holdout runs."""

import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import Normalize
from matplotlib.ticker import MaxNLocator, PercentFormatter
import numpy as np


HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "congestion_abc_20261126"
sys.path.insert(0, str(PRIOR))
from run_matrix import ROOT, eligible_tracks, sha256

FLEET = 60
WEIGHTS = (0, 1.5)
OUT = HERE / "路网负载三维图"


def track_load(path, tracks, horizon, window):
    counts = dict.fromkeys(tracks, 0)
    occupied = dict.fromkeys(tracks, 0.0)
    bins = defaultdict(float)
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.reader(file)
        if next(reader) != ["track", "begin_s", "end_s", "wait_s"]:
            raise ValueError(f"Unexpected trace columns: {path}")
        for track, begin, end, _ in reader:
            track = int(track)
            if track not in tracks:
                continue
            begin, end = float(begin), min(float(end), horizon)
            if end <= begin:
                continue
            counts[track] += 1
            occupied[track] += end - begin
            for bucket in range(int(begin // window), int(end // window) + 1):
                if (bucket + 1) * window <= horizon:
                    overlap = min(end, (bucket + 1) * window) - max(begin, bucket * window)
                    bins[track, bucket] += max(0.0, overlap)
    peaks = dict.fromkeys(tracks, 0.0)
    for (track, _), seconds in bins.items():
        if seconds > window + 0.001:
            raise ValueError(f"Capacity exceeded on track {track}: {path}")
        peaks[track] = max(peaks[track], seconds / window)
    return counts, occupied, peaks


def extract():
    stage = HERE / "results" / "holdout"
    config = json.loads((stage / "config.json").read_text(encoding="utf-8"))
    horizon, window = config["horizon_s"], config["occupancy_bin_s"]
    grid = ROOT / "layout_three_lines_grid.csv"
    if sha256(grid) != config["grid_sha256"]:
        raise ValueError("Grid differs from the one used in the holdout")
    tracks = eligible_tracks(grid)
    road_length = sum(math.dist(*record["endpoints"]) for record in tracks.values())
    with (stage / "runs.csv").open(encoding="utf-8", newline="") as file:
        rows = {(float(r["weight"]), int(r["seed"])): r for r in csv.DictReader(file)
                if int(r["cars"]) == FLEET and float(r["weight"]) in WEIGHTS}
    expected = {(weight, seed) for weight in WEIGHTS for seed in config["seeds"]}
    if rows.keys() != expected:
        raise ValueError("A paired holdout run is missing")

    data = []
    for weight in WEIGHTS:
        runs = []
        for seed in config["seeds"]:
            row = rows[weight, seed]
            if (abs(float(row["makespan_s"]) - horizon) > 0.001 or
                any(int(row[key]) for key in ("exit_code", "stalls", "reservation_conflicts",
                                               "deadlock_events"))):
                raise ValueError(f"Invalid run: {weight}, {seed}")
            path = stage / f"weight_{weight:g}" / f"B_{FLEET}_{seed}" / "traffic.csv"
            if sha256(path) != row["traffic_sha256"]:
                raise ValueError(f"Trace hash mismatch: {path}")
            counts, occupied, peaks = track_load(path, tracks, horizon, window)
            if not math.isclose(max(peaks.values()), float(row["road_peak_occupancy"]),
                                abs_tol=1e-8):
                raise ValueError(f"Peak occupancy mismatch: {path}")
            density = sum(occupied.values()) / (horizon * road_length)
            if not math.isclose(density, float(row["road_density_veh_per_m"]), abs_tol=1e-10):
                raise ValueError(f"Road density mismatch: {path}")
            runs.append((counts, occupied, peaks))
        for track, info in sorted(tracks.items()):
            (x0, y0), (x1, y1) = info["endpoints"]
            data.append({
                "weight": weight, "track": track, "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                "mean_traversals_per_shift": mean(count[track] for count, _, _ in runs),
                "mean_shift_occupancy": mean(occupied[track] / horizon for _, occupied, _ in runs),
                "mean_peak_60s_occupancy": mean(peak[track] for _, _, peak in runs),
            })
    return data


def draw(ax, rows, metric, top, cmap, is_percentage):
    x0, x1, y0, y1, value = (
        np.array([row[key] for row in rows]) for key in ("x0", "x1", "y0", "y1", metric)
    )
    for a, b, c, d in zip(x0, x1, y0, y1):
        ax.plot((a, b), (c, d), (0, 0), color="#a1afbb", linewidth=0.65)
    width = np.where(x0 == x1, 0.22, 0.76)
    depth = np.where(y0 == y1, 0.22, 0.76)
    visible = value > 0
    ax.bar3d(((x0 + x1 - width) / 2)[visible], ((y0 + y1 - depth) / 2)[visible],
             np.zeros(visible.sum()), width[visible], depth[visible], value[visible],
             color=cmap(Normalize(0, top)(value[visible])), shade=True,
             edgecolor=(0.17, 0.25, 0.32, 0.18), linewidth=0.16, zsort="average")
    ax.set(xlim=(-1, 35), ylim=(3, 29), zlim=(0, top),
           xticks=(0, 8, 16, 24, 32), yticks=(4, 12, 20, 28))
    ax.set_xlabel("X（米）", labelpad=4)
    ax.set_ylabel("Y（米）", labelpad=4)
    ax.set_box_aspect((36, 26, 16))
    ax.set_proj_type("ortho")
    ax.view_init(elev=29, azim=-59)
    ax.tick_params(pad=1, labelsize=9)
    ax.zaxis.set_major_locator(MaxNLocator(5, integer=not is_percentage))
    if is_percentage:
        ax.zaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
        axis.set_pane_color((0.96, 0.97, 0.98, 1))
        axis._axinfo["grid"].update({"color": (0.74, 0.79, 0.82, 0.56), "linewidth": 0.6})


def plot(data):
    font = Path("C:/Windows/Fonts/msyh.ttc")
    if font.exists():
        font_manager.fontManager.addfont(str(font))
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=str(font)).get_name()
    plt.rcParams.update({"font.size": 11, "text.color": "#162736", "pdf.fonttype": 42})
    fig = plt.figure(figsize=(12.0, 9.3), facecolor="white")
    fig.text(0.075, 0.95, "三产线 AGV 路网负载", fontsize=23, weight="bold")
    fig.text(0.075, 0.914, "60 辆车 · 8 小时班次 · 四个独立复测种子的均值",
             fontsize=11, color="#425a6c")
    rowspecs = [
        ("mean_traversals_per_shift", "路段通行次数（次／班）", "YlGnBu", 200, False),
        ("mean_peak_60s_occupancy", "路段峰值占用率（60 秒）", "YlOrRd", 0.1, True),
    ]
    for index, (metric, label, cmap_name, step, percent) in enumerate(rowspecs):
        top = step * math.ceil(max(row[metric] for row in data) / step)
        cmap = plt.get_cmap(cmap_name)
        bottom = (0.50, 0.087)[index]
        fig.text(0.075, bottom + 0.365, label, fontsize=13, weight="bold")
        for column, weight in enumerate(WEIGHTS):
            left = (0.064, 0.502)[column]
            rect = (left, bottom, 0.422, 0.325)
            ax = fig.add_axes(rect, projection="3d")
            ax.set_title(f"拥堵系数 {weight:g}", fontsize=11, y=0.96)
            draw(ax, [row for row in data if row["weight"] == weight], metric, top, cmap, percent)
        cax = fig.add_axes((0.929, bottom + 0.059, 0.013, 0.21))
        cb = fig.colorbar(plt.cm.ScalarMappable(norm=Normalize(0, top), cmap=cmap), cax=cax)
        cb.ax.tick_params(labelsize=9)
        if percent:
            cb.ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        else:
            cb.locator = MaxNLocator(5, integer=True)
            cb.update_ticks()
    fig.text(0.075, 0.043, "柱体位于公开路段中点。每一排使用同一纵轴量程、色标和视角。",
             fontsize=9, color="#425a6c")
    for suffix in ("png", "pdf"):
        fig.savefig(OUT / f"60辆B组路网负载三维图.{suffix}", dpi=220, facecolor="white")
    plt.close(fig)


def main():
    data = extract()
    OUT.mkdir(exist_ok=True)
    with (OUT / "60辆逐路段负载.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)
    plot(data)
    for weight in WEIGHTS:
        group = [row for row in data if row["weight"] == weight]
        top = max(group, key=lambda row: row["mean_peak_60s_occupancy"])
        print(f"{weight:g}: {len(group)} tracks, {sum(r['mean_traversals_per_shift'] for r in group):.2f}"
              f" public traversals/shift; top peak track {top['track']} {top['mean_peak_60s_occupancy']:.2%}")


if __name__ == "__main__":
    main()
