"""Shared publication style and paired readers for the formal experiment plots."""

import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.font_manager import FontProperties, fontManager
from scipy.stats import t


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
BASELINE = PROJECT.parent / "光伏AGV仿真"
FORMAL = PROJECT / "experiments" / "v3" / "formal"
ASTAR, DQN = "#326287", "#CF7135"

fonts = [Path("C:/Windows/Fonts/simhei.ttf"), Path("C:/Windows/Fonts/simsun.ttc")]
font_path = next((path for path in fonts if path.is_file()), None)
if font_path is None:
    raise RuntimeError("A Chinese font is required to render the figure labels.")
fontManager.addfont(str(font_path))
plt.rcParams.update({
    "font.family": FontProperties(fname=font_path).get_name(),
    "font.size": 10,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.unicode_minus": False,
    "axes.linewidth": 0.8,
    "xtick.major.width": 0.8,
    "ytick.major.width": 0.8,
    "pdf.fonttype": 42,
    "savefig.dpi": 300,
})


def read_case(path):
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            key = (row["mode"], int(row["cars"]), int(row["seed"]))
            if key in result or row["exit_code"] != "0":
                raise ValueError(f"Duplicate or invalid run in {path}: {key}")
            result[key] = row
    return result


def paired(study, measure=None):
    left, right = BASELINE, FORMAL / study
    config = []
    for folder in (left, right):
        config.append(json.loads((folder / f"{study}_config.json").read_text(encoding="utf-8-sig")))
    for field in ("study", "modes", "cars", "seeds", "batches", "horizon_s", "speed_m_s",
                  "layout", "chain", "battery"):
        if config[0][field] != config[1][field]:
            raise ValueError(f"Pairing configuration mismatch for {study}: {field}")
    fleets = config[0]["cars"]
    seeds = config[0]["seeds"]
    keys = {(mode, fleet, seed) for mode in config[0]["modes"] for fleet in fleets for seed in seeds}
    is_shift = config[0]["study"] == "shift"
    if measure is None:
        column = "finished" if is_shift else "makespan_s"
        divisor = config[0]["horizon_s"] / 3600 if is_shift else 3600

        def measure(row):
            return float(row[column]) / divisor

    values = []
    for folder in (left, right):
        rows = read_case(folder / f"{study}.csv")
        if rows.keys() != keys or config[0]["modes"] != ["full"] or len(seeds) != 10:
            raise ValueError(f"Unexpected case set in {folder}")
        if not is_shift and any(row["complete"] != "1" for row in rows.values()):
            raise ValueError(f"Incomplete order in {folder}")
        values.append(np.array([[measure(rows["full", fleet, seed])
                                 for seed in seeds] for fleet in fleets]))
    return np.array(fleets), *values


def series(ax, fleet, samples, color, marker, linestyle, label, interval="sd", *, capsize=2):
    error = samples.std(axis=1, ddof=1)
    if interval == "ci":
        n = samples.shape[1]
        error *= t.ppf(0.975, n - 1) / np.sqrt(n)
    return ax.errorbar(fleet, samples.mean(axis=1), yerr=error, color=color,
                       marker=marker, linestyle=linestyle, label=label, capsize=capsize,
                       markersize=4.5, linewidth=1.35, elinewidth=0.8)


def panel(ax, tag, fleet, ylabel, xlabel=True):
    ax.set_xticks(fleet)
    ax.set_ylabel(ylabel)
    if xlabel:
        ax.set_xlabel("AGV 数量（台）")
    ax.text(0.01, 1.05, tag, transform=ax.transAxes, weight="bold", va="bottom")
    ax.grid(axis="y", color="#e6e8eb", linewidth=0.55)
    ax.set_axisbelow(True)


def save(fig, name):
    for suffix in ("pdf", "png"):
        fig.savefig(HERE / f"{name}.{suffix}", bbox_inches="tight", pad_inches=0.13)
    plt.close(fig)
