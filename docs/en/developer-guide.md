# Developer guide

[English index](index.md) · [简体中文](../zh-CN/developer-guide.md)

This guide covers maintenance of the C++ simulator, algorithms, and experiment interfaces. The source and its tests define the current behavior. The project uses C++17 and CMake and runs the simulator in one process.

## Build and verification

Run these PowerShell commands from the project root. Keep the existing generator for a configured build tree, or choose a new build directory.

```powershell
cmake -S . -B build-docs -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-docs
cmake -E chdir build-docs ctest --output-on-failure
.\build-docs\pv_agv.exe .\layout_three_lines.txt check
```

This example uses Ninja. You can select a different installed generator. The layout check reports directed edges, physical tracks, counterexamples, and weakly connected components. See the [CLI reference](stable-cli-reference.md) for simulation commands and output.

## Components and control flow

| Component | Responsibility | Source |
| --- | --- | --- |
| Layout | Reads the synthetic workshop layout and builds directed adjacency, shared physical track IDs, and service points. | [layout.hpp](../../layout.hpp) |
| Production | Generates candidate tasks from process, inventory, and berth reservations. Checks material conservation. | [production.hpp](../../production.hpp) |
| Routing and reservations | Plans timed paths using safe node and track intervals. Opposite directed edges may share one physical track. | [routing.hpp](../../routing.hpp) |
| Dispatch and execution | Filters vehicles, plans pickup, delivery, and return, and commits feasible trips. Advances simulation time and emits logs. | [main.cpp](../../main.cpp) |
| Energy | Accounts for empty travel, loaded travel, service, and waiting. Manages charging at the parking position. | [battery.hpp](../../battery.hpp) |
| Experimental algorithms | DQN provides an alternative single-vehicle planner. CBS provides discrete small-map multi-vehicle comparisons. | [dqn_route.hpp](../../dqn_route.hpp) · [cbs_small_map.hpp](../../cbs_small_map.hpp) |

Dispatch uses `Production::candidates(now)` and screens trips based on vehicle availability, reachability, and energy. A complete trip combines three timed paths. Dispatch commits the vehicle, material, and traffic reservations after the full trip passes energy and traffic checks. The simulator advances to the next relevant event, such as dispatch, pickup, delivery, parking, charging, or machine completion, and updates production and vehicle state in chronological order.

## Interface ownership

Group 1 maintains field, unit, and failure-handling specifications. Group 2 supplies versioned layouts and scenarios. Group 3 maintains routes and traffic reservations. The router derives congestion estimates from the same reservation table. Group 4 advances simulation time and exports execution events and track intervals. Group 5 keeps versions of launch commands, parameters, layouts, and results traceable. See [simulation integration](simulation-integration.md) for the runnable comparison and the [contribution guide](../../CONTRIBUTING.md) for the review workflow.

## Changes and regression checks

For a scoring change, retain reservation checks and compare runs on the same layout, tasks, and seed. For a layout change, verify reachability, shared track IDs for opposing directions, and parking isolation. For an execution change, check material conservation, clock advancement, committed prefixes, and battery reserve. CTest covers layouts, traffic policies, DQN components, CBS, charging, chained dispatch, and rolling replanning. Report results within the scope of the checks performed.

See the [C++ reference](cpp-api-reference.md), [extension guide](extension-guide.md), and [experimental interfaces](experimental-interfaces.md).
