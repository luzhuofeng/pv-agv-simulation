"""Replay the A* study configurations using one frozen DQN checkpoint."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from compare_routing import read_cases, recorded
from verify_battery_traces import check as check_trace


STUDIES = (
    "shift_battery_600wh", "orders_battery_600wh",
    "shift_battery_600wh_refine", "orders_battery_600wh_refine",
    "shift_battery_300wh", "shift_battery_1200wh",
)
BATTERY = {
    "capacity_wh": "--battery-wh", "empty_w": "--empty-w", "loaded_w": "--loaded-w",
    "service_w": "--service-w", "wait_w": "--wait-w", "charge_w": "--charge-w",
    "reserve_fraction": "--battery-reserve", "charge_at_fraction": "--battery-charge-at",
}


def command(script, *args):
    subprocess.run([sys.executable, script, *map(str, args)], check=True)


def audit(baseline, candidate, capacity, output):
    original = read_cases(baseline)
    results = read_cases(candidate)
    issues = [f"missing case {key}" for key in sorted(original.keys() - results.keys())]
    checked = 0
    for key, row in results.items():
        if not recorded(row):
            issues.append(f"no simulator metrics for {key} (exit {row['exit_code']})")
            continue
        trace = Path(row["trace_file"])
        if not trace.is_file():
            issues.append(f"missing trace for {key}: {trace}")
            continue
        checked += 1
        issues.extend(f"{key}: {problem}" for problem in check_trace(trace, capacity))
    message = f"Baseline {len(original)} cases, DQN {len(results)} cases, {checked} traces checked."
    output.write_text("\n".join([message, *issues]) + "\n", encoding="utf-8")
    print(f"{message} {len(issues)} issues.", flush=True)
    return not issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--dqn", type=Path, required=True)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--groups", nargs="+", choices=STUDIES, default=STUDIES)
    args = parser.parse_args()
    if args.out.resolve() == args.baseline.resolve() or args.out.resolve().is_relative_to(args.baseline.resolve()):
        parser.error("choose an output directory outside the A* baseline")

    all_audited = True
    for name in args.groups:
        config = json.loads((args.baseline / f"{name}_config.json").read_text(encoding="utf-8-sig"))
        layout = Path(config["layout"])
        if layout.read_bytes() != (args.baseline / layout).read_bytes():
            raise ValueError(f"DQN layout differs from A* layout: {layout}")
        if config["chain"] or config["energy_limit_s"] is not None:
            raise ValueError(f"unsupported A* configuration: {name}")
        options = [
            "--study", config["study"], "--modes", *config["modes"],
            "--cars", *config["cars"], "--seeds", *config["seeds"],
            "--batches", config["batches"], "--horizon", config["horizon_s"],
            "--speed", config["speed_m_s"], "--layout", layout,
        ]
        for key, flag in BATTERY.items():
            options.extend((flag, config["battery"][key]))
        output = args.out / name
        csv_file = output / f"{name}.csv"
        traces = output / "traces"
        command("run_study.py", *options, "--dqn", args.dqn, "--binary", args.binary,
                "--output", csv_file, "--trace-dir", traces, "--dump-dir", output / "dumps",
                "--jobs", args.jobs)
        command("compare_routing.py", "--baseline", args.baseline / f"{name}.csv",
                "--candidate", csv_file, "--study", config["study"],
                "--shift-hours", config["horizon_s"] / 3600,
                "--output", output / "对照.md")
        audited = audit(args.baseline / f"{name}.csv", csv_file,
                        config["battery"]["capacity_wh"], output / "trace_audit.txt")
        all_audited = all_audited and audited
    if not all_audited:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
