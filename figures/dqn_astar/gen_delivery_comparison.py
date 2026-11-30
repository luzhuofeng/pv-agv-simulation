"""Compare waiting per delivery and delivery counts in the 600 Wh shift study."""

from plot_style import ASTAR, DQN, paired, panel, plt, save, series


def waiting_per_delivery(row):
    return float(row["waiting_s"]) / int(row["deliveries"])


def deliveries(row):
    return int(row["deliveries"])


def main():
    fig, axes = plt.subplots(1, 2, figsize=(7.5, 3.2))
    fig.subplots_adjust(top=0.77, bottom=0.15, wspace=0.38)
    for ax, tag, measure, ylabel in zip(
        axes, "ab", (waiting_per_delivery, deliveries),
        ("每次交付对应的平均等待（秒）", "物流交付次数（次/班）"),
    ):
        fleet, astar, dqn = paired("shift_battery_600wh", measure)
        selected = (fleet >= 36) & (fleet <= 60)
        fleet = fleet[selected]
        handles = [
            series(ax, fleet, astar[selected], ASTAR, "o", "-", "改进 A*", capsize=0),
            series(ax, fleet, dqn[selected], DQN, "s", "--", "DQN V3", capsize=0),
        ]
        panel(ax, tag, fleet, ylabel)
        ax.set_xlim(34.8, 61.2)
        ax.margins(y=0.13)
    fig.legend(handles=handles, loc="upper center", ncol=2, frameon=False,
               bbox_to_anchor=(0.5, 0.995))
    save(fig, "delivery_comparison")


if __name__ == "__main__":
    main()
