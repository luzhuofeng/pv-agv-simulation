# PV Workshop AGV Simulation Documentation

[简体中文版](../zh-CN/index.md) · [Language selector](../README.md)

This project simulates multi-AGV pickup and delivery, traffic reservations, and production in a photovoltaic cell workshop. The documentation covers the C++17 simulation snapshot of 2026-11-27. Its organization follows openTCS, and its manuals and interfaces describe this project's implementation. The command-line program is the primary entry point and exports execution records as CSV. Physical vehicle integration is documented as a design reference.

## User resources

| Document | What it helps you do |
| --- | --- |
| [User guide](user-guide.md) | Build the project, check a map, run a simulation, and read the results. |
| [Simulation integration guide](simulation-integration.md) | Connect the map, dispatcher, router, and simulation clock. Reproduce the two-weight example and check reservations and execution records. |
| [Vehicle adapter integration guide](vehicle-adapter-integration.md) | Understand the current execution data handoff and what a future VDA 5050 1.1 or 2.0 vehicle integration would need to validate. |
| [FAQ](faq.md) | Diagnose map, configuration, unfinished-work, congestion, and replay questions. |

## Developer resources

| Document | What it helps you do |
| --- | --- |
| [Developer guide](developer-guide.md) | Understand architecture and task flow, then find source entry points, boundaries, and tests. |
| [C++ base interface reference](cpp-api-reference.md) | Look up the semantics of maps, tasks, vehicles, paths, reservations, battery state, and the simulation loop. |
| [Component extension guide](extension-guide.md) | Adapt routing, dispatch, and experimental policies through existing source-level extension points. |
| [Stable CLI and output reference](stable-cli-reference.md) | Look up common commands, configuration, exit codes, and output fields. |
| [On-demand yielding benchmark (Chinese)](../../experiments/deadlock/README.md) | Build and run variant C and follow its idle-vehicle relocation evidence. |
| [Experimental interface reference](experimental-interfaces.md) | Check DQN, periodic replanning, charging-return priority, and the standalone CBS small-map examples. |

## Release and collaboration

| Document | Contents |
| --- | --- |
| [Change log](changelog.md) | Implementation history supported by project records and notes on reproducing results. |
| [Contributors and responsibilities](contributors.md) | Responsibilities and submission workflow for the five teams. |

## Where to start

1. **First run.** Use the [user guide](user-guide.md) to check a map and run a small scenario.
2. **Cross-team integration.** Read the [simulation integration guide](simulation-integration.md), then use the [C++ base interface reference](cpp-api-reference.md) to check data semantics.
3. **Changing a policy or interpreting results.** Use the [component extension guide](extension-guide.md) and [experimental interface reference](experimental-interfaces.md). Then rerun a controlled comparison and retain its logs.

See [Order-wave experiments](../../experiments/order_wave_20261126/README.md) for reproducible scenarios and the [contribution guide](../../CONTRIBUTING.md) for submission and review. The structure draws on the [openTCS user guide](https://opentcs.org/docs/7/users-guide.html#_environmental_entities).
