"""Fleet-size refinements and the three paired battery-capacity conditions."""

from plot_style import ASTAR, DQN, np, paired, panel, plt, save, series


def main():
    fig, axes = plt.subplots(1, 3, figsize=(10.3, 3.0))
    fig.subplots_adjust(top=0.85, wspace=0.43)
    for i, (study, label) in enumerate((
        ("shift_battery_600wh_refine", "班次吞吐量（批/h）"),
        ("orders_battery_600wh_refine", "订单完工时间（h）"),
    )):
        fleet, astar, dqn = paired(study)
        ax = axes[i]
        handles = [
            series(ax, fleet, astar, ASTAR, "o", "-", "改进 A*"),
            series(ax, fleet, dqn, DQN, "s", "--", "DQN V3"),
        ]
        panel(ax, "ab"[i], fleet, label)
    fig.legend(handles=handles, loc="upper center", ncol=2, frameon=False,
               bbox_to_anchor=(0.35, 1.02))

    ax = axes[2]
    common = np.array([6, 12, 30, 42, 60])
    ax.axhline(0, color="#60656e", linestyle=":", linewidth=1)
    for capacity, color, marker, linestyle in (
        (300, "#566881", "o", "-"),
        (600, "#A66333", "s", "--"),
        (1200, "#008573", "^", "-."),
    ):
        fleet, astar, dqn = paired(f"shift_battery_{capacity}wh")
        indices = [list(fleet).index(count) for count in common]
        series(ax, common, 100 * (dqn[indices] / astar[indices] - 1),
               color, marker, linestyle, f"{capacity} Wh", "ci")
    panel(ax, "c", common, "DQN 相对 A* 的吞吐变化（%）")
    ax.legend(loc="upper center", ncol=3, frameon=False, fontsize=8.5,
              bbox_to_anchor=(0.49, 1.27), handlelength=1.5, columnspacing=0.8)
    save(fig, "fleet_and_battery")


if __name__ == "__main__":
    main()
