# C++ base interface reference

[English index](index.md) · [简体中文](../zh-CN/cpp-api-reference.md)

Use this reference to connect C++ modules within the same source revision. Compile against the referenced headers. Internal types evolve with the source.

## Layout, path, and time

| Symbol | Meaning and constraints |
| --- | --- |
| `loadLayout(const std::string& path, double speed) -> Layout` | Reads the project layout text file. Speed must be finite and positive in m/s. An unreadable file or invalid record raises an exception. See [layout.hpp](../../layout.hpp). |
| `Layout` | Owns the `Graph`, `machines`, `raw`, `finished`, `tracks`, and `parking`. Fleet size cannot exceed the number of parking points. |
| `Graph` / `Edge` | `adj[u]` contains outgoing directed edges and `xy[u]` contains coordinates. Edge fields are destination node `to`, travel duration `seconds`, and physical resource `track`. The current loader uses one-metre grid edges and a uniform vehicle speed. |
| `Path` / `Leg` | A `Path` is a sequence of `Leg` entries. Each entry holds the node, arrival and departure times, `incomingTrack`, and `turnSeconds`. A newly planned path starts with incoming track -1. |

Node occupancy uses the half-open interval `[arrival, departure)`. Edge occupancy uses `[previous departure, next arrival)`. Reservations and execution logs use simulation seconds unless noted otherwise. Keep node and track IDs tied to the layout revision. [routing.hpp](../../routing.hpp)

## Traffic state and routing

```cpp
std::optional<Path> plan(
    const Graph& graph, const Reservations& reservations,
    int start, int goal, double now, double ready, double service,
    bool enhanced, int ignoreOwner = -1,
    const TrafficPolicy& traffic = {}, double earliestEntry = 0.0,
    const TurnPolicy& turns = {}, int initialPrevious = -1,
    SearchStats* stats = nullptr);
```

| Parameter | Caller contract |
| --- | --- |
| `graph, reservations, start, goal` | The graph and reservation table must match. Start and goal are node IDs. Reservations are indexed by node and physical track. |
| `now, ready, service` | Route start, earliest service time at the goal, and service duration in seconds. Service duration must be nonnegative. |
| `enhanced` | Enables enhanced search and its policies. Physical turn duration requires enhanced mode and valid coordinates. |
| `ignoreOwner` | Filters bookings by owner ID for coordinated replacement trials. The default is -1. Use nonnegative owner IDs for reservations that participate in normal exclusivity checks. The caller protects current and executed bookings. |
| `traffic, earliestEntry` | Congestion scoring and optional entry headway. Pass the earliest next legal entry time for the metered track. |
| `turns, initialPrevious, stats` | Turn duration and heuristic settings, the start node's predecessor (-1 if unknown), and an optional statistics accumulator. |

A feasible query returns a `Path`. Infeasible searches and common invalid input conditions return an empty optional. Planning does not commit bookings. `Reservations::add(path, owner)` inserts the full path. `release(owner, fromTime)` removes the owner's bookings whose start is at or after that time, and `addSuffix(path, owner, fromTime)` writes only intervals that start at or after the boundary. Validate replacements on a staged copy before committing and protect occupancy that crosses the boundary. [routing.hpp](../../routing.hpp)

## Tasks, dispatch, and energy

| Symbol | Result |
| --- | --- |
| `Production::candidates(now)` | Returns candidate tasks. `Task.from/to` are machine indices or the warehouse marker. `pickup/delivery` are routing nodes. `ready/accept` are service-ready times. Dispatch and tardiness statistics use `deadline`. |
| `Production::reserve(t)` | Reserves production resources after a feasible trip is found. Execute `pickup(t, now)` and `deliver(t)` once at the scheduled times. Duplicate batches or inconsistent booking state cause logic errors. |
| `BatteryModel::energy(empty, loaded, service, wait)` | Receives four durations in simulation seconds and converts their phase-specific energy use to Wh. `planned(..., begin, end)` accounts for part of a path using its milestones. |
| `Simulation::run()` | Advances and verifies system state, then emits a CSV summary. The entry point converts exceptions to nonzero exit codes. See the [CLI reference](stable-cli-reference.md) for the run-success conditions. |

See [production.hpp](../../production.hpp), [battery.hpp](../../battery.hpp), and [main.cpp](../../main.cpp) for definitions. The [experimental interfaces](experimental-interfaces.md) page covers DQN and CBS.
