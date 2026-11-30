# Simulation and Experiment Integration Guide

[English index](index.md) · [简体中文](../zh-CN/simulation-integration.md)

This guide connects the current C++ simulator to experimental analysis tools. The division of responsibility follows openTCS's scheduling, execution, and feedback model. This project runs through `pv_agv` and hands off results through local CSV files and process exit status.

## Data flow and group responsibilities

| Group | Input or result | Integration check |
| --- | --- | --- |
| 1 · Architecture | Output contract, interface version, and fault handoff | Agree on node and track IDs, time units, and field semantics |
| 2 · Map and tasks | Map version and fleet and workload parameters | Validate the layout and check that opposing directions share a physical track |
| 3 · Algorithms | Dispatch, routing, and node and track reservations | Estimate congestion from reservations and commit feasible routes and access times |
| 4 · Simulation and testing | Simulation clock, events, actual occupancy intervals, and summaries | Hold the layout, fleet size, batch count, speed, seed, window, and strategy constant and vary the parameter under test |
| 5 · Integration | Build settings, raw outputs, and evidence index | Rerun cases, capture the version, commands, and outputs, and log sign-off |

A `track` identifies a physical road segment. The two directions of a bidirectional road can share a track. The planner supplies reservation occupancy, and analysis reads executed traffic intervals. Use the example below to check both types of records.

## Build and run

From the project root, use PowerShell 7 with CMake, Ninja, and a C++17 toolchain. The commands use a separate build directory. The run writes its logs to the system temporary directory and prints its location. Build the current sources so the executable uses the current option handling.

```powershell
cmake -S . -B build-docs -G Ninja -DCMAKE_BUILD_TYPE=Release
if ($LASTEXITCODE -ne 0) { throw "Configure failed" }
cmake --build build-docs
if ($LASTEXITCODE -ne 0) { throw "Build failed" }
```

This paired smoke test fixes the fleet at six vehicles, the workload at three batches, the speed at 0.8 m/s, the seed at 42, and the routing mode at `full`. It varies the congestion weight between 0 and 0.75 and uses a 30-second reservation-occupancy window in both runs. After checking that each workload completed, the script checks every executed interval for overlap on its physical track.

```powershell
# Run from the project root in PowerShell 7.
$exe = (Resolve-Path .\build-docs\pv_agv.exe).Path
$map = (Resolve-Path .\layout_three_lines.txt).Path
$run = Join-Path ([IO.Path]::GetTempPath()) ("agv-pair-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $run | Out-Null

$check = & $exe $map check
if ($LASTEXITCODE -ne 0 -or $check -notcontains "counterexamples 0") { throw "Layout check failed" }
$check | Set-Content -Encoding utf8 (Join-Path $run "layout-check.txt")

$results = foreach ($weight in "0", "0.75") {
    $trace = Join-Path $run "trace-$weight.csv"
    $traffic = Join-Path $run "traffic-$weight.csv"
    $curve = Join-Path $run "curve-$weight.csv"
    $summary = & $exe $map full 6 3 0.8 42 "--congestion-weight=$weight" "--congestion-window=30" "--trace=$trace" "--traffic-csv=$traffic" "--curve=$curve"
    if ($LASTEXITCODE -ne 0) { throw "Simulation failed at weight $weight" }
    $summary | Set-Content -Encoding utf8 (Join-Path $run "summary-$weight.csv")

    $events = @(Import-Csv -LiteralPath $trace | Where-Object event -eq "run_end")
    if ($events.Count -ne 1 -or $events[0].note -ne "complete=1") { throw "Run did not complete at weight $weight" }
    $rows = @(Import-Csv -LiteralPath $traffic)
    if ($rows.Count -eq 0) { throw "Missing traffic intervals at weight $weight" }

    foreach ($track in ($rows | Group-Object track)) {
        $previousEnd = 0.0
        foreach ($row in ($track.Group | Sort-Object { [double]$_.begin_s })) {
            $begin = [double]$row.begin_s
            $end = [double]$row.end_s
            if ($begin + 0.000002 -lt $previousEnd -or $end -le $begin -or [double]$row.wait_s -lt 0) {
                throw "Invalid interval on track $($track.Name), weight $weight"
            }
            $previousEnd = [Math]::Max($previousEnd, $end)
        }
    }

    [pscustomobject]@{
        Weight = $weight
        ScenarioSeed = 42
        TrafficRows = $rows.Count
        TotalRecordedPreEntryWaitSeconds = [Math]::Round(($rows | Measure-Object -Property wait_s -Sum).Sum, 6)
    }
}
$results | Format-Table -AutoSize
Write-Output $run
```

Both settings were verified locally using the executable built with GNU 14.2.0. Each run completed three batches, produced 2,494 traffic intervals, and passed the physical-track overlap check. Both runs recorded 165.25 seconds of total pre-entry waiting.

## Interpret the results

- A `run_end` event with `note=complete=1` confirms completion for this smoke test. Exit code 0 also covers a valid run that reaches its observation horizon, so check the event when every batch must finish.
- `traffic-*.csv` contains `track,begin_s,end_s,wait_s`. Times are in seconds and executed intervals are half-open, `[begin_s,end_s)`. Consecutive intervals can share an endpoint. The example allows two microseconds for rounding in six-decimal CSV timestamps.
- `wait_s` is time before track entry after subtracting known service, turning, and clearance time. This table contains no vehicle identifier or reason code and supports aggregation by physical track. The curve's cumulative waiting time is a separate metric. Use the event trace's `event`, `vehicle`, and `batch` fields for task correlation. Traffic intervals alone cannot identify a vehicle's exact state.
- This smoke test verifies configuration, execution, workload completion, and interval exclusivity. Both weights may produce identical results. To assess congestion performance, use a workload that creates queues, cover multiple fleet sizes and paired seeds, and compare throughput, waiting, and movement. Report horizon-censored runs separately and verify physical track identity before comparing equal numeric IDs across map revisions.

## Rerun and record

Run `cmake -E chdir build-docs ctest --output-on-failure` for regression checks. Preserve the compiler version, source snapshot identifier, map file or hash, full run parameters, and raw logs. Separate observed simulation results from extrapolations about a real facility. For batch-level comparisons, select comparable configurations from the [order-wave experiment](../../experiments/order_wave_20261126/README.md).

Related documents: [CLI reference](stable-cli-reference.md) · [Vehicle adapter integration](vehicle-adapter-integration.md)
