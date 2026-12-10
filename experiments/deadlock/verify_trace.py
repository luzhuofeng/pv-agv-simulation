"""Independently reconstruct node, physical track and conflict-block occupancy."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path


EPS = 1e-7


def rows(path, delimiter=","):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream, delimiter=delimiter))


def conflict_count(occupied):
    conflicts = 0
    for intervals in occupied.values():
        active = {}
        for begin, end, vehicle in sorted(intervals):
            active = {owner: until for owner, until in active.items() if until > begin + EPS}
            if end > begin + EPS:
                conflicts += sum(owner != vehicle for owner in active)
                active[vehicle] = max(end, active.get(vehicle, end))
    return conflicts


def audit(inputs, results):
    state = json.loads((results / "engine.json").read_text(encoding="utf-8"))
    observed = state["observed_s"]
    orders = rows(results / "orders.csv")
    expected_orders = rows(inputs / "orders.tsv", "\t")
    assert len(orders) == len(expected_orders)
    assert {row["order"] for row in orders} == {str(int(row["order"])) for row in expected_orders}
    for order in orders:
        event_times = [float(order[key]) for key in (
            "release_s", "assigned_s", "pickup_s", "dropoff_s", "finished_s"
        ) if order[key]]
        assert event_times == sorted(event_times)
        assert bool(order["finished_s"]) == (order["state"] == "finished")

    edges = {(str(int(row["from_node"])), str(int(row["to_node"]))): row
             for row in rows(inputs / "edges.tsv", "\t")}
    blocks_by_track = defaultdict(set)
    for edge in edges.values():
        if int(edge["block"]) >= 0:
            blocks_by_track[str(int(edge["track"]))].add(str(int(edge["block"])))
    moves = defaultdict(list)
    tracks = defaultdict(list)
    blocks = defaultdict(list)
    nodes = defaultdict(list)
    empty_distance = 0.0
    empty_travel = 0.0
    for move in rows(results / "tracks.csv"):
        edge = edges[(move["from_node"], move["to_node"])]
        assert int(edge["track"]) == int(move["track"])
        begin = float(move["begin_s"])
        end = float(move["end_s"]) if move["end_s"] else observed
        moves[move["vehicle"]].append((begin, end, move))
        reservation = (begin - float(edge["door_s"]), end, move["vehicle"])
        tracks[move["track"]].append(reservation)
        for block in blocks_by_track[move["track"]]:
            blocks[block].append(reservation)
        if move["loaded"] == "0":
            empty_travel += end - begin
            full_time = float(edge["length_m"]) / min(0.8, float(edge["speed_m_s"]))
            empty_distance += float(edge["length_m"]) * min(1.0, (end - begin) / full_time)
    for opening in rows(results / "door.csv"):
        reservation = (float(opening["begin_s"]), float(opening["end_s"]), opening["vehicle"])
        track = opening["track"]
        tracks[track].append(reservation)
        for block in blocks_by_track[track]:
            blocks[block].append(reservation)

    for vehicle in rows(inputs / "vehicles.tsv", "\t"):
        owner = str(int(vehicle["vehicle"]))
        node = str(int(vehicle["node"]))
        arrived = 0.0
        for begin, end, move in sorted(moves[owner], key=lambda event: event[0]):
            assert move["from_node"] == node and begin >= arrived - EPS
            nodes[node].append((arrived, begin, owner))
            node, arrived = move["to_node"], end
        nodes[node].append((arrived, observed, owner))

    conflict_summary = {
        "node_conflicts": conflict_count(nodes),
        "physical_track_conflicts": conflict_count(tracks),
        "mutual_exclusion_conflicts": conflict_count(blocks),
    }
    assert not any(conflict_summary.values()), conflict_summary
    complete = [float(order["finished_s"]) for order in orders if order["state"] == "finished"]
    return {
        **conflict_summary,
        "observed_s": observed,
        "finished": len(complete),
        "active": sum(order["state"] == "active" for order in orders),
        "pending": sum(order["state"] == "pending" for order in orders),
        "unreleased": sum(order["state"] == "unreleased" for order in orders),
        "stalled": bool(state["stalls"]),
        "last_finished_s": max(complete, default=None),
        "finish_28_s": sorted(complete)[27] if len(complete) >= 28 else None,
        "empty_distance_m": empty_distance,
        "empty_travel_s": empty_travel,
        "dispatch_wait_s": sum(float(order["assigned_s"]) - float(order["release_s"])
                               for order in orders if order["assigned_s"]),
        "approach_wait_s": sum(float(wait["end_s"]) - float(wait["begin_s"])
                               for wait in rows(results / "approach_waits.csv")),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.inputs, args.results), indent=2))


if __name__ == "__main__":
    main()
