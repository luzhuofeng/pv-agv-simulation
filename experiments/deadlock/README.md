# C 方案：按需让行

当待办订单暂时派不出去且有空闲车时，实验运行器会尝试给一辆空闲车安排独立的让行任务。候选等待点须有有向进出路径，占用后须保留服务点之间原有的可达关系。运行器先在临时预约表检验移动能否恢复至少一笔待办订单的可派性，随后按空驶距离、车号和等待点编号选择动作。同一时刻只执行一个让行动作。

## 构建与运行

从仓库根目录用 CMake 构建 `pv_deadlock_c`。它是统一取送格式的独立实验入口，生产仿真仍由 `pv_agv` 启动。

```powershell
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --target pv_deadlock_c
New-Item -ItemType Directory -Force results/baseline,results/yield | Out-Null
./build/pv_deadlock_c.exe inputs/case results/baseline 0 7200
./build/pv_deadlock_c.exe inputs/case results/yield 0 7200 c
python experiments/deadlock/verify_trace.py inputs/case results/yield
```

Linux 的可执行文件为 `./build/pv_deadlock_c`，多配置生成器可加 `--config Release` 并从对应的构建子目录运行。输入目录需提供 UTF-8 TSV，表头如下：

| 文件 | 列名 |
| --- | --- |
| `nodes.tsv` | `node, x_m, y_m, kind` |
| `edges.tsv` | `from_node, to_node, track, length_m, speed_m_s, block, door_s` |
| `orders.tsv` | `order, release_s, pickup, dropoff, load_s, unload_s` |
| `vehicles.tsv` | `vehicle, node` |

实际分隔符为制表符。节点编号从零连续编号。物理路段的两个方向按需写成两条记录，并共享同一个 `track`。等待点用 `parking` 或 `waiting` 标记。可用相同的输入和观察期比较权重 `0` 与 `0.75`。

## 如何核对让行

- `relocations.csv` 记录提交或拒绝、车辆、出发与到达点、到位时刻、空驶距离和恢复可派的订单编号。
- `tracks.csv` 中订单编号 `-1` 表示独立空载让行。结合 `orders.csv` 确认受阻订单后来实际获派并完成。
- 候选等待点不足或没有试算出可恢复订单的动作时，运行器保留当前预约。道路资源安全、订单是否全完和引擎是否判停分别查证。

## 验证结果

2026-12-11 的 B/C 批次共有 261 场，其中 C 方案 87 场。使用逐场原始轨迹核对节点、物理路段和互斥区占用，未发现重叠。

| 场景 | C 方案与基线的结果 |
| --- | --- |
| Demo-01 四车，14,400 仿真秒，12 场 | 基线平均 39.83/120 单，12 场停摆。C 的 12 场全部完成 120 单，330 次让行中有 324 条可核实订单随后获派并完工。 |
| 三产线原图 4、12、30、48、60 车，60 场 | 基线和 C 均全完，整批完工时间一致。60 车新种子组有 1 次让行恢复单笔订单。 |
| 三产线 60 车卸货集中压力，12 场 | C 未提交让行。两档完成量与基线一致，分别平均 480.00 和 318.67 单。 |
| 限制等待位的专项 | 无等待位和候选位会切断通路时，C 均拒绝挪车，并保留原安全占用。 |

已有结果支持 C 用于处理可通过挪车解除的空闲车占位。实际使用仍取决于能否找到合法等待点和可恢复的订单。完整的 261 场输入与执行日志保存在校企项目仿真归档。
