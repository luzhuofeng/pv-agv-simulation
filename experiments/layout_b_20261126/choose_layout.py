"""Select a strongly connected corridor orientation using calibration trip distances."""

import csv
import json
import re
import subprocess
from collections import Counter, deque
from itertools import permutations
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DESIGN = HERE / "design"
BASE = ROOT / "layout_three_lines.txt"
GRID = ROOT / "layout_three_lines_grid.csv"
EXE = ROOT / "build_congestion_abc" / "pv_agv.exe"
COLUMNS = (1, 17, 33)
SEEDS = (83, 127)


def load_graph(grid):
    nodes = {}
    graph = {}
    with grid.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            node = int(row["node"])
            if node < 0:
                continue
            nodes[node] = (int(row["x"]), int(row["y"]))
            graph[node] = [int(row[key]) for key in ("north", "east", "south", "west")
                           if int(row[key]) >= 0]
    return nodes, graph


def trip_flows(nodes):
    positions = {position: node for node, position in nodes.items()}
    inputs, outputs = [], []
    terminals = {}
    for line in BASE.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if parts and parts[0] == "MACHINE":
            inputs.append(positions[int(parts[2]), int(parts[3])])
            outputs.append(positions[int(parts[4]), int(parts[5])])
        elif parts and parts[0] in ("RAW", "FINISHED"):
            terminals[parts[0]] = positions[int(parts[1]), int(parts[2])]
    flows = {"loaded": Counter(), "empty": Counter()}
    for seed in SEEDS:
        path = DESIGN / f"calibration_{seed}.csv"
        frozen = (ROOT / "experiments" / "high_fleet_b_20261126" / "results" / "screen"
                  / "weight_0" / f"B_60_{seed}" / "stdout.txt")
        fresh = DESIGN / f"calibration_{seed}_stdout.txt"
        if fresh.read_text().strip() != frozen.read_text().strip():
            raise ValueError(f"Calibration seed {seed} differs from frozen baseline")
        with path.open(encoding="utf-8", newline="") as file:
            events = list(csv.DictReader(file))
        parks = {}
        for row in events:
            if row["event"] == "return":
                vehicle, park = int(row["vehicle"]), int(row["to"])
                if parks.setdefault(vehicle, park) != park:
                    raise ValueError("A vehicle returned to different parks")
        if len(parks) != 60 or len(set(parks.values())) != 60:
            raise ValueError("Expected 60 individual parking berths")
        for row in events:
            if row["event"] != "dispatch":
                continue
            park = parks[int(row["vehicle"])]
            source, target = int(row["from"]), int(row["to"])
            # The event log reports production indices for dispatch, graph IDs for parking.
            pickup = terminals["RAW"] if source == -1 else outputs[source]
            delivery = terminals["FINISHED"] if target == -1 else inputs[target]
            flows["loaded"][pickup, delivery] += 1
            flows["empty"][park, pickup] += 1
            flows["empty"][delivery, park] += 1
    return flows


def distances(graph, start):
    distance = {start: 0}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for next_node in graph[node]:
            if next_node not in distance:
                distance[next_node] = distance[node] + 1
                queue.append(next_node)
    return distance


def apply_directions(nodes, original, directions):
    def permits(a, b):
        x0, y0 = nodes[a]
        x1, y1 = nodes[b]
        if x0 != x1 or x0 not in directions or not (4 <= min(y0, y1) < max(y0, y1) <= 28):
            return True
        return (y1 > y0) == (directions[x0] == "SOUTH")

    return {node: [other for other in neighbors if permits(node, other)]
            for node, neighbors in original.items()}


def assess(graph, flows):
    reverse = {node: [] for node in graph}
    for source, destinations in graph.items():
        for destination in destinations:
            reverse[destination].append(source)
    start = next(iter(graph))
    if any(len(distances(network, start)) != len(graph) for network in (graph, reverse)):
        return None
    sources = {source for flow in flows.values() for source, _ in flow}
    lookup = {source: distances(graph, source) for source in sources}
    return {f"{kind}_m": sum(lookup[a][b] * count for (a, b), count in flow.items())
            for kind, flow in flows.items()}


def export_layout(nodes, original, directions):
    lines = BASE.read_text(encoding="utf-8").splitlines()
    changed = 0
    for i, line in enumerate(lines):
        match = re.fullmatch(r"SPUR (\d+) (\d+) (\d+)", line)
        if not match:
            continue
        x, y0, y1 = map(int, match.groups())
        if x in directions and 4 <= y0 and y1 <= 28:
            lines[i] = f"COL {x} {y0} {y1} {directions[x]}"
            changed += 1
    if changed != 48:
        raise ValueError(f"Expected 48 changed unit segments, got {changed}")
    lines[2] = "# Two interior vertical connectors are opposite one-way; the third remains two-way."
    layout = HERE / "layout_parallel_oneway.txt"
    layout.write_text("\n".join(lines) + "\n", encoding="utf-8")
    grid = HERE / "layout_parallel_oneway_grid.csv"
    with grid.open("wb") as file:
        subprocess.run([str(EXE), str(layout), "grid"], check=True, stdout=file)
    exported_nodes, exported = load_graph(grid)
    if nodes != exported_nodes or any(
        set(exported[node]) != set(want) for node, want in apply_directions(nodes, original, directions).items()
    ):
        raise ValueError("Generated grid does not match selected direction changes")
    checked = subprocess.run([str(EXE), str(layout), "check"], check=True, capture_output=True, text=True)
    for line in ("parking 64", "parking_not_private 0", "machine_berth_not_private 0",
                 "counterexamples 0", "unreachable_forward 0", "unreachable_backward 0"):
        if line not in checked.stdout.splitlines():
            raise ValueError(f"Layout check failed witness {line}")
    (DESIGN / "layout_check.txt").write_text(checked.stdout, encoding="utf-8")


def main():
    nodes, original = load_graph(GRID)
    flows = trip_flows(nodes)
    records = []
    for directions in ({}, *({south: "SOUTH", north: "NORTH"}
                              for south, north in permutations(COLUMNS, 2))):
        graph = apply_directions(nodes, original, directions)
        costs = assess(graph, flows)
        row = {"map": "original" if not directions else "candidate",
               **{f"x{x}": directions.get(x, "BOTH") for x in COLUMNS},
               "strongly_connected": costs is not None, "loaded_m": "", "empty_m": "", "total_m": ""}
        if costs is not None:
            row.update(costs, total_m=sum(costs.values()))
        records.append(row)
    eligible = [row for row in records if row["map"] == "candidate" and row["strongly_connected"]]
    winner = min(eligible, key=lambda row: (row["total_m"], row["loaded_m"]))
    directions = {x: winner[f"x{x}"] for x in COLUMNS if winner[f"x{x}"] != "BOTH"}
    export_layout(nodes, original, directions)
    with (DESIGN / "orientation_scores.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    with (DESIGN / "calibration_flows.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("kind", "from_x", "from_y", "to_x", "to_y", "legs"))
        writer.writerows((kind, *nodes[a], *nodes[b], count) for kind, flow in flows.items()
                         for (a, b), count in sorted(flow.items()))
    selected = {"seeds": list(SEEDS), "cars": 60, "congestion_weight": 0,
                "calibration_legs": {k: sum(v.values()) for k, v in flows.items()},
                "selected": winner, "original": records[0]}
    (DESIGN / "selection.json").write_text(json.dumps(selected, indent=2), encoding="utf-8")
    print(json.dumps(selected, ensure_ascii=False))


if __name__ == "__main__":
    main()
