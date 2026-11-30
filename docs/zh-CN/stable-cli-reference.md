# 常规命令行与输出参考

[文档目录](index.md) · [English](../en/stable-cli-reference.md)

本页记录当前源码中已用于常规联调的命令行和文件输出。兼容性范围以本项目源代码快照与测试为准。批处理脚本直接运行可执行文件，读取标准输出和可选日志。

## 1. 命令形式与模式

```text
pv_agv LAYOUT check
pv_agv LAYOUT grid
pv_agv LAYOUT {b|a|assign|full} VEHICLES BATCHES SPEED SEED [MAX_TRIP_SECONDS] [--option=value ...]
```

Windows 可执行文件名为 `pv_agv.exe`。位置参数依次为文本地图、模式、车辆数、成品批次数、车速（米/秒）和随机种子。车辆数至少为 1 且不得超过地图车位数，成品批次数可为 1–5000，车速有限且为正。种子用于停车位随机分配，也用于 DQN 相关流程的随机过程。可选的 `MAX_TRIP_SECONDS` 为单次取货、送货、返位任务的时间上限，默认无此上限。

| 模式 | 行为 |
| --- | --- |
| `check` | 检查地图，文本输出节点、物理路段、机台、车位和连通性诊断。 |
| `grid` | 以 CSV 导出地图栅格及四方向邻接关系、物理路段编号与通行时间。 |
| `b` | 简化的生产供料基线与基础时间窗规划。 |
| `a` | 启用生产保护规则，使用基础指派和基础时间窗规划。 |
| `assign` | 使用在线期限优先等指派规则，保留基础时间窗规划。 |
| `full` | 使用在线指派和增强规划，支持额外拥堵与转向设置。 |

`check` 和 `grid` 使用 0.8 米/秒加载地图。仿真运行使用位置参数的车速。基础规划仍执行时间窗资源互斥。

## 2. 常用参数

| 选项 | 含义与默认值 |
| --- | --- |
| `--horizon=S` | 仿真观察上限，默认 43,200 秒。 |
| `--stall=S`、`--quiet=S` | 停摆和长时间无进展诊断阈值，默认 1,500 和 3,600 秒。停摆还取决于车辆任务和充电状态。 |
| `--sample=S` | 曲线采样间隔，默认 1,800 秒。 |
| `--trace=FILE` | 写入任务、车辆、充电和重规划事件。 |
| `--traffic-csv=FILE` | 写入执行后的物理路段区间与进入前等待。 |
| `--curve=FILE` | 写入累计产出、行驶时间、等待时间与在途车辆数。 |
| `--dump=FILE` | 写入诊断和仿真结束时的任务积压。 |
| `--chain` | 允许车辆在交付完成时尝试从当前接驳点接新任务，默认关闭。 |
| `--congestion-weight=W`、`--congestion-window=S` | 非负拥堵权重和正的预约占用估计窗口，默认 0 和 30 秒。正权重要求 `full` A*。 |
| `--entry-track=ID`、`--entry-headway=S` | 对一个有效物理路段限制最小进入间隔。两项一起设置，并使用 `full` A*，关闭 `--chain`。 |
| `--turn-90-s=S`、`--turn-heuristic`、`--turn-stats` | 设置正的 90 度转向耗时、启用转向启发项、打印规划与转向诊断。启发项依赖转向耗时。需要 `full` A* 并关闭 `--chain`。 |
| `--battery-wh=WH` | 单车电池容量。默认 0，关闭逐车电量模型。 |
| `--empty-w=W`、`--loaded-w=W`、`--service-w=W`、`--wait-w=W`、`--charge-w=W` | 对应空载、载货、装卸、等待和充电的功率，默认 250、350、120、60 和 500 W。 |
| `--battery-reserve=R`、`--battery-charge-at=R` | 剩余电量安全下限和返位充电阈值，默认 0.15 和 0.30。要求 `0 ≤ reserve < charge_at < 1`。 |
| `--replan-interval=S` | 周期重规划间隔，至少 0.1 仿真秒，省略时关闭。要求 `full` A*。 |
| `--charge-traffic-priority` | 启用低电量返程车的未来预约优先。需要启用逐车电量模型与周期重规划。 |
| `--dqn=WEIGHTS`、`--dqn-traffic-weight=W` | 加载 DQN 权重，正的拥堵引导权重要求加载已有权重。属于实验路由入口。 |
| `--dqn-train=NEW_WEIGHTS`、`--dqn-variant=improved\|vanilla` | 训练实验入口。输出路径须为新文件，训练变体默认 `improved`，训练入口与加载权重互斥。 |

详细策略限制和经过验证的运行样例见[用户手册](user-guide.md)与[仿真集成指南](simulation-integration.md)。CLI 解析与校验以 [`main.cpp`](../../main.cpp) 为准。

## 3. 退出状态

| 退出码 | 含义 |
| --- | --- |
| 0 | 仿真无预约冲突和停摆，并且已完工或到达观察时限。对于 `check` 和 `grid`，表示执行完成，地图诊断仍需读输出。 |
| 1 | 仿真未满足正常结束条件，例如检测到停摆或预约冲突。 |
| 2 | 用法、参数、读取、运行校验等异常。诊断写入标准错误。 |

是否全部完工应查看汇总 CSV 的 `complete` 与 `unfinished_batches`，或 `run_end` 的 `note`。

## 4. CSV 和诊断格式

标准仿真在标准输出产生一条**无表头**汇总记录。当前字段顺序见下列定义。 `makespan_s` 记录停止时的模拟时间，截尾实验应先查看完工标志。

```text
mode,cars,batches,speed,seed,complete,makespan_s,finished,throughput_batches_h,diffusion_starved_s,diffusion_blocked_s,diffusion_both_s,moving_s,waiting_s,tardiness_s,route_refusals,stalls,reservation_conflicts,deliveries,tray_returns,empty_moving_s,unfinished_batches,pending_tasks,refusal_pickup,refusal_delivery,refusal_return,refusal_energy,deadlock_events,idle_stalls,refused_stalls,quiet_events,unassigned_rounds,t10_s,t90_s,steady_throughput_batches_h,busy_at_end,chained_trips,chain_refusals,charge_starts,charge_completions,charging_time_s,charging_at_end,final_wh_min,final_wh_sum,battery_prescreen_refusals,battery_plan_refusals
```

受选项控制的输出文件包含表头。

```text
trace:   time,vehicle,event,kind,from,to,batch,note
traffic: track,begin_s,end_s,wait_s
curve:   time_s,finished,deliveries,diffusion_finished,moving_s,waiting_s,empty_moving_s,diffusion_starved_s,diffusion_blocked_s,busy_vehicles
grid:    x,y,node,kind,machine,stage,line,north,east,south,west,north_track,east_track,south_track,west_track,north_seconds,east_seconds,south_seconds,west_seconds
```

- `trace` 中的时间为仿真秒；`batch` 为批次标识。使用 `event` 区分派单、取货、交付、返位、充电、重规划和结束。
- `traffic` 中 `track` 的编号依赖地图版本，`[begin_s, end_s)` 为实际执行区间，`wait_s` 为扣除模型已知装卸、转向和间隔后的入段前等待。
- 启用重规划时，标准错误额外包含 `rolling_replan` 及其试算、提交、优先和让行计数。转向统计和 DQN 诊断也写入标准错误，不是汇总 CSV 的附加列。

汇总表头来源于 [`run_experiments.py`](../../run_experiments.py)，格网导出来源于 [`dqn_grid.hpp`](../../dqn_grid.hpp)。
