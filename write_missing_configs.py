"""Write the missing per-variant config JSONs (one-shot repair after a runner
naming collision); parameters mirror the completed runs."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEEDS = [17, 42, 83, 127, 251, 307, 419, 521, 631, 743]


def write(name, study, cars, modes, batches, horizon, chain):
    config = {
        "study": study,
        "label": {"shift": "8小时班次产能", "orders": "360批订单完工"}[study],
        "modes": modes,
        "cars": cars,
        "seeds": SEEDS,
        "batches": batches,
        "horizon_s": horizon,
        "speed_m_s": 0.8,
        "layout": "layout_three_lines.txt",
        "service_time_s": 10.0,
        "dispatch_period_s": 2.0,
        "stall_threshold_s": 1500.0,
        "quiet_threshold_s": 3600.0,
        "energy_limit_s": None,
        "chain": chain,
        "command_template": "pv_agv layout_three_lines.txt {mode} {cars} {batches} 0.8 {seed}"
        " --horizon={horizon}" + (" --chain" if chain else ""),
        "cases_planned": len(modes) * len(cars) * len(SEEDS),
        "cases_already_done": len(modes) * len(cars) * len(SEEDS),
    }
    (ROOT / name).write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8")
    print("written", name)


if __name__ == "__main__":
    write("shift_chain_results_config.json", "shift", list(range(6, 61, 6)), ["full"],
          1200, 28800.0, True)
    write("orders_chain_results_config.json", "orders", list(range(6, 61, 6)), ["full"],
          360, 172800.0, True)
    write("shift_refine_results_config.json", "shift", [36, 38, 40, 42, 44, 46, 48],
          ["a", "assign", "full"], 1200, 28800.0, False)
    write("orders_refine_results_config.json", "orders", [30, 32, 34, 36, 38, 40, 42],
          ["a", "assign", "full"], 360, 172800.0, False)
