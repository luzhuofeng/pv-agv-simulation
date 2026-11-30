# Strategy extension guide

[English index](index.md) · [简体中文](../zh-CN/extension-guide.md)

The project supports extension through **runtime strategy options** and **compile-time C++ integration points**. This is the project counterpart to the extension-binding section of the openTCS documentation. The simulator uses a single executable. Strategies are wired in source and built into that executable.

## Choosing an extension point

| Goal | Entry point | Contract to preserve |
| --- | --- | --- |
| Add a routing preference | Review `TrafficPolicy`, `TurnPolicy`, and `pv::plan` in [routing.hpp](../../routing.hpp). Check whether existing options express it first. | Soft preferences affect scoring. The simulation model accounts for travel time and enforces node and track exclusivity. |
| Add a route solver | Select it in `Simulation::planLeg`. See the A* and DQN branches in [main.cpp](../../main.cpp). | Use the current graph and reservations and preserve the `std::optional<Path>` result. The caller commits a trip after all checks pass. |
| Change task assignment | Review `Simulation::dispatch`, `eligible`, and `makeTrip`. Preserve task and material constraints in [production.hpp](../../production.hpp). | Candidate evaluation precedes production reservation. Failed vehicles leave the task available for later dispatch where feasible. |
| Change traffic coordination | Implement the policy where reservations and rolling replanning are managed. See [routing.hpp](../../routing.hpp) and [main.cpp](../../main.cpp). | Opposite directions on a physical track share the same resource. Protect executed and committed path prefixes. |
| Add an export format | Emit execution events in the simulation layer. Give the new file its own option and preserve the existing summary CSV order. | Event times use simulation seconds. Distinguish simulated waiting from measured compute time. |

## Congestion cost as an example

In enhanced search, each edge's congestion score is **weight × edge travel seconds × the reserved fraction of a window around expected traversal**. For a new score term, specify its units and input data and preserve a default setting that disables it. Planning uses reservation estimates. Experiments use execution traces for waiting, traffic, and density. Compare runs with the same layout, tasks, and seed.

Start with small tests for an empty track, a fully occupied track, shared tracks in both directions, and infeasibility. Then run a small production scenario and verify material conservation and execution-interval exclusivity. For a new planner, check static reachability, service access at the goal, and insufficient-energy behavior.

## Build and integration checks

1. When changing options in [main.cpp](../../main.cpp), also check validation and update the [CLI reference](stable-cli-reference.md).
2. Add a short behavior-specific test in [CMakeLists.txt](../../CMakeLists.txt). Cover the strategy in isolation and the production simulation separately.
3. Run `ctest --output-on-failure` in the build directory. Compare the same scenario with the strategy enabled and disabled, saving inputs, logs, and results.

See the [C++ base interface reference](cpp-api-reference.md) for signatures and the [experimental interface reference](experimental-interfaces.md) for option compatibility.
