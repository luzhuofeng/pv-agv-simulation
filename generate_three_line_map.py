"""Generate the three-line test map and a labelled overview from one definition."""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch


ROOT = Path(__file__).resolve().parent
ROAD_ROWS = (4, 12, 20, 28)
CONNECTORS = (1, 17, 33)
STAGES = ("制绒", "扩散", "刻蚀", "PECVD", "丝印")
DURATIONS = (186, 312, 198, 174, 192)
COLORS = ("#8dd3c7", "#fb8072", "#80b1d3", "#bebada", "#fdb462")


def build_layout():
    lines = [
        "# Three production lines; one edge is one metre.",
        "# Outer loop is one-way. Interior horizontal rows are one-way.",
        "# Three vertical connectors use bidirectional single-capacity tracks.",
        "ROW 4 0 34 EAST", "ROW 12 0 34 EAST", "ROW 20 0 34 WEST",
        "ROW 28 0 34 WEST", "COL 34 4 28 SOUTH", "COL 0 4 28 NORTH",
    ]
    for x in CONNECTORS:
        for y in range(4, 28):
            lines.append(f"SPUR {x} {y} {y + 1}")
    for line in range(3):
        top = ROAD_ROWS[line]
        bottom = ROAD_ROWS[line + 1]
        for machine in range(15):
            x = 2 * (machine + 1)
            lines.append(f"SPUR {x} {top} {top + 1}")
            lines.append(f"SPUR {x} {bottom - 1} {bottom}")
    for x in range(1, 33):
        lines.extend((f"SPUR {x} 3 4", f"SPUR {x} 28 29"))
    lines.extend(("SPUR 33 3 4", "SPUR 33 28 29"))
    for line in range(3):
        top = ROAD_ROWS[line]
        bottom = ROAD_ROWS[line + 1]
        for stage, duration in enumerate(DURATIONS):
            for machine in range(3):
                x = 2 * (stage * 3 + machine + 1)
                capacity = 4 if stage == 0 else 1
                lines.append(f"MACHINE {stage} {x} {top + 1} {x} {bottom - 1} {duration} {capacity} {line}")
    lines.extend(("RAW 33 3", "FINISHED 33 29"))
    for x in range(1, 33):
        lines.extend((f"PARK {x} 3", f"PARK {x} 29"))
    return "\n".join(lines) + "\n"


def draw():
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(21, 16))
    for y, direction in zip(ROAD_ROWS, (1, 1, -1, -1)):
        ax.plot((0, 34), (y, y), color="#39485c", linewidth=3)
        for x in range(2, 33, 4):
            ax.annotate("", xy=(x + direction * 0.8, y), xytext=(x, y),
                        arrowprops={"arrowstyle": "->", "color": "white", "lw": 1.3})
    for x, direction in ((0, -1), (34, 1)):
        ax.plot((x, x), (4, 28), color="#39485c", linewidth=3)
        for y in (8, 16, 24):
            ax.annotate("", xy=(x, y + direction), xytext=(x, y),
                        arrowprops={"arrowstyle": "->", "color": "white", "lw": 1.3})
    for x in CONNECTORS:
        ax.plot((x, x), (4, 28), color="#3288bd", linewidth=2.1)
        for y in (8, 16, 24):
            ax.annotate("", xy=(x, y + 0.7), xytext=(x, y - 0.7),
                        arrowprops={"arrowstyle": "<->", "color": "white", "lw": 1.1})
    for line in range(3):
        top, bottom = ROAD_ROWS[line:line + 2]
        for stage, color in enumerate(COLORS):
            for machine in range(3):
                x = 2 * (stage * 3 + machine + 1)
                ax.plot((x, x), (top, top + 1), color="#777", linewidth=1)
                ax.plot((x, x), (bottom - 1, bottom), color="#777", linewidth=1)
                ax.plot((x, x), (top + 1, bottom - 1), color=color, linewidth=2, linestyle=":", alpha=0.65)
                ax.scatter([x], [top + 1], s=50, marker="v", color=color, edgecolor="black", zorder=3)
                ax.scatter([x], [bottom - 1], s=50, marker="^", color=color, edgecolor="black", zorder=3)
                ax.text(x, (top + bottom) / 2, f"{line + 1}-{stage + 1}-{machine + 1}",
                        fontsize=6.2, rotation=90, ha="center", va="center")
        ax.text(-2.2, (top + bottom) / 2, f"产线 {line + 1}", rotation=90, va="center", fontsize=12)
    for x in range(1, 33):
        ax.plot((x, x), (3, 4), color="#aaa", linewidth=0.7)
        ax.plot((x, x), (28, 29), color="#aaa", linewidth=0.7)
    ax.scatter(list(range(1, 33)) * 2, [3] * 32 + [29] * 32,
               marker="s", s=25, color="#b9b9b9", edgecolor="#555", zorder=3)
    ax.plot((33, 33), (3, 4), color="#777")
    ax.plot((33, 33), (28, 29), color="#777")
    ax.scatter([33, 33], [3, 29], marker="D", s=90, c=["#33a02c", "#e31a1c"], zorder=4)
    ax.text(33.3, 2.8, "原料仓", fontsize=10)
    ax.text(33.3, 29.2, "成品仓", fontsize=10)
    legend = [Patch(facecolor=COLORS[i], label=f"{STAGES[i]} {DURATIONS[i]}秒") for i in range(5)]
    legend += [Line2D([0], [0], color="#39485c", lw=3, label="单向通道"),
               Line2D([0], [0], color="#3288bd", lw=3, label="双向单车宽通道"),
               Line2D([0], [0], marker="v", color="w", markerfacecolor="#999", markeredgecolor="black", label="投料口"),
               Line2D([0], [0], marker="^", color="w", markerfacecolor="#999", markeredgecolor="black", label="取料口"),
               Line2D([0], [0], marker="s", color="w", markerfacecolor="#aaa", label="停车位")]
    ax.legend(handles=legend, loc="upper center", bbox_to_anchor=(0.5, -0.08), ncol=5, fontsize=10)
    ax.set_title("三产线光伏车间 AGV 仿真地图", fontsize=18)
    ax.set_xlabel("x（米）")
    ax.set_ylabel("y（米）")
    ax.set_xlim(-3, 37)
    ax.set_ylim(30, 2)
    ax.set_aspect("equal")
    ax.set_xticks(range(0, 35, 2))
    ax.set_yticks(range(4, 29, 4))
    ax.grid(alpha=0.15)
    fig.text(0.5, 0.03, "编号为 产线-工序-机台。虚线表示同一机台的逻辑对应关系。", ha="center", fontsize=10)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(ROOT / "三产线地图.png", dpi=180, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    (ROOT / "layout_three_lines.txt").write_text(build_layout(), encoding="utf-8")
    draw()
