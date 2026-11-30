# Routine Command-Line and Output Reference

[Documentation index](index.md) · [简体中文](../zh-CN/stable-cli-reference.md)

This page specifies the command line and file outputs used in routine integration runs of the current source. Compatibility is scoped to the project snapshot and tests. Batch scripts call the executable directly and consume standard output and optional log files.

## 1. Invocation and modes

```text
pv_agv LAYOUT check
pv_agv LAYOUT grid
pv_agv LAYOUT {b|a|assign|full} VEHICLES BATCHES SPEED SEED [MAX_TRIP_SECONDS] [--option=value ...]
```

The Windows binary is `pv_agv.exe`. Positional arguments specify the text layout, mode, vehicle count, requested finished batches, speed in meters per second, and random seed. Use at least one vehicle and stay within the layout's parking capacity, use 1–5000 batches, and supply a positive finite speed. The seed controls randomized parking assignment and random processes in DQN workflows. Optional `MAX_TRIP_SECONDS` caps the pickup, delivery, and return trip duration and is unlimited by default.

| Mode | Behavior |
| --- | --- |
| `check` | Inspect the layout. Print node, track, machine, and parking counts plus connectivity diagnostics. |
| `grid` | Export grid cells, four-way adjacency, physical track IDs, and travel times as CSV. |
| `b` | Simplified production feed baseline with basic time-window planning. |
| `a` | Production protection rules with basic dispatch and time-window planning. |
| `assign` | Online dispatch with deadline priority and related rules, using basic time-window planning. |
| `full` | Online dispatch with enhanced routing and optional congestion and turn settings. |

`check` and `grid` load the map at 0.8 m/s. Simulation runs use the supplied speed. Basic routing still applies time-window resource exclusivity.

## 2. Options

| Option | Meaning and default |
| --- | --- |
| `--horizon=S` | Observation limit. Defaults to 43,200 simulated seconds. |
| `--stall=S`, `--quiet=S` | Stall and prolonged inactivity diagnostic thresholds. Default to 1,500 and 3,600 seconds. Stall detection also considers active trips and charging. |
| `--sample=S` | Curve sampling interval. Defaults to 1,800 seconds. |
| `--trace=FILE` | Write task, vehicle, charge, and replan events. |
| `--traffic-csv=FILE` | Write executed physical track intervals and pre-entry waiting. |
| `--curve=FILE` | Write cumulative production, travel, waiting, and busy vehicle counts. |
| `--dump=FILE` | Write diagnostics and backlog at the end of the run. |
| `--chain` | Try assigning a new task from the current berth after delivery. Disabled by default. |
| `--congestion-weight=W`, `--congestion-window=S` | Nonnegative congestion weight and positive occupancy prediction window. Defaults are 0 and 30 seconds. Positive weight requires `full` A*. |
| `--entry-track=ID`, `--entry-headway=S` | Set the minimum entry gap for one valid physical track. Supply both, use `full` A*, and disable `--chain`. |
| `--turn-90-s=S`, `--turn-heuristic`, `--turn-stats` | Set a positive 90-degree turn duration, enable a turn heuristic, and print planner and executed-turn diagnostics. The heuristic requires the duration option. These settings require `full` A* with `--chain` disabled. |
| `--battery-wh=WH` | Per-vehicle battery capacity. Defaults to 0, which disables the individual battery model. |
| `--empty-w=W`, `--loaded-w=W`, `--service-w=W`, `--wait-w=W`, `--charge-w=W` | Power while unloaded, loaded, servicing, waiting, or charging. Defaults are 250, 350, 120, 60, and 500 W. |
| `--battery-reserve=R`, `--battery-charge-at=R` | Reserve fraction and at-parking charging threshold. Defaults are 0.15 and 0.30. Must satisfy `0 ≤ reserve < charge_at < 1`. |
| `--replan-interval=S` | Periodic replanning interval, at least 0.1 simulated seconds. Omit to disable. Requires `full` A*. |
| `--charge-traffic-priority` | Give low-battery return trips priority for future reservations. Requires individual batteries and periodic replanning. |
| `--dqn=WEIGHTS`, `--dqn-traffic-weight=W` | Load DQN weights. Positive congestion guidance weight requires loaded weights. This is an experimental routing entry point. |
| `--dqn-train=NEW_WEIGHTS`, `--dqn-variant=improved\|vanilla` | Experimental training. The output path must be new. The default variant is `improved`. Training and loading existing weights are mutually exclusive. |

See the [User Guide](user-guide.md) and [simulation integration guide](simulation-integration.md) for policy restrictions and validated commands. CLI parsing and validation are defined in [`main.cpp`](../../main.cpp).

## 3. Exit status

| Code | Meaning |
| --- | --- |
| 0 | The simulation has no reservation conflicts or stalls and either finished or reached its observation limit. For `check` and `grid`, execution finished. Inspect the text diagnostics to assess layout consistency. |
| 1 | The simulation failed its normal completion criteria, for example because it detected a stall or reservation conflict. |
| 2 | Usage, parameter, loading, or consistency exception. Diagnostics go to standard error. |

Check `complete` and `unfinished_batches` in the summary, or the `run_end` event's `note`, to determine whether all batches finished.

## 4. CSV formats and diagnostics

A simulation emits one **headerless** CSV record on standard output. The current field order is below. `makespan_s` stores simulated stopping time. Check completion before interpreting horizon-truncated runs.

```text
mode,cars,batches,speed,seed,complete,makespan_s,finished,throughput_batches_h,diffusion_starved_s,diffusion_blocked_s,diffusion_both_s,moving_s,waiting_s,tardiness_s,route_refusals,stalls,reservation_conflicts,deliveries,tray_returns,empty_moving_s,unfinished_batches,pending_tasks,refusal_pickup,refusal_delivery,refusal_return,refusal_energy,deadlock_events,idle_stalls,refused_stalls,quiet_events,unassigned_rounds,t10_s,t90_s,steady_throughput_batches_h,busy_at_end,chained_trips,chain_refusals,charge_starts,charge_completions,charging_time_s,charging_at_end,final_wh_min,final_wh_sum,battery_prescreen_refusals,battery_plan_refusals
```

The selected output files contain headers.

```text
trace:   time,vehicle,event,kind,from,to,batch,note
traffic: track,begin_s,end_s,wait_s
curve:   time_s,finished,deliveries,diffusion_finished,moving_s,waiting_s,empty_moving_s,diffusion_starved_s,diffusion_blocked_s,busy_vehicles
grid:    x,y,node,kind,machine,stage,line,north,east,south,west,north_track,east_track,south_track,west_track,north_seconds,east_seconds,south_seconds,west_seconds
```

- In `trace`, time is in simulated seconds and `batch` identifies the batch. Use `event` to distinguish dispatch, pickup, delivery, return, charge, replan, and run-end events.
- In `traffic`, `track` depends on the layout version. `[begin_s, end_s)` is the actual movement interval. `wait_s` is pre-entry waiting after subtracting known service, turning, and clearance intervals.
- With rolling replanning enabled, standard error also contains a `rolling_replan` summary with attempt, commit, priority, and yield counts. Turn statistics and DQN diagnostics also use standard error. They are separate from the summary CSV.

The summary header comes from [`run_experiments.py`](../../run_experiments.py). Grid export is defined in [`dqn_grid.hpp`](../../dqn_grid.hpp).
