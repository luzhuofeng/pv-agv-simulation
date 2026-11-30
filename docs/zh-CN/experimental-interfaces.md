# 实验接口参考

[中文目录](index.md) · [English](../en/experimental-interfaces.md)

本页对应发行文档中的预览接口分类，介绍当前工程中的可选策略与小图对照入口。实验选项的结果应与地图、车队规模、种子和模型权重一起记录。

## 周期性在途重规划

`--replan-interval=S` 启用仿真时钟驱动的重新规划，`S` 为有限值且至少 0.1 秒。需要 `full` A* 模式。DQN 推理和训练不能与之组合。程序保护车辆到下一可调整到达点的已承诺路径，在预约表副本上规划后缀，并检查能耗、行程时限和入口间隔。普通重规划需提前至少一个里程碑，其余里程碑不得推迟。验证通过后才更新预约与路线。当前入口在周期到达时读取预约状态。

`--charge-traffic-priority` 还要求启用 `--battery-wh`。完成卸货且实际剩余电量达到或低于充电阈值的返程车优先试算。必要时可与一辆普通返程车重排仍可调整的未来预约。两个候选返程都可行才一起提交。该让行机制针对已经进入返程阶段的车辆。

```powershell
.\build-docs\pv_agv.exe .\layout_three_lines.txt full 24 40 0.8 17 --replan-interval=12 --congestion-weight=3 --battery-wh=40 --battery-charge-at=0.45 --charge-traffic-priority --trace=rolling-priority-trace.csv
```

查看标准错误中的 `rolling_replan`。`attempts` 是尝试次数，`commits` 是被更新的车辆路线数，`priority_attempts` 和 `priority_commits` 是优先车相应次数，`priority_yields` 是成对让行次数。跟踪文件的 `replan_commit` 与 `replan_yield` 可按时刻核对。可复跑例子见[用户手册](user-guide.md)。

## DQN 路由

| 选项 | 用法 |
| --- | --- |
| `--dqn=FILE` | 载入已有权重，替换路径求解入口。相同的生产、任务和预约流程继续执行。 |
| `--dqn-train=FILE` | 训练并尝试写入新权重路径。与 `--dqn` 互斥。已有文件会被拒绝，有优化器更新且冲突检查通过时才写入。 |
| `--dqn-variant=improved\|vanilla` | 只用于训练。默认 `improved`。 |
| `--dqn-traffic-weight=W` | 可选拥堵排序权重，默认 0。正值要求 `--dqn`。 |

DQN 使用已有图、预约和能量预算输出可选路径，失败交给指派层处理。正值 A* 拥堵权重、入口限流、转向实验和在途重规划均不能与 DQN 组合。启用 DQN 后，标准错误包含调用、失败、预算失败、训练样本、更新和损失计数。请用冻结权重、地图和场景复跑，核对日志与合法性。

```powershell
.\build-docs\pv_agv.exe .\layout_three_lines.txt full 6 3 0.8 42 --dqn=experiments/v3/improved.weights
```

该冒烟测试完成 3 批，标准错误记录 63 次 DQN 路由调用、0 次失败。它验证权重能载入并通过调度入口运行。

## 经典离散时间 CBS

`cbs_small_map` 是单独的 CMake 与 CTest 目标。运行以下命令检查小图的路口冲突、对向边交换和到站持续占用。

```powershell
.\build-docs\cbs_small_map.exe
cmake -E chdir build-docs ctest -R cbs_small_map --output-on-failure
```

头文件中的 `pv::cbs::solve(graph, agents, horizon, expansionLimit)` 接收离散有向图及固定的起终点。在单位时间步模型中，移动和等待各消耗一步，目标是最小化所有车辆的最终到达步数之和。状态区分 `Solved`、`NoSolutionWithinHorizon` 和 `ExpansionLimit`。生产仿真入口仍使用连续时间预约，CBS 小图用于协调机制对照。 [CBS 求解器](../../cbs_small_map.hpp) · [验证入口](../../cbs_small_map.cpp)
