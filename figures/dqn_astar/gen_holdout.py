"""Plot absolute and seed-paired throughput for the independent holdout runs."""

import csv
import json
from math import ceil, floor
from pathlib import Path
from statistics import mean

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import MultipleLocator


OUTPUT = Path(__file__).resolve().parent
SOURCE = OUTPUT.parents[1] / "experiments" / "weight_48cars" / "holdout"
STYLES = {
    "astar": ("改进 A*", "#326287", "o", "-"),
    "control": ("DQN V3 原权重", "#CF7135", "s", "--"),
    "candidate": ("DQN 新权重", "#008573", "D", "-."),
}
CONDITIONS = ("study", "modes", "cars", "seeds", "batches", "horizon_s",
              "speed_m_s", "layout", "layout_bytes", "chain", "battery")


def load_study(name):
    config = json.loads((SOURCE / f"{name}_config.json").read_text(encoding="utf-8-sig"))
    if config["study"] != "shift" or config["horizon_s"] != 28800:
        raise ValueError(f"{name}: expected an eight-hour shift")
    if config["battery"]["capacity_wh"] != 600:
        raise ValueError(f"{name}: expected a 600 Wh battery")
    expected = {(int(cars), int(seed)) for cars in config["cars"] for seed in config["seeds"]}
    rows = {}
    with (SOURCE / f"{name}.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            key = int(row["cars"]), int(row["seed"])
            if key in rows or key not in expected:
                raise ValueError(f"{name}: duplicate or unexpected case {key}")
            if (row["exit_code"] != "0" or float(row["makespan_s"]) != config["horizon_s"]
                    or row["mode"] not in config["modes"] or int(row["batches"]) != config["batches"]
                    or float(row["speed"]) != config["speed_m_s"]
                    or any(int(row[col]) for col in ("stalls", "reservation_conflicts", "deadlock_events"))):
                raise ValueError(f"{name}: incompatible or invalid run {key}")
            rows[key] = int(row["finished"]) * 3600 / config["horizon_s"]
    if set(rows) != expected:
        raise ValueError(f"{name}: incomplete grid of holdout runs")
    return config, rows


def plot_series(ax, cars, seeds, rows, methods):
    offsets = (-0.23, 0, 0.23) if len(methods) == 3 else (-0.15, 0.15)
    for offset, name in zip(offsets, methods):
        label, color, marker, line = STYLES[name]
        xpos = [index + offset for index, _ in enumerate(cars)]
        values = [[rows[name][fleet, seed] for seed in seeds] for fleet in cars]
        ax.plot([], [], color=color, linestyle=line, linewidth=1.4, marker=marker,
                markersize=5.0, label=label)
        for x, group in zip(xpos, values):
            ax.hlines(mean(group), x - 0.078, x + 0.075, colors=color,
                      linestyles=line, linewidth=1.5, zorder=2)
            ax.scatter([x + 0.044 * (index - (len(seeds) - 1) / 2) for index in range(len(seeds))],
                       group, marker=marker, s=17,
                       facecolors="white", edgecolors=color, linewidths=0.85, zorder=3)
    ax.set_xticks(range(len(cars)), labels=[str(value) for value in cars])
    ax.set_xlim(-0.42, len(cars) - 0.58)
    ax.set_xlabel("AGV 数量（台）")
    ax.grid(axis="y", linewidth=0.55, color="#dedfe2")
    ax.set_axisbelow(True)


def main():
    config, baseline = load_study("astar")
    values = {"astar": baseline}
    for name in ("control", "candidate"):
        other, rows = load_study(name)
        if any(other[key] != config[key] for key in CONDITIONS):
            raise ValueError(f"{name}: unmatched conditions")
        values[name] = rows
    cars, seeds = config["cars"], config["seeds"]
    deltas = {name: {key: result - baseline[key] for key, result in values[name].items()}
              for name in ("control", "candidate")}
    windows_font = Path("C:/Windows/Fonts/simhei.ttf")
    if windows_font.is_file():
        font_manager.fontManager.addfont(str(windows_font))
    mpl.rcParams.update({
        "font.family": ["SimHei", "Noto Sans CJK SC", "DejaVu Sans"],
        "font.size": 10,
        "pdf.fonttype": 42,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.linewidth": 0.65,
        "axes.unicode_minus": False,
        "savefig.dpi": 300,
    })
    fig, axes = plt.subplots(1, 2, figsize=(7.1, 3.0), gridspec_kw={"wspace": 0.37})
    plot_series(axes[0], cars, seeds, values, tuple(STYLES))
    plot_series(axes[1], cars, seeds, deltas, ("control", "candidate"))
    axes[0].set_ylabel("班次吞吐量（批/小时）")
    axes[0].yaxis.set_major_locator(MultipleLocator(5))
    raw_rates = [rate for rows in values.values() for rate in rows.values()]
    axes[0].set_ylim(floor((min(raw_rates) - 1) / 2.5) * 2.5, ceil((max(raw_rates) + 1) / 2.5) * 2.5)
    axes[1].set_ylabel("相对 A* 的配对差值（批/小时）")
    axes[1].axhline(0, color="#72767d", linewidth=0.9, zorder=2)
    axes[1].yaxis.set_major_locator(MultipleLocator(1))
    paired_rates = [0.0, *(rate for rows in deltas.values() for rate in rows.values())]
    axes[1].set_ylim(min(paired_rates) - 0.65, max(paired_rates) + 0.65)
    for ax, panel in zip(axes, ("a", "b")):
        ax.text(0, 1.05, panel, transform=ax.transAxes, fontsize=12, fontweight="bold")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper center", bbox_to_anchor=(0.52, 0.995),
               ncol=3, frameon=False, handlelength=2.6, columnspacing=1.75)
    fig.subplots_adjust(left=0.095, right=0.975, top=0.80, bottom=0.19)
    for extension in ("pdf", "png"):
        fig.savefig(OUTPUT / f"holdout_comparison.{extension}", facecolor="white")
    plt.close(fig)
    for fleet in cars:
        for name, rows in values.items():
            cases = [rows[fleet, seed] for seed in seeds]
            print(f"{fleet} {name} n={len(cases)} raw={cases} mean={mean(cases):.4f}")


if __name__ == "__main__":
    main()
