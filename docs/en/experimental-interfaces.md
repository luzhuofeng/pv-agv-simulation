# Experimental interface reference

[English index](index.md) · [简体中文](../zh-CN/experimental-interfaces.md)

This page is the project counterpart to the preview interface category in the release documentation. It describes optional strategies and a small-map comparison entry point. Record experiment results with the layout, fleet size, seed, and model weights.

## Periodic in-transit replanning

`--replan-interval=S` enables replanning on the simulation clock. `S` must be finite and at least 0.1 seconds. It requires `full` A* and is incompatible with DQN inference and training. The simulator preserves the committed path to the next mutable arrival, plans the remainder against staged reservations, and checks energy, trip duration, and entry headway. An ordinary replan must make at least one milestone earlier without delaying the others. Reservations and the path are updated after the candidate passes validation. The current entry point reads the reservation state at periodic triggers.

`--charge-traffic-priority` also requires `--battery-wh`. A returning vehicle that has unloaded and reached its charging threshold receives priority. The planner can rearrange mutable future reservations with one ordinary returning vehicle. It commits both changes once both return paths are feasible. Yielding applies to vehicles already on their return legs.

```powershell
.\build-docs\pv_agv.exe .\layout_three_lines.txt full 24 40 0.8 17 --replan-interval=12 --congestion-weight=3 --battery-wh=40 --battery-charge-at=0.45 --charge-traffic-priority --trace=rolling-priority-trace.csv
```

Read `rolling_replan` on standard error. `attempts` counts trials, `commits` counts updated vehicle paths, `priority_attempts` and `priority_commits` count the corresponding priority-vehicle actions, and `priority_yields` counts successful pairwise yields. Match `replan_commit` and `replan_yield` events by timestamp in the trace. See the [user guide](user-guide.md) for a runnable example.

## DQN routing

| Option | Use |
| --- | --- |
| `--dqn=FILE` | Loads existing weights and replaces the route solver. Production, dispatch, and reservation processing continue to use the same pipeline. |
| `--dqn-train=FILE` | Trains and attempts to write a new weights file. Mutually exclusive with `--dqn`. Existing files are rejected. Saving requires optimizer updates and a passing conflict check. |
| `--dqn-variant=improved\|vanilla` | Training only. Defaults to `improved`. |
| `--dqn-traffic-weight=W` | Optional congestion ranking weight, default 0. A positive value requires `--dqn`. |

DQN uses the graph, reservations, and energy budget and returns an optional path. The dispatcher handles unsuccessful plans. Positive A* congestion weights, entry metering, turn study options, and rolling replanning are incompatible with DQN. When enabled, standard error reports calls, failures, budget failures, training samples, updates, and loss. Reproduce experiments with frozen weights and inputs, then check the logs and route constraints.

```powershell
.\build-docs\pv_agv.exe .\layout_three_lines.txt full 6 3 0.8 42 --dqn=experiments/v3/improved.weights
```

This smoke test completed three batches, with 63 DQN route calls and zero failures on standard error. It exercises checkpoint loading and the dispatch entry point.

## Classic discrete-time CBS

`cbs_small_map` is a separate CMake and CTest target. Run the following commands to check intersection conflicts, opposing edge swaps, and persistent goal occupancy on small maps.

```powershell
.\build-docs\cbs_small_map.exe
cmake -E chdir build-docs ctest -R cbs_small_map --output-on-failure
```

The header function `pv::cbs::solve(graph, agents, horizon, expansionLimit)` takes a discrete directed graph and fixed start and goal vertices. Moves and waits each take one time step. The objective is the sum of final arrival times. The result distinguishes `Solved`, `NoSolutionWithinHorizon`, and `ExpansionLimit`. The production simulator continues to use continuous-time reservations, and the CBS target provides a small-map coordination comparison. [CBS solver](../../cbs_small_map.hpp) · [verification entry point](../../cbs_small_map.cpp)
