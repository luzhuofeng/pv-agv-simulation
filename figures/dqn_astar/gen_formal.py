"""600 Wh main sweep, shown as absolute metrics and paired differences."""

from plot_style import ASTAR, DQN, paired, panel, plt, save, series


def main():
    fig, axes = plt.subplots(2, 2, figsize=(8.4, 5.4))
    fig.subplots_adjust(top=0.88, hspace=0.45, wspace=0.33)
    for i, (study, label) in enumerate((
        ("shift_battery_600wh", "班次吞吐量（批/h）"),
        ("orders_battery_600wh", "订单完工时间（h）"),
    )):
        fleet, astar, dqn = paired(study)
        ax = axes[0, i]
        handles = [
            series(ax, fleet, astar, ASTAR, "o", "-", "改进 A*"),
            series(ax, fleet, dqn, DQN, "s", "--", "DQN V3"),
        ]
        panel(ax, "ab"[i], fleet, label, xlabel=False)
        diff = axes[1, i]
        diff.axhline(0, color="#60656e", linestyle=":", linewidth=1)
        series(diff, fleet, 100 * (dqn / astar - 1), "#5B4D83", "D", "-", None, "ci")
        change_label = ("相对 A* 的吞吐量变化（%）", "相对 A* 的完工时间变化（%）")[i]
        panel(diff, "cd"[i], fleet, change_label)
    fig.legend(handles=handles, loc="upper center", ncol=2, frameon=False,
               bbox_to_anchor=(0.5, 0.998))
    save(fig, "formal_comparison")


if __name__ == "__main__":
    main()
