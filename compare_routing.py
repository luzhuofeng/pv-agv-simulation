"""Pair DQN and A* experiment rows by dispatch mode, fleet size, and seed."""

import argparse
import csv
from pathlib import Path
from statistics import mean


def read_cases(path):
    cases = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            key = row["mode"], int(row["cars"]), int(row["seed"])
            if key in cases:
                raise ValueError(f"duplicate case in {path}: {key}")
            cases[key] = row
    return cases


def recorded(row):
    return row["exit_code"] in {"0", "1"} and row.get("finished", "") != ""


def average(rows, column):
    return mean(float(row[column]) for row in rows) if rows else None


def total(rows, column):
    return sum(int(row[column]) for row in rows)


def display(value):
    return f"{value:.2f}" if value is not None else "—"


def summarize(baseline, candidate, study, shift_hours):
    missing = sorted(baseline.keys() - candidate.keys())
    extra = sorted(candidate.keys() - baseline.keys())
    if extra:
        raise ValueError(f"DQN rows have no matching A* case: {extra}")
    lines = [
        f"A* {len(baseline)} 行，DQN {len(candidate)} 行，缺少 DQN 结果 {len(missing)} 行。",
        "",
    ]
    if study == "shift":
        metric = "finished"
        title = "班次批/h"
    else:
        metric = "makespan_s"
        title = "完工小时"
    headers = ["车数", "计划对数", "有效对数", "A*完工", "DQN完工",
               f"A*{title}", f"DQN{title}", "DQN−A*", "DQN停摆",
               "DQN等待成环", "DQN预约冲突", "DQN路线拒绝"]
    lines += ["| " + " | ".join(headers) + " |",
              "| " + " | ".join("---" for _ in headers) + " |"]
    resource_headers = ["车数", "配对数", "扩散缺料 (机时)", "扩散阻塞 (机时)",
                        "空驶 (车时)", "等待 (车时)", "充电 (车时)", "充电启动次数",
                        "电量初筛拒绝", "电量复核拒绝"]
    resource_rows = []
    resources = [("diffusion_starved_s", 3600), ("diffusion_blocked_s", 3600),
                 ("empty_moving_s", 3600), ("waiting_s", 3600), ("charging_time_s", 3600),
                 ("charge_starts", 1), ("battery_prescreen_refusals", 1), ("battery_plan_refusals", 1)]
    for cars in sorted({key[1] for key in baseline}):
        keys = [key for key in baseline if key[1] == cars]
        comparable = []
        for key in keys:
            if key not in candidate:
                continue
            old, new = baseline[key], candidate[key]
            if (int(old["batches"]) != int(new["batches"]) or
                    float(old["speed"]) != float(new["speed"])):
                raise ValueError(f"unmatched case parameters: {key}")
            if recorded(old) and recorded(new):
                comparable.append((old, new))
        left = [old for old, _ in comparable]
        right = [new for _, new in comparable]
        used = comparable if study == "shift" else [
            (old, new) for old, new in comparable
            if old["complete"] == new["complete"] == "1"
        ]
        divisor = shift_hours if study == "shift" else 3600
        old_avg = average([old for old, _ in used], metric)
        new_avg = average([new for _, new in used], metric)
        values = [
            cars, len(keys), len(comparable), total(left, "complete"), total(right, "complete"),
            display(old_avg / divisor if old_avg is not None else None),
            display(new_avg / divisor if new_avg is not None else None),
            display((new_avg - old_avg) / divisor if used else None),
            total(right, "stalls"), total(right, "deadlock_events"),
            total(right, "reservation_conflicts"), total(right, "route_refusals"),
        ]
        lines.append("| " + " | ".join(map(str, values)) + " |")
        resource_values = [str(cars), str(len(comparable))]
        for column, scale in resources:
            if comparable:
                resource_values.append(f"{average(left, column) / scale:.2f} → "
                                       f"{average(right, column) / scale:.2f}")
            else:
                resource_values.append("—")
        resource_rows.append("| " + " | ".join(resource_values) + " |")
    if study == "orders":
        lines += ["", "完工时间仅使用两种算法均完工的配对种子。完工数包含所有有记录的配对。"]
    else:
        lines += ["", "班次批/h 按计划班次时长折算，提前停摆的运行也纳入配对。"]
    lines += ["", "过程指标为每次运行的配对均值，箭头方向为 A* → DQN。", "",
              "| " + " | ".join(resource_headers) + " |",
              "| " + " | ".join("---" for _ in resource_headers) + " |", *resource_rows]
    failed = [key for key, row in candidate.items() if not recorded(row)]
    if failed:
        lines += ["", f"无可比较记录的 DQN 场景 {len(failed)} 个（超时或进程错误）。",
                  "", *[f"- {key}: exit={candidate[key]['exit_code']}" for key in failed]]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--study", required=True, choices=("shift", "orders"))
    parser.add_argument("--shift-hours", type=float, default=8)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not args.shift_hours > 0:
        parser.error("--shift-hours must be positive")
    args.output.write_text(summarize(read_cases(args.baseline), read_cases(args.candidate),
                                     args.study, args.shift_hours), encoding="utf-8")


if __name__ == "__main__":
    main()
