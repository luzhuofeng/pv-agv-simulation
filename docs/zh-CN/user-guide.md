# 用户手册

[文档目录](index.md) · [English](../en/user-guide.md)

光伏 AGV 仿真器在合成光伏电池片车间中运行生产、搬运与充电，用于比较多车调度策略。以下操作从工程目录执行，路径以 Windows PowerShell 为例。已有预编译程序可能对应旧代码，首次使用建议从当前源码构建。

## 1. 构建和检查

准备 CMake 3.16 或更高版本、支持 C++17 的编译器，以及命令示例使用的 Ninja。单次运行和 CTest 无需 Python。Linux 下可使用相同 CMake 命令，将可执行文件路径写作 `./build-docs/pv_agv`，并使用对应 shell 的变量和重定向语法。

```powershell
cmake -S . -B build-docs -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-docs
cmake -E chdir build-docs ctest --output-on-failure
$sim = (Resolve-Path .\build-docs\pv_agv.exe).Path
```

逐条执行命令，出现非零退出码时先查看诊断。直接运行 `& $sim` 会打印用法并返回 2。完整参数见[命令行参考](stable-cli-reference.md)。

## 2. 选择与检查地图

| 地图 | 适用场景 |
| --- | --- |
| [`layout.txt`](../../layout.txt) | 单产线回归和基础功能验证。 |
| [`layout_three_lines.txt`](../../layout_three_lines.txt) | 三产线正式场景。包含原料与成品接口、机台接驳点和独立停车位。 |
| [实验改图](../../experiments/layout_b_20261126/layout_parallel_oneway.txt) | 改图配对实验使用的单向替代方案。仅比较策略时，两组应使用同一张图。 |

```powershell
& $sim .\layout_three_lines.txt check
& $sim .\layout_three_lines.txt grid > three-lines-grid.csv
```

查看 `check` 中的车位、机台、节点与物理路段数量，以及 `counterexamples`、双向可达性检查和 `weak_components`。三产线示例有 401 个节点、412 个物理路段、45 台机台和 64 个车位。路段方向由文本地图中的 `ROW`、`COL` 等声明决定，双向通行的同一物理路段共用一个资源编号。若自行改图，同时复检接驳点前后可达性。

### 地图中的对象

| 对象 | 文本声明 | 作用 |
| --- | --- | --- |
| 道路与交叉点 | `ROW y x1 x2 EAST`、`COL x y1 y2 BOTH` | 声明生成相邻坐标间的有向边，交叉点由共享坐标连接。当前一格为 1 米。 |
| 接驳支路 | `SPUR x y1 y2` | 在纵向相邻点间增加双向边，常用于接驳或停车。 |
| 机台 | `MACHINE stage in_x in_y out_x out_y seconds capacity [line [initial_trays]]` | 关联工序、进出料节点、加工时长和容量。省略产线与初始料盘时分别为 0 和 2。 |
| 原料与成品接口 | `RAW x y`、`FINISHED x y` | 标识搬运流程的起点和成品交付点，每张图各一个。 |
| 停车位 | `PARK x y` | 车辆的起始与返位节点。启用电池模型时在停车位执行充电。 |

路段和节点编号由解析器生成。跨地图比较时，先以坐标和连接关系确认物理身份。语法详情见[地图解析器](../../layout.hpp)。

## 3. 跑一次固定场景

```powershell
$out = New-Item -ItemType Directory -Force (Join-Path (Get-Location) 'doc-run')
& $sim .\layout_three_lines.txt full 6 3 0.8 42 "--trace=$($out.FullName)/trace.csv" "--traffic-csv=$($out.FullName)/traffic.csv" "--curve=$($out.FullName)/curve.csv"
```

依次传入地图、模式、车辆数、成品批次数、车速（米/秒）和种子。这个样例选择 6 辆车、3 批和种子 42。输出的 `complete` 与跟踪事件 `run_end` 中的 `complete=1` 表示全部批次完成。在班次实验中，可加 `--horizon=28800` 停在 8 小时，即使有未完成批次也可能得到退出码 0。

## 4. 比较拥堵、转向与充电返程

保持地图、车数、批数、车速、种子和其他选项一致，只改变待比较的策略。例如在同一个 `full` 模式下比较无拥堵惩罚与权重 0.75。

```powershell
& $sim .\layout_three_lines.txt full 6 3 0.8 42 --congestion-weight=0
& $sim .\layout_three_lines.txt full 6 3 0.8 42 --congestion-weight=0.75 --congestion-window=30
& $sim .\layout_three_lines.txt full 6 3 0.8 42 --turn-90-s=2 --turn-heuristic --turn-stats
```

短场景主要验证入口和记录链路，拥堵收益要用较高负载的配对试验评估。`--turn-stats` 写出规划调用次数、搜索展开、规划耗时和实际转向统计，适用不启用 `--chain` 的 `full` A*。

下例同时启用 40 Wh 电池、周期性重规划和低电量返程优先。对照运行可仅去掉最后的优先开关，保持其他参数相同。

```powershell
& $sim .\layout_three_lines.txt full 24 40 0.8 17 --congestion-weight=3 --replan-interval=12 --battery-wh=40 --battery-charge-at=0.45 --charge-traffic-priority "--trace=$($out.FullName)/priority-trace.csv"
Import-Csv -LiteralPath "$($out.FullName)/priority-trace.csv" | Where-Object event -in 'replan_commit','replan_yield','run_end'
```

周期重规划会保护已经承诺的路径前缀和当前占用。只有满足能量、时间和互斥约束的候选路线才提交。低电量优先应用于返程场景。小图 CBS 示例可单独运行 `& .\build-docs\cbs_small_map.exe`。

## 5. 读取输出并视图核对

| 输出 | 看什么 |
| --- | --- |
| 标准输出 | 一条无表头的汇总 CSV。先看是否完工、实际完工批数，再比较行驶、等待、拖期和预约冲突。 |
| `trace.csv` | 按仿真时刻查看派单、取货、交付、充电、重规划和结束事件。 |
| `traffic.csv` | 按 `track` 复核半开通行区间 `[begin_s, end_s)`，并统计入段前等待。 |
| `curve.csv` | 查看采样时刻的累计产出、行驶与等待，以及在途车辆数。短场景可用 `--sample=60` 将采样步长设为 60 秒。 |
| `--dump=FILE` | 保留停摆诊断与结束时任务积压。 |

轨迹和曲线 CSV 可供外部工具绘制或分析。复现实验时保存地图、完整命令、构建版本和各项输出。 [订单波次实验](../../experiments/order_wave_20261126/README.md) · [仿真集成指南](simulation-integration.md)
