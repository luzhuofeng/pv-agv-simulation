"""Execute the frozen order-wave matrix with independent per-line admission."""
import argparse
import csv
import hashlib
import itertools
import json
import subprocess
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "src_independent"
LAYOUT = SOURCE / "layout_three_lines.txt"
# This column order belongs to the frozen simulator, independently of the main simulator.
HEADER = (
    "mode cars batches speed seed complete makespan_s finished throughput_batches_h "
    "diffusion_starved_s diffusion_blocked_s diffusion_both_s moving_s waiting_s "
    "tardiness_s route_refusals stalls reservation_conflicts deliveries tray_returns "
    "empty_moving_s unfinished_batches pending_tasks refusal_pickup refusal_delivery "
    "refusal_return refusal_energy deadlock_events idle_stalls refused_stalls quiet_events "
    "unassigned_rounds t10_s t90_s steady_throughput_batches_h busy_at_end "
    "chained_trips chain_refusals charge_starts charge_completions charging_time_s "
    "charging_at_end final_wh_min final_wh_sum battery_prescreen_refusals battery_plan_refusals"
).split()
PROFILES = ("steady", "balanced", "localized")
CARS = (12, 30, 48)
WEIGHTS = ("0", "0.75", "1.5", "4")
SEEDS = (449, 563, 677)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(job, binary, out):
    profile, cars, weight, seed = job
    folder = out / f"{profile}_{cars}_{weight}_{seed}"
    folder.mkdir()
    native = folder / "stdout.txt"
    traffic = folder / "traffic.csv"
    trace = folder / "events.csv"
    command = [
        str(binary), str(LAYOUT), "full", str(cars), "180", "0.8", str(seed),
        "--horizon=14400", "--battery-wh=600", "--congestion-window=30",
        f"--congestion-weight={weight}", f"--release-profile={HERE / 'profiles' / (profile + '.csv')}",
        "--traffic-csv=traffic.csv", "--trace=events.csv",
    ]
    (folder / "command.json").write_text(json.dumps(command, ensure_ascii=False, indent=2), encoding="utf-8")
    record = dict(profile=profile, cars=cars, weight=weight, seed=seed,
                  traffic=traffic.relative_to(out).as_posix(), trace=trace.relative_to(out).as_posix(),
                  exit_code=-1, error="", traffic_sha256="")
    started = time.monotonic()
    try:
        result = subprocess.run(command, cwd=folder, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=150)
        native.write_text(result.stdout, encoding="utf-8")
        (folder / "stderr.txt").write_text(result.stderr, encoding="utf-8")
        record["exit_code"] = result.returncode
        for line in reversed(result.stdout.splitlines()):
            if line.startswith("full,"):
                values = next(csv.reader([line]))
                if len(values) != len(HEADER):
                    raise ValueError(f"Unexpected native columns: {len(values)} vs {len(HEADER)}")
                for name, value in zip(HEADER, values):
                    if name not in record:
                        record[name] = value
                break
        else:
            raise ValueError("No simulator summary row")
        if result.returncode:
            record["error"] = f"Simulator returned {result.returncode}"
        record["traffic_sha256"] = digest(traffic)
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        record["error"] = str(error)
    record["wall_s"] = round(time.monotonic() - started, 3)
    (folder / "result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    executable = "pv_agv_order_wave.exe" if os.name == "nt" else "pv_agv_order_wave"
    parser.add_argument("--binary", type=Path, default=HERE.parents[1] / "build" / executable)
    parser.add_argument("--output", type=Path, required=True, help="new directory for runs and traces")
    parser.add_argument("--smoke", action="store_true", help="run just one 0 vs 0.75 pair")
    args = parser.parse_args()
    binary = args.binary.resolve()
    out = args.output.resolve()
    if not binary.is_file():
        parser.error(f"simulator not found: {binary}")
    if out.exists():
        parser.error(f"output directory already exists: {out}")

    profiles, cars, weights, seeds = PROFILES, CARS, WEIGHTS, SEEDS
    if args.smoke:
        profiles, cars, weights, seeds = ("steady",), (12,), ("0", "0.75"), (449,)
    jobs = list(itertools.product(profiles, cars, weights, seeds))
    config_hashes = {name: digest(HERE / "profiles" / f"{name}.csv") for name in profiles}
    config = dict(profiles=config_hashes, cars=cars, weights=weights, seeds=seeds, batches=180,
                  speed_m_s=0.8, horizon_s=14400, battery_wh=600, window_s=30,
                  binary_sha256=digest(binary), layout_sha256=digest(LAYOUT),
                  source_sha256={p.name: digest(p) for p in sorted(SOURCE.glob("*"))
                                 if p.suffix in (".hpp", ".cpp")})
    out.mkdir(parents=True)
    (out / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    records = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for result in pool.map(run, jobs, itertools.repeat(binary), itertools.repeat(out)):
            records.append(result)
            if len(records) % 12 == 0:
                print(f"{len(records)}/{len(jobs)}", flush=True)
    fields = list(dict.fromkeys(key for row in records for key in row))
    with (out / "runs.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)
    invalid = [r for r in records if r["exit_code"] or r["error"]]
    (out / "status.json").write_text(json.dumps(dict(planned=len(jobs), collected=len(records),
                                                    invalid=invalid), indent=2), encoding="utf-8")
    print(f"{len(records)-len(invalid)}/{len(jobs)} valid", flush=True)
    return bool(invalid)


if __name__ == "__main__":
    raise SystemExit(main())
