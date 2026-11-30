# C++ 基础接口参考

[中文目录](index.md) · [English](../en/cpp-api-reference.md)

适用于同一源码版本中的 C++ 模块对接。请从相应头文件编译，内部结构随项目源码演进。

## 地图、路径与时间

| 符号 | 含义和约束 |
| --- | --- |
| `loadLayout(const std::string& path, double speed) -> Layout` | 读取项目布局文本。速度必须为有限正值，单位 m/s。打不开文件或输入记录无效时抛异常。解析结果见 [layout.hpp](../../layout.hpp)。 |
| `Layout` | 持有 `Graph`、`machines`、`raw`、`finished`、`tracks` 和 `parking`。车队数量不能超过停车点数。 |
| `Graph` / `Edge` | `adj[u]` 为起点 `u` 的有向边，`xy[u]` 是坐标。边的 `to` 是终点节点 ID，`seconds` 是通行秒数，`track` 是物理资源 ID。当前布局载入器使用 1 米网格边和统一车速。 |
| `Path` / `Leg` | `Path` 是按执行顺序排列的 `Leg` 列表。每项含节点、到达和离开时刻、来路资源号 `incomingTrack`、`turnSeconds`。新规划路径首项来路默认为 -1。 |

节点占用用半开区间 `[arrival, departure)`。边占用为 `[上一节点 departure, 本节点 arrival)`。预约或日志里的时间均以仿真秒为准，除非字段另有说明。保留同一文件版本的节点 ID 和路段 ID。 [routing.hpp](../../routing.hpp)

## 路况与路由

```cpp
std::optional<Path> plan(
    const Graph& graph, const Reservations& reservations,
    int start, int goal, double now, double ready, double service,
    bool enhanced, int ignoreOwner = -1,
    const TrafficPolicy& traffic = {}, double earliestEntry = 0.0,
    const TurnPolicy& turns = {}, int initialPrevious = -1,
    SearchStats* stats = nullptr);
```

| 参数 | 调用方约定 |
| --- | --- |
| `graph, reservations, start, goal` | 地图与预约必须对应。起终点是图中节点编号。预约按节点索引和物理轨道索引组织。 |
| `now, ready, service` | 本次规划起始时刻、目标允许开始服务的时刻与服务时长。服务时长必须为非负。 |
| `enhanced` | 启用增强搜索与相应策略。物理转向时长依赖增强模式和有效坐标。 |
| `ignoreOwner` | 按给定车主编号过滤预约，用于已协调的替换试算。默认 -1，参与正常互斥的预约请登记为非负车主编号。调用方负责保留当下和已执行的预约。 |
| `traffic, earliestEntry` | 拥堵窗口权重与可选入口间隔。对调速路段传递最早允许再次进入的时刻。 |
| `turns, initialPrevious, stats` | 转向时长及启发选项、起点的前驱节点（-1 表示未知）和可选搜索统计累加对象。 |

有可行解时返回 `Path`，无解或常见输入条件无效时返回空值。规划不提交预约。 `Reservations::add(path, owner)` 写入整段预约，`release(owner, fromTime)` 删除该车主开始时间大于等于边界的预约，`addSuffix(path, owner, fromTime)` 只写入同一边界后的区间。修改现有行程时应在预约表副本上验证并提交，用保留区间保护跨边界的当前占用。 [routing.hpp](../../routing.hpp)

## 任务、指派与能耗

| 符号 | 调用结果 |
| --- | --- |
| `Production::candidates(now)` | 返回任务候选列表。 `Task.from/to` 是生产端机台索引或仓库标记，`pickup/delivery` 才是路由节点。 `ready/accept` 为装卸就绪时刻，`deadline` 用于指派和拖期统计。 |
| `Production::reserve(t)` | 在行程可行后锁定生产侧资源。 `pickup(t, now)` 和 `deliver(t)` 应在调度时刻各执行一次。发现重复批次或预约状态矛盾时抛出逻辑错误。 |
| `BatteryModel::energy(empty, loaded, service, wait)` | 四项为仿真秒，按各阶段功率求和换算为 Wh。 `planned(..., begin, end)` 对路径和里程碑指定的时间段结算。 |
| `Simulation::run()` | 推进并检查全局状态。有明确的运行成功条件，结束时输出 CSV。异常由入口捕获并转为非零退出码，详见 [CLI 参考](stable-cli-reference.md)。 |

源码入口见 [production.hpp](../../production.hpp)、[battery.hpp](../../battery.hpp) 和 [main.cpp](../../main.cpp)。DQN 与 CBS 的调用边界见 [实验接口](experimental-interfaces.md)。
