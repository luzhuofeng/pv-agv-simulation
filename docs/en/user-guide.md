# User Guide

[Documentation index](index.md) · [简体中文](../zh-CN/user-guide.md)

The PV AGV simulator models production, transport, and charging in a synthetic photovoltaic cell workshop so that teams can compare fleet dispatch strategies. Run the commands below from the project directory. The examples use Windows PowerShell. Build from current source for the first run, since existing executables may predate the source.

## 1. Build and check the installation

Install CMake 3.16 or later, a C++17 compiler, and Ninja for the generator used below. An individual simulation and CTest require no Python. On Linux, use the same CMake commands, invoke the executable as `./build-docs/pv_agv`, and adapt variables and redirections to your shell.

```powershell
cmake -S . -B build-docs -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-docs
cmake -E chdir build-docs ctest --output-on-failure
$sim = (Resolve-Path .\build-docs\pv_agv.exe).Path
```

Run the commands in order and inspect any diagnostic before proceeding after a nonzero exit. Calling `& $sim` without arguments displays usage and returns 2. See the [command-line reference](stable-cli-reference.md) for the complete option list.

## 2. Select and check a layout

| Layout | Use |
| --- | --- |
| [`layout.txt`](../../layout.txt) | Single-line smoke tests and regressions. |
| [`layout_three_lines.txt`](../../layout_three_lines.txt) | Main three-line scenario with raw and finished goods interfaces, machine berths, and private parking slots. |
| [Experimental layout](../../experiments/layout_b_20261126/layout_parallel_oneway.txt) | One-way alternative used in the paired layout study. Use the same layout in both arms when comparing policies alone. |

```powershell
& $sim .\layout_three_lines.txt check
& $sim .\layout_three_lines.txt grid > three-lines-grid.csv
```

Inspect parking, machine, node, and track counts, as well as `counterexamples`, directed reachability in both directions, and `weak_components`. The three-line example contains 401 nodes, 412 physical tracks, 45 machines, and 64 parking slots. Direction declarations such as `ROW` and `COL` define the permitted moves. Opposite directions of a physical track share a resource ID. When editing a layout, check that the machine service points remain reachable in the required directions.

### Layout entities

| Object | Record | Meaning |
| --- | --- | --- |
| Roads and intersections | `ROW y x1 x2 EAST`, `COL x y1 y2 BOTH` | Create directed edges between adjacent coordinates. A shared coordinate connects roads. Each step is one meter. |
| Service spur | `SPUR x y1 y2` | Adds a two-way edge between vertically adjacent coordinates for access to a service or parking point. |
| Machine | `MACHINE stage in_x in_y out_x out_y seconds capacity [line [initial_trays]]` | Defines a processing stage, input and output points, processing time, and capacity. Line and initial trays default to 0 and 2. |
| Material interfaces | `RAW x y`, `FINISHED x y` | Identify the source and finished-goods destination. A layout has one of each. |
| Parking slot | `PARK x y` | Marks a vehicle home and return point. When the battery model is enabled, vehicles charge here. |

The parser assigns track and node IDs. Use coordinates and connectivity to match physical tracks across layouts. See the [layout parser](../../layout.hpp).

## 3. Run a fixed scenario

```powershell
$out = New-Item -ItemType Directory -Force (Join-Path (Get-Location) 'doc-run')
& $sim .\layout_three_lines.txt full 6 3 0.8 42 "--trace=$($out.FullName)/trace.csv" "--traffic-csv=$($out.FullName)/traffic.csv" "--curve=$($out.FullName)/curve.csv"
```

The positional arguments specify the layout, mode, vehicle count, requested finished batches, speed in meters per second, and seed. This example uses six vehicles, three batches, and seed 42. The `complete` summary column and a `run_end` event with `complete=1` indicate that all batches finished. Add `--horizon=28800` to stop a shift study at eight hours. In that case, exit code 0 can accompany unfinished batches.

## 4. Compare congestion, turns, and charging returns

Keep the layout, vehicle and batch counts, speed, seed, and other settings fixed. Change only the policy under test. For example, compare zero congestion penalty with a weight of 0.75 in the same `full` mode.

```powershell
& $sim .\layout_three_lines.txt full 6 3 0.8 42 --congestion-weight=0
& $sim .\layout_three_lines.txt full 6 3 0.8 42 --congestion-weight=0.75 --congestion-window=30
& $sim .\layout_three_lines.txt full 6 3 0.8 42 --turn-90-s=2 --turn-heuristic --turn-stats
```

Use the short scenario to verify execution and logs. Evaluate congestion effects in paired tests at higher loads. `--turn-stats` emits planner calls, expanded states, planning time, and executed-turn statistics. It applies to `full` A* with `--chain` disabled.

The next example enables a 40 Wh battery, periodic rolling replanning, and priority for low-battery return trips. Remove only the priority flag to make a matched comparison.

```powershell
& $sim .\layout_three_lines.txt full 24 40 0.8 17 --congestion-weight=3 --replan-interval=12 --battery-wh=40 --battery-charge-at=0.45 --charge-traffic-priority "--trace=$($out.FullName)/priority-trace.csv"
Import-Csv -LiteralPath "$($out.FullName)/priority-trace.csv" | Where-Object event -in 'replan_commit','replan_yield','run_end'
```

Periodic replanning protects the committed route prefix and existing occupancy. It commits a new route only if the energy, time, and exclusivity constraints pass. The priority option applies to return trips. Run the separate small-map CBS example with `& .\build-docs\cbs_small_map.exe`.

## 5. Read outputs and inspect the run

| Output | What to inspect |
| --- | --- |
| Standard output | A single headerless CSV summary. Check completion and finished batch count first, then compare travel, waiting, lateness, and reservation conflicts. |
| `trace.csv` | Dispatch, pickup, delivery, charging, replanning, and end events by simulated time. |
| `traffic.csv` | Half-open movement intervals `[begin_s, end_s)` grouped by physical `track`, with pre-entry waiting. |
| `curve.csv` | Sampled production totals, travel, waiting, and busy vehicles. Use `--sample=60` for 60-second sampling in a short run. |
| `--dump=FILE` | Stall diagnostics and backlog at the end of the run. |

Use plotting tools to inspect trace and curve CSVs. Keep the layout, full command, build revision, and outputs together. [Order-wave experiments](../../experiments/order_wave_20261126/README.md) · [Simulation integration](simulation-integration.md)
