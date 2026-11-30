# 开发者指南

[中文目录](index.md) · [English](../en/developer-guide.md)

本指南面向维护 C++ 仿真、算法与实验接口的开发者。源码和配套测试是当前可运行行为的依据。项目使用 C++17 和 CMake，采用单进程仿真运行模式。

## 构建与验证

在项目根目录执行以下 PowerShell 命令。已有其他生成器的构建目录应使用原生成器，或另选新目录。

```powershell
cmake -S . -B build-docs -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-docs
cmake -E chdir build-docs ctest --output-on-failure
.\build-docs\pv_agv.exe .\layout_three_lines.txt check
```

Ninja 是此处使用的生成器。安装了其他生成器时可以选择对应构建方式。地图检查输出包含有向边、物理路段、反例及弱连通分量。仿真命令和输出见 [CLI 参考](stable-cli-reference.md)。

## 组件与控制流

| 组件 | 职责 | 阅读入口 |
| --- | --- | --- |
| 路网 | 读取合成车间布局，建立有向邻接表、共享物理路段编号和接驳点。 | [layout.hpp](../../layout.hpp) |
| 生产模型 | 按工艺、库存和接驳预约生成候选任务，校验物料守恒。 | [production.hpp](../../production.hpp) |
| 路由与预约 | 按节点和路段安全区间计算有时序的路径。路网双向边可共用一条物理路段。 | [routing.hpp](../../routing.hpp) |
| 指派与运行 | 筛选车辆，试算取货、送货、返位，提交有效行程。推进仿真时钟并写出日志。 | [main.cpp](../../main.cpp) |
| 能耗 | 核算空载、载货、装卸和等待的能耗，维护返位充电。 | [battery.hpp](../../battery.hpp) |
| 实验算法 | DQN 替代单车路径求解。CBS 提供单位时间的小图多车对照。 | [dqn_route.hpp](../../dqn_route.hpp) · [cbs_small_map.hpp](../../cbs_small_map.hpp) |

一次派单从 `Production::candidates(now)` 得到尚可执行的任务，再用候选车的可达性、可用状态和能量预算筛选行程。一个完整行程由三个路径段组成。只有各段均可行且整程通过能源和交通检查时，指派侧才提交车辆、物料与交通预约。仿真运行推进至下一派单、取送、返位、充电、机台完工或其他启用的事件，按时序处理生产与车辆状态。

## 接口所有权

第一组负责发布字段、单位和失败处理规范。第二组交地图及场景版本。第三组维护路线及通行预约，拥堵估计从同一预约表派生。第四组维护仿真时间推进，从执行结果输出任务事件与交通区间。第五组保存运行入口、参数、地图及结果的版本对应关系。运行样例见[仿真集成指南](simulation-integration.md)，职责和提交流程见[协作指南](../../CONTRIBUTING.md)。

## 修改与回归

改变路由评分时，先保留预约互斥检查，再比较同地图、同任务和同随机种子的对照。改变地图布局时，同时验证任务点可达性、双向窄道资源编号与停车位隔离。改变执行时序时，优先检查物料守恒、仿真时钟前进、已承诺路径前缀和电池保留电量。CTest 包含地图、拥堵策略、DQN 组件、CBS、充电、返程接单及滚动重规划验证。按相应测试的验收范围报告结果。

参见 [C++ 接口参考](cpp-api-reference.md)、[扩展指南](extension-guide.md) 和 [实验接口](experimental-interfaces.md)。
