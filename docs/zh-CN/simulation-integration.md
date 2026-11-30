# 仿真与实验集成指南

[返回中文目录](index.md) · [English](../en/simulation-integration.md)

本指南用于联调现有 C++ 仿真器与实验分析工具。接口按 openTCS 调度、执行与反馈的职责划分组织，实际运行入口为本项目的 `pv_agv`。仿真输出以本地 CSV 与进程退出状态交接。

## 数据流和各组职责

| 小组 | 提供的输入或结果 | 联调检查 |
| --- | --- | --- |
| 第一组 · 架构 | 输出约定、接口版本和失败交接流程 | 确认节点和路段 ID、时间单位与字段含义 |
| 第二组 · 地图和任务 | 地图版本、车辆及任务场景参数 | 执行地图检查，验证双向道路共享物理路段 |
| 第三组 · 算法 | 指派、路由与节点/路段预约 | 以预约表计算拥堵，提交可行路径和通行时间 |
| 第四组 · 仿真与实验 | 仿真时钟、执行事件、通行区间和汇总 | 固定地图、车辆数、批次、车速、种子、时窗和策略，逐个变动待测参数 |
| 第五组 · 集成 | 构建配置、原始输出与证据索引 | 复跑试验，保存版本、命令与输出，并记录人工确认 |

地图中的 `track` 标识物理路段。同一地图上的双向边可以共享一个 `track`。规划侧提供预约占用，统计侧读取已执行的车辆通行区间。按下文样例检查两类记录。

## 构建和运行

在项目根目录，用 PowerShell 7 和已安装的 CMake、Ninja、C++17 工具链执行。代码块使用独立构建目录。实验生成的日志写入系统临时目录，命令末尾会打印该目录。先编译最新源码，确保实验对应现行参数实现。

```powershell
cmake -S . -B build-docs -G Ninja -DCMAKE_BUILD_TYPE=Release
if ($LASTEXITCODE -ne 0) { throw "Configure failed" }
cmake --build build-docs
if ($LASTEXITCODE -ne 0) { throw "Build failed" }
```

以下同种子样例固定 6 辆车、3 批、0.8 m/s、种子 42、`full` 路由，仅切换拥堵权重 0 与 0.75。两档都使用 30 秒预约占用窗口。样例在读到完整批次结果后，按物理路段逐条校验实际通行区间。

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

本机用 GNU 14.2.0 编译的可执行文件复核了两档参数。两轮各完成 3 批并输出 2,494 条通行区间，逐路段核验通过。两轮记录的路段进入前总等待量均为 165.25 秒。

## 怎样解释结果

- `run_end` 事件的 `note=complete=1` 是本样例要求的完工信号。退出码 0 也允许有效但达到观察时限的运行，因此整批完工应核对事件。
- `traffic-*.csv` 的字段为 `track,begin_s,end_s,wait_s`。所有时间单位为秒，物理路段上的执行区间按半开区间 `[begin_s,end_s)` 解释。两段首尾相接合法。样例采用 2 微秒容差处理 CSV 六位小数的舍入。
- `wait_s` 是进入路段前扣除已知服务、转向和净空时间后的等待量。该表没有车辆 ID 和等待原因，用于按物理路段聚合。曲线的累计等待是另一项指标。任务关联使用 `trace-*.csv` 的 `event`、`vehicle`、`batch` 等字段，不能从通行区间表倒推出某辆车的状态。
- 本小样例验证构建、运行、完成状态和区间互斥。两档结果可能相同。评价拥堵策略时，扩大到多个车队规模和配对种子，使用足以产生排队的场景，同时比较完工量、等待和移动量。时限截断的结果应单列。不同地图版本的数值 track ID 即使相同，也需要核实是否指同一物理路段。

## 复跑与记录

用 `cmake -E chdir build-docs ctest --output-on-failure` 检查现有回归项目。交接时保存编译器版本、源码快照标识、地图文件或哈希、全部参数及原始日志；报告中区分模型内实测与对真实车间的外推。批量实验可以从[订单波次实验](../../experiments/order_wave_20261126/README.md)选取互相可比的配置。

相关文档：[CLI 参考](stable-cli-reference.md) · [车辆适配器集成指南](vehicle-adapter-integration.md)
