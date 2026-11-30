# Vehicle Adapter Integration Guide

[English index](index.md) · [简体中文](../zh-CN/vehicle-adapter-integration.md)

The current `pv_agv` executable simulates vehicles locally and hands off results through CSV files and process exit status. Current build targets provide no MQTT transport, VDA 5050 driver, openTCS vehicle adapter, or HTTP service. This guide describes the available offline log interface and a proposal for a future physical-vehicle adapter.

## Available simulation log interface

Run the [simulation and experiment integration example](simulation-integration.md) and consume the following files after the process exits. Record the command, seed, and map identifier for each run to correlate outputs.

| Existing output | How to integrate |
| --- | --- |
| `--trace=FILE` | Read `event`, `vehicle`, `batch`, and `time`. Events cover dispatch, pickup, delivery, return, charging, and run completion. A vehicle number is a run-local index. |
| `--traffic-csv=FILE` | Read `track,begin_s,end_s,wait_s` for execution and waiting analysis by physical track. The table contains no vehicle or task ID and cannot be joined row by row to a vehicle's state. |
| `--curve=FILE` | Use sample times to inspect completed batches, deliveries, and cumulative movement or waiting. |
| Standard output and exit status | Read the summary per run. Exit code 0 includes valid observation-horizon termination. For full completion, also verify `complete=1` in the `run_end` event. |

CSV times are simulation seconds. Keep them separate from wall-clock timestamps in vehicle messages. For an offline consumer, retain raw logs and use a mapping table to associate run-local vehicle indices, map node IDs, and physical track IDs with display identifiers. See the [CLI reference](stable-cli-reference.md) and [simulation integration guide](simulation-integration.md) for current output fields.

## Proposed physical-vehicle integration using VDA 5050 1.1 or 2.0

This section is a **proposal**. After choosing a device and profile, implement a separate adapter against the selected vehicle and specification. The two openTCS 7.5.0 guides provide examples of fleet-controller-side configuration and message boundaries.

| Area | 1.1 reference | 2.0 reference |
| --- | --- | --- |
| Transport | JSON over MQTT | JSON over MQTT |
| Default openTCS vehicle topic prefix | `<interfaceName>/v1/<manufacturer>/<serialNumber>` | `<interfaceName>/v2/<manufacturer>/<serialNumber>` |
| Commands and feedback | Publish `order` and `instantActions`. Receive `state` and `connection`. Use `visualization` for display. | Same main topics, with `factsheet` for capability information. |
| Items to verify | Manufacturer, serial number, map node and edge mappings, and supported load and charge actions | Verify the same items and reconcile reported capabilities with map, speed, and action configuration. |

Validate payloads, ordering, and vehicle capabilities separately for each version. The prefixes shown are generated defaults in openTCS. A deployment may configure a custom prefix. [openTCS 1.1 guide](https://opentcs.org/docs/7/vda5050-1.1.html) · [openTCS 2.0 guide](https://opentcs.org/docs/7/vda5050-2.0.html)

## Recommended adapter boundary

1. **Outbound.** Receive committed route segments from scheduling and map them to device nodes and edges. Include version, order, update, and device identifiers. Scheduling continues to own movement permission.
2. **Inbound.** Preserve device identity, message type, source time, and receive time. Extract order and update identifiers, position, action outcomes, faults, connection state, and battery level when available. Resolve the device coordinate or node to a particular map revision and record its units.
3. **Deduplication and sequencing.** Recognize duplicates using device identity, message type, and the identifiers defined for the selected profile. Use order and update versions to identify stale reports. After reconnection, reconcile the device's current order and last confirmed position. Retain unconfirmed occupancy and report exceptions when connection or state is missing.
4. **Execution acknowledgement.** Mark actions complete after valid position or action feedback. Release reservations according to confirmed vehicle progress and the scheduling rules. Record protocol errors, unmappable positions, stale reports, and execution failures separately.

Suggested logical fields include device ID, map revision, event ID, source and receive times, order version, node and track, action, and status. These are internal adapter fields. Validate their mapping against the selected wire protocol.

## Staged verification

| Stage | What to verify | Evidence |
| --- | --- | --- |
| Offline simulator | Rerun fixed settings and verify completion and track exclusivity. | Simulation CSVs and exit status |
| Message fixtures | Test valid, duplicate, stale, and incomplete messages for the chosen profile and check error handling. | Message fixtures, validation results, and mapping table |
| Mock device | Test a single order, position updates, load completion, and reconnect, then run two vehicles across a shared track. | Ordering of commands, feedback, reservations, and logs |
| Physical-vehicle integration | Check the vehicle, map, actions, and fault handling on a controlled route, then progress to multiple vehicles. | Agreed test cases and acceptance records |

Physical-vehicle stages require an implemented adapter, hardware, and site validation. The current runnable evidence comes from offline simulation.

Related documents: [Simulation integration](simulation-integration.md) · [C++ API reference](cpp-api-reference.md)
