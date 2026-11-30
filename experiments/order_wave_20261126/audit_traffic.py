"""Independently recompute public-road traffic from the native simulator CSVs."""
import argparse
import csv
import hashlib
import json
import statistics
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        yield from csv.DictReader(handle)


def write_rows(path, records):
    if records:
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(records[0]))
            writer.writeheader()
            writer.writerows(records)


def road_geometry(path):
    nodes = {int(r["node"]): r for r in rows(path) if int(r["node"]) >= 0}
    tracks = {}
    for row in nodes.values():
        if row["kind"] != "road":
            continue
        for direction in ("north", "east", "south", "west"):
            other = nodes.get(int(row[direction]))
            if other and other["kind"] == "road":
                points = sorted((int(x["x"]), int(x["y"])) for x in (row, other))
                tracks[int(row[f"{direction}_track"])] = points
    return tracks


def traffic(path, roads, hotspots, wave_profile):
    entries = Counter()
    waits = Counter()
    busy = Counter()
    bins = Counter()
    intervals = defaultdict(list)
    pulse = Counter()
    for row in rows(path):
        track = int(row["track"])
        begin, end, wait = (float(row[key]) for key in ("begin_s", "end_s", "wait_s"))
        assert 0 <= begin <= end <= 14400.002 and wait >= 0, (path, row)
        if begin == end:
            # A boundary-clipped interval can round to zero at CSV precision.
            continue
        intervals[track].append((begin, end))
        if track not in roads:
            continue
        entries[track] += 1
        waits[track] += wait
        busy[track] += end - begin
        for timebin in range(int(begin // 60), int(end // 60) + 1):
            bins[track, timebin] += max(0, min(end, (timebin + 1) * 60) - max(begin, timebin * 60))
        if wave_profile and begin < 7200 and begin % 1200 < 300:
            pulse["road_wait"] += wait
            if track in hotspots:
                pulse["hot_wait"] += wait
                pulse["hot_entries"] += 1
    for track, spans in intervals.items():
        spans.sort()
        assert all(first[1] <= second[0] + .002 for first, second in zip(spans, spans[1:])), (path, track)
    assert max(bins.values(), default=0) <= 60.002, path
    hot_entries = sum(entries[t] for t in hotspots)
    all_entries = sum(entries.values())
    return {
        "road_entries": all_entries,
        "road_wait_s": sum(waits.values()),
        "hot_entries": hot_entries,
        "hot_entry_share": hot_entries / all_entries if all_entries else 0,
        "elsewhere_entries": all_entries - hot_entries,
        "hot_wait_s": sum(waits[t] for t in hotspots),
        "elsewhere_wait_s": sum(wait for t, wait in waits.items() if t not in hotspots),
        "hot_peak_60s_occ": max((value / 60 for (t, _), value in bins.items() if t in hotspots), default=0),
        "road_peak_60s_occ": max(bins.values(), default=0) / 60,
        "postpulse_300s_road_wait_s": pulse["road_wait"],
        "postpulse_300s_hot_wait_s": pulse["hot_wait"],
        "postpulse_300s_hot_entries": pulse["hot_entries"],
    }


def order_metrics(path, releases, machines):
    issued = {}
    complete = {}
    for event in rows(path):
        if event["event"] not in {"dispatch", "deliver"}:
            continue
        batch = int(event["batch"])
        if batch == 0:
            continue
        now = float(event["time"])
        release, line = releases[batch]
        if event["event"] == "dispatch" and event["from"] == "-1":
            assert batch not in issued and now + .002 >= release, (path, event)
            assert machines[int(event["to"])] == (0, line), (path, event)
            issued[batch] = now
        if event["event"] == "deliver" and event["to"] == "-1":
            assert batch in issued and batch not in complete and now >= issued[batch], (path, event)
            complete[batch] = now - release
    return {
        "admitted": len(issued),
        "completed_from_events": len(complete),
        "mean_order_lead_s": statistics.mean(complete.values()) if complete else 0,
        "mean_order_admission_wait_s": statistics.mean(
            now - releases[b][0] for b, now in issued.items()) if issued else 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case_index", type=Path, help="runs.csv produced by run_independent.py")
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    out = args.case_index.resolve().parent
    config = json.loads((out / "config.json").read_text(encoding="utf-8"))
    layout = here / "src_independent" / "layout_three_lines.txt"
    roads = road_geometry(layout.with_name("layout_three_lines_grid.csv"))
    assert hashlib.sha256(layout.read_bytes()).hexdigest() == config["layout_sha256"], layout
    hotspot_rows = list(rows(here / "reference" / "audit_hotspots.csv"))
    hotspots = defaultdict(set)
    for row in hotspot_rows:
        track = int(row["track"])
        assert roads[track] == [tuple(map(int, row[name].strip("()").split(",")))
                                for name in ("start_xy", "end_xy")], row
        hotspots[int(row["cars"])].add(track)
    layouts = [(int(parts[1]), int(parts[8])) for line in
               layout.read_text(encoding="utf-8").splitlines()
               if (parts := line.split()) and parts[0] == "MACHINE"]
    releases = {}
    for profile, digest in config["profiles"].items():
        path = here / "profiles" / f"{profile}.csv"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, path
        releases[profile] = {int(r["batch"]): (float(r["release_s"]), int(r["line"])) for r in rows(path)}
    columns = ("profile", "cars", "seed", "weight")
    expected = set(product(releases, map(str, config["cars"]), map(str, config["seeds"]), config["weights"]))
    audited = []
    seen = set()
    for row in rows(args.case_index):
        members = hotspots[int(row["cars"])]
        assert len(members) == 5, row["cars"]
        path = out / row["traffic"]
        assert row["exit_code"] == "0" and not row["error"], row
        assert all(row[name] == "0" for name in ("stalls", "reservation_conflicts", "deadlock_events")), row
        assert hashlib.sha256(path.read_bytes()).hexdigest() == row["traffic_sha256"], path
        key = tuple(row[name] for name in columns)
        assert key in expected and key not in seen, key
        seen.add(key)
        orders = order_metrics(out / row["trace"], releases[row["profile"]], layouts)
        assert orders["completed_from_events"] == int(row["finished"]), row
        audited.append(row | orders | traffic(path, roads, members, row["profile"] != "steady"))
    assert expected == seen, sorted(expected - seen)
    write_rows(out / "audit_hotspots.csv", hotspot_rows)
    write_rows(out / "audit_traffic.csv", audited)
    groups = defaultdict(list)
    base = {(r["profile"], r["cars"], r["seed"]): r for r in audited if float(r["weight"]) == 0}
    for row in audited:
        key = row["profile"], row["cars"], row["seed"]
        ref = base[key]
        fields = {name: float(value) - float(ref[name]) for name, value in row.items()
                  if name in {"finished", "admitted", "waiting_s", "moving_s", "empty_moving_s"}
                  or name.endswith("_s") and name != "makespan_s"
                  or name.endswith(("_entries", "_share", "_occ"))}
        if int(row["complete"]) and int(ref["complete"]):
            fields["completed_makespan_s"] = float(row["makespan_s"]) - float(ref["makespan_s"])
        groups[key[:2] + (row["weight"],)].append(fields)
    summary = []
    for (profile, cars, weight), group in sorted(groups.items()):
        for metric in sorted(set().union(*group)):
            values = [r[metric] for r in group if metric in r]
            summary.append({"profile": profile, "cars": cars, "weight": weight,
                            "metric": metric, "n": len(values),
                            "mean_delta": statistics.mean(values),
                            "sd_delta": statistics.stdev(values) if len(values) > 1 else "",
                            "min_delta": min(values), "max_delta": max(values),
                            "n_lower": sum(x < 0 for x in values), "n_higher": sum(x > 0 for x in values)})
    write_rows(out / "audit_paired.csv", summary)
    print(f"Audited traffic: {len(audited)}; group count: {len(groups)}")


if __name__ == "__main__":
    main()
