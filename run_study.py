"""Run the three-line experiments for both studies defined in SCHEDULE.

Study "shift": one 8-hour production day (28 800 s). The order book is larger than
any fleet can finish, so the measured quantity is capacity inside the shift.
Study "orders": a fixed order book of 360 batches that has to be completed; the
window is long enough for the smallest fleet, so makespan is meaningful.

Every combination is repeated over the same ten random seeds. Runs are resumable:
rows already present in the output CSV (with exit_code 0 or 1) are skipped.
"""

import argparse
import csv
import hashlib
import json
import math
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import product
from pathlib import Path

from run_experiments import HEADER

ROOT = Path(__file__).resolve().parent
FIELDS = HEADER + ["exit_code", "error", "wall_s", "trace_file"]
SEEDS = (17, 42, 83, 127, 251, 307, 419, 521, 631, 743)
SCHEDULE = {
    "shift": {"batches": 1200, "horizon": 28800.0, "label": "8小时班次产能"},
    "orders": {"batches": 360, "horizon": 172800.0, "label": "360批订单完工"},
}
BATTERY_DEFAULTS = {
    "empty_w": 250.0,
    "loaded_w": 350.0,
    "service_w": 120.0,
    "wait_w": 60.0,
    "charge_w": 500.0,
    "reserve": 0.15,
    "charge_at": 0.30,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", choices=tuple(SCHEDULE), required=True)
    parser.add_argument("--cars", type=int, nargs="+", default=list(range(6, 61, 6)))
    parser.add_argument("--modes", nargs="+", choices=("b", "a", "assign", "full"),
                        default=("a", "assign", "full"))
    parser.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    parser.add_argument("--batches", type=int)
    parser.add_argument("--horizon", type=float)
    parser.add_argument("--speed", type=float, default=0.8)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--layout", type=Path, default=ROOT / "layout_three_lines.txt")
    parser.add_argument("--binary", type=Path,
                        default=ROOT / "build" / ("pv_agv.exe" if os.name == "nt" else "pv_agv"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--chain", action="store_true",
                        help="enable return-trip dispatch (--chain flag)")
    parser.add_argument("--battery-wh", type=float, default=0.0,
                        help="battery capacity in Wh; 0 disables the battery model")
    parser.add_argument("--empty-w", type=float, default=BATTERY_DEFAULTS["empty_w"])
    parser.add_argument("--loaded-w", type=float, default=BATTERY_DEFAULTS["loaded_w"])
    parser.add_argument("--service-w", type=float, default=BATTERY_DEFAULTS["service_w"])
    parser.add_argument("--wait-w", type=float, default=BATTERY_DEFAULTS["wait_w"])
    parser.add_argument("--charge-w", type=float, default=BATTERY_DEFAULTS["charge_w"])
    parser.add_argument("--battery-reserve", type=float, default=BATTERY_DEFAULTS["reserve"])
    parser.add_argument("--battery-charge-at", type=float, default=BATTERY_DEFAULTS["charge_at"])
    parser.add_argument("--trace-dir", type=Path,
                        help="write one per-run --trace CSV into this directory")
    parser.add_argument("--dqn", type=Path, help="evaluate a frozen DQN checkpoint")
    parser.add_argument("--dqn-traffic-weight", type=float, default=0.0)
    parser.add_argument("--dump-dir", type=Path, help="write one diagnostic dump per run")
    args = parser.parse_args()

    study = SCHEDULE[args.study]
    batches = args.batches or study["batches"]
    horizon = args.horizon or study["horizon"]
    if args.battery_wh < 0:
        parser.error("--battery-wh must be non-negative")
    if args.dqn and (not args.output or args.battery_wh <= 0 or not args.dqn.is_file()):
        parser.error("--dqn requires an existing checkpoint, --output, and a positive --battery-wh")
    if (not math.isfinite(args.dqn_traffic_weight) or args.dqn_traffic_weight < 0 or
            (args.dqn_traffic_weight > 0 and not args.dqn)):
        parser.error("a positive --dqn-traffic-weight requires --dqn")
    output = args.output or ROOT / (f"{args.study}_"
                                    f"{'chain_' if args.chain else ''}"
                                    f"{'battery_' + str(args.battery_wh).replace('.', 'p') + 'wh' if args.battery_wh else ''}"
                                    f"results.csv")
    binary = args.binary.resolve()
    for directory in (output.parent, args.trace_dir, args.dump_dir):
        if directory:
            directory.mkdir(parents=True, exist_ok=True)

    existing = []
    if output.exists():
        with output.open(newline="", encoding="utf-8") as file:
            existing = list(csv.DictReader(file))
    done = {(r["mode"], int(r["cars"]), int(r["seed"]))
            for r in existing if r.get("exit_code") in ("0", "1") and r.get("finished")}
    cases = [(m, c, s) for m, c, s in product(args.modes, args.cars, args.seeds)
             if (m, c, s) not in done]

    config = {
        "study": args.study,
        "label": study["label"],
        "modes": list(args.modes),
        "cars": list(args.cars),
        "seeds": list(args.seeds),
        "batches": batches,
        "horizon_s": horizon,
        "speed_m_s": args.speed,
        "layout": args.layout.name,
        "layout_bytes": args.layout.stat().st_size,
        "binary": str(binary.name),
        "service_time_s": 10.0,
        "dispatch_period_s": 2.0,
        "stall_threshold_s": 1500.0,
        "quiet_threshold_s": 3600.0,
        "energy_limit_s": None,
        "chain": bool(args.chain),
        "battery": {
            "capacity_wh": args.battery_wh,
            "empty_w": args.empty_w,
            "loaded_w": args.loaded_w,
            "service_w": args.service_w,
            "wait_w": args.wait_w,
            "charge_w": args.charge_w,
            "reserve_fraction": args.battery_reserve,
            "charge_at_fraction": args.battery_charge_at,
        } if args.battery_wh else None,
        "trace_dir": str(args.trace_dir) if args.trace_dir else None,
        "command_template": "pv_agv {layout} {mode} {cars} {batches} {speed} {seed} --horizon={horizon}"
                            + (" --chain" if args.chain else "")
                            + (f" --battery-wh={args.battery_wh}" if args.battery_wh else ""),
        "cases_planned": len(cases),
        "cases_already_done": len(done),
    }
    if args.dqn:
        config["routing"] = "dqn"
        config["model_sha256"] = hashlib.sha256(args.dqn.read_bytes()).hexdigest()
        config["binary_sha256"] = hashlib.sha256(binary.read_bytes()).hexdigest()
        config["layout_sha256"] = hashlib.sha256(args.layout.read_bytes()).hexdigest()
        config["dump_dir"] = str(args.dump_dir) if args.dump_dir else None
        config["command_template"] += f" --dqn={args.dqn}"
        if args.dqn_traffic_weight:
            config["dqn_traffic_weight"] = args.dqn_traffic_weight
            config["command_template"] += f" --dqn-traffic-weight={args.dqn_traffic_weight}"
    config_file = output.with_name(output.stem + "_config.json")
    if args.dqn and output.exists() and not config_file.exists():
        parser.error("an existing DQN output needs its original configuration snapshot")
    if args.dqn and config_file.exists():
        old_config = json.loads(config_file.read_text(encoding="utf-8"))
        resume_counts = {"cases_planned", "cases_already_done"}
        if any(old_config.get(key) != value for key, value in config.items() if key not in resume_counts):
            parser.error("existing output uses different settings, model, or simulator")
    elif not config_file.exists():
        config_file.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n",
                               encoding="utf-8")

    def run(case):
        mode, cars, seed = case
        command = [str(binary), str(args.layout), mode, str(cars), str(batches),
                   str(args.speed), str(seed), f"--horizon={horizon}"]
        if args.chain:
            command.append("--chain")
        if args.battery_wh:
            command.append(f"--battery-wh={args.battery_wh}")
            command += [f"--empty-w={args.empty_w}", f"--loaded-w={args.loaded_w}",
                        f"--service-w={args.service_w}", f"--wait-w={args.wait_w}",
                        f"--charge-w={args.charge_w}",
                        f"--battery-reserve={args.battery_reserve}",
                        f"--battery-charge-at={args.battery_charge_at}"]
        if args.dqn:
            command.append(f"--dqn={args.dqn}")
        if args.dqn_traffic_weight:
            command.append(f"--dqn-traffic-weight={args.dqn_traffic_weight}")
        if args.dump_dir:
            dump_file = args.dump_dir / f"{args.study}_{mode}_{cars}_{seed}.txt"
            command.append(f"--dump={dump_file}")
        trace_file = None
        if args.trace_dir:
            battery_tag = f"_b{str(args.battery_wh).replace('.', 'p')}wh" if args.battery_wh else ""
            trace_file = args.trace_dir / f"trace_{args.study}_{mode}_{cars}_{seed}{battery_tag}.csv"
            command.append(f"--trace={trace_file}")
        started = time.time()
        try:
            process = subprocess.run(command, text=True, capture_output=True, timeout=args.timeout)
            values = process.stdout.strip().split(",")
            record = dict(zip(HEADER, values)) if len(values) == len(HEADER) else {}
            record.update(mode=mode, cars=cars, seed=seed, batches=batches, speed=args.speed)
            record.update(exit_code=process.returncode,
                          error=process.stderr.strip().replace("\n", " | "),
                          wall_s=round(time.time() - started, 3),
                          trace_file=str(trace_file) if trace_file else "")
            return record
        except subprocess.TimeoutExpired:
            return dict(mode=mode, cars=cars, seed=seed, batches=batches, speed=args.speed,
                        exit_code=124, error=f"timeout after {args.timeout}s",
                        wall_s=args.timeout,
                        trace_file=str(trace_file) if trace_file else "")

    # On DQN resume, replace incomplete/error rows so a paired comparison gets
    # one row per case. Completed rows and their original traces are retained.
    if args.dqn and existing:
        kept = [r for r in existing if r.get("exit_code") in ("0", "1") and r.get("finished")]
        if len(kept) != len(existing):
            replacement = output.with_suffix(output.suffix + ".resume")
            with replacement.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerows(kept)
            replacement.replace(output)
    with output.open("a", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        if output.stat().st_size == 0:
            writer.writeheader()
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(run, case) for case in cases]
            for index, future in enumerate(as_completed(futures), 1):
                record = future.result()
                writer.writerow(record)
                file.flush()
                print(f"{index}/{len(cases)} {record['mode']} cars={record['cars']} "
                      f"seed={record['seed']} exit={record['exit_code']} "
                      f"finished={record.get('finished', '?')}", flush=True)


if __name__ == "__main__":
    main()
