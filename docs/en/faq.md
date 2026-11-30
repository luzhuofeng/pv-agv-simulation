# Frequently Asked Questions

[Documentation index](index.md) · [简体中文](../zh-CN/faq.md)

## 1. How do I diagnose an `unknown option` error?

Confirm which executable ran and which source it was built from. Historical experimental directories contain binaries from different builds. Rebuild the current source in a separate directory, run `ctest`, and invoke the binary without arguments for its usage summary. See the [command-line reference](stable-cli-reference.md) for valid combinations of congestion, turning, DQN, and replanning options.

## 2. Can I use a map for experiments if `check` exits successfully?

`check` prints connectivity and shared resource diagnostics. Inspect any `ERROR` lines, `counterexamples`, `unreachable_forward`, `unreachable_backward`, and `weak_components`. Verify parking slots and machine berths against scenario expectations. Editing a layout can change node and track IDs. Use the same layout version and `grid` export for track metering and traffic data.

## 3. Why can an exit code of 0 accompany `complete=0`?

A fixed-window run can terminate normally when it reaches `--horizon`. Keep unfinished batches in the report. Here, `makespan_s` is the stopping time. To compare shift production, fix the observation window and report finished batches. To compare time to completion, first verify that both arms have `complete=1`.

## 4. If baseline and congestion outputs match, did the congestion weight work?

A short integration scenario may have too few reservations to change route choices. Verify that both arms use `full`, the current binary accepts the options, and the vehicle count and seed match. Run a paired higher-load case with a shared bottleneck and a viable alternative path, then compare completed output, entry waiting, and detour cost on the same map. Arm A in the existing A/B/C study is the original `full` policy, which includes time windows and turn preference.

## 5. Why do total waiting, track waiting, and event logs differ?

The outputs cover different scopes. Summary `waiting_s` aggregates waits across trips. Traffic CSV `wait_s` reports the wait before a track traversal after subtracting known service, turning, and clearance intervals. The event trace focuses on business events. State the waiting definition, the aggregation unit, and how the observation window truncates the data.

## 6. Why are there many refusals, charges, or replan attempts but few commits?

A refusal records an infeasible candidate trip. Check `refusal_pickup`, `refusal_delivery`, `refusal_return`, `refusal_energy`, and battery screening columns, then use `--dump` to locate accumulated tasks. A replacement trip must satisfy scheduling, exclusivity, and energy constraints. Read the `rolling_replan` diagnostics on standard error. To verify a low-battery yield, pair the `replan_commit` and `replan_yield` entries and reproduce the verified case in the integration guide. [simulation integration guide](simulation-integration.md)

## 7. Does zero reservation conflicts prove freedom from deadlocks?

The conflict count reports the exclusivity checks for a single run. Stalls and cycles in the wait-for relation are distinct diagnostics. Limit claims to the tested maps, settings, seeds, observation windows, and run count. For example, say that no overlapping reservations or stalls were observed in those runs.

## 8. How can I view an animation, use CBS, or connect an external system?

The project supplies a layout PNG, event and traffic logs, sampled curve CSVs, and a standalone small-map CBS example. The production simulator uses a local CLI and continuous-time reservations. Use the exported logs to build visualizations. Consult the developer and integration documentation for the status of external services, device protocols, and continuous-time CBS for the production workflow.
