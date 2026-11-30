# Change Log

[Documentation index](index.md) · [简体中文版](../zh-CN/changelog.md)

Dates identify engineering records and verification snapshots. Experiments currently use dates and build provenance to identify versions. Formal release tags are pending.

## 2026-11-27 · Cross-team integration and multi-AGV coordination

- Documented map and task inputs, reservation and admission decisions, the simulation clock, logging, and acceptance ownership. Reproduced a fixed six-vehicle, three-batch example with two congestion weights and checked physical-track intervals for overlap.
- Added optional periodic in-transit replanning to the `full` A* program. It preserves the committed route prefix, revalidates the remaining trip, and retains the original reservations if planning fails. External triggers based on actual vehicle delays or road obstructions remain to be integrated.
- Added optional yielding for low-battery vehicles returning to charge. A 24-vehicle, 40-batch fixture observed one adjustment of future reservations for two vehicles and completed all 40 batches. It verifies the mechanism. Its benefit across scenarios remains to be measured.
- Added standalone small-map examples for classic discrete-time CBS to CMake and CTest. The main simulation still uses continuous-time reservations.

[Interface and reproduction examples](simulation-integration.md) · [Test configuration](../../CMakeLists.txt)

## 2026-11-26 · Congestion, turns, and map comparisons

- Archived inputs, summaries, and trace locations for congestion A/B/C, weight sweeps on the original layout, turning comparisons, and paired tests of the original and one-way layouts.
- Recorded steady, balanced-burst, and local-line order-wave experiments. These runs use a variant stored in the experiment directory. Follow its documented build provenance and entry point when reproducing them.
- In the A/B/C study, A uses enhanced routing and time windows, B adds a reservation-occupancy cost, and C also adds entry headway on a selected track. Identify that baseline when citing the results.

[Order-wave experiments](../../experiments/order_wave_20261126/README.md)

## 2026-11-11 · Battery model and DQN experiment records

- Stage records describe per-vehicle energy, berth charging, and energy accounting for empty travel, loaded travel, service, and waiting.
- Archived experiments that substitute DQN at the A* routing entry point, including checkpoints and paired comparisons. Identify the model variant, frozen weights, fleet size, seeds, and scenario when reporting DQN results.

[Battery model](cpp-api-reference.md) · [DQN interfaces](experimental-interfaces.md)
