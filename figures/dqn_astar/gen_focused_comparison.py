"""Plot the mean of the two main outcomes over the 36–60 AGV range."""

from plot_style import ASTAR, DQN, paired, panel, plt, save


def main():
    fig, axes = plt.subplots(1, 2, figsize=(7.5, 3.2))
    fig.subplots_adjust(top=0.77, bottom=0.15, wspace=0.36)
    for ax, tag, study, ylabel in zip(
        axes, "ab",
        ("shift_battery_600wh", "orders_battery_600wh"),
        ("班次吞吐量（批/h）", "订单完工时间（h）"),
    ):
        fleet, astar, dqn = paired(study)
        selected = (fleet >= 36) & (fleet <= 60)
        fleet, astar, dqn = fleet[selected], astar[selected], dqn[selected]
        astar_line, = ax.plot(fleet, astar.mean(axis=1), color=ASTAR, marker="o",
                              linewidth=1.35, markersize=4.5, label="改进 A*")
        dqn_line, = ax.plot(fleet, dqn.mean(axis=1), color=DQN, marker="s", linestyle="--",
                            linewidth=1.35, markersize=4.5, label="DQN V3")
        panel(ax, tag, fleet, ylabel)
        ax.set_xlim(34.8, 61.2)
        ax.margins(y=0.13)
    fig.legend(handles=[astar_line, dqn_line], loc="upper center", ncol=2, frameon=False,
               bbox_to_anchor=(0.5, 0.995))
    save(fig, "throughput_makespan_means")


if __name__ == "__main__":
    main()
