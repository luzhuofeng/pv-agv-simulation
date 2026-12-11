# 光伏车间 AGV 仿真

本项目用 C++17 模拟光伏车间内多辆自动导引车（AGV）的搬运、任务指派和充电，用于比较路网布局与调度算法。默认从命令行运行，可导出任务事件、路段通行区间和产量曲线。

路由器先按节点和物理路段的预约寻找可通行的时间，再在 A* 中给预计拥堵的路段增加代价。拥堵估计使用预计通行时刻附近的预约占用比例。把权重设为 0 可以关闭这项代价，节点和路段的预约互斥继续生效。实验组可以据此控制地图、订单、种子与其他参数，只调整待比较的策略。更多细节见[路由扩展指南](docs/zh-CN/extension-guide.md)。

## 快速运行

安装 Git、CMake 3.16 或更新版本、支持 C++17 的编译器和 Ninja。Windows 使用 MSVC 时可在 Visual Studio Developer PowerShell 中运行。构建、CTest 和单次仿真只需要 C++ 工具链，批量实验使用 Python。

```sh
git clone https://github.com/luzhuofeng/pv-agv-simulation.git
cd pv-agv-simulation
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build
cmake -E chdir build ctest --output-on-failure
```

Windows PowerShell 从仓库根目录运行以下命令。Linux 将 `.\build\pv_agv.exe` 替换为 `./build/pv_agv`，地图路径写为 `./layout_three_lines.txt`。

```powershell
.\build\pv_agv.exe .\layout_three_lines.txt check
.\build\pv_agv.exe .\layout_three_lines.txt full 6 3 0.8 42 --congestion-weight=0 --congestion-window=30 --trace=build/baseline-trace.csv --traffic-csv=build/baseline-traffic.csv
.\build\pv_agv.exe .\layout_three_lines.txt full 6 3 0.8 42 --congestion-weight=0.75 --congestion-window=30 --trace=build/penalty-trace.csv --traffic-csv=build/penalty-traffic.csv
```

两次运行都使用三产线地图、6 辆车、3 批产品、0.8 米/秒和种子 42。汇总中先核对是否完工、实际完工批数和预约冲突，再比较完成时间和等待。小场景用于检查功能和输出，评估策略收益请用多个车数、相同负载和成对种子。参数和字段见[命令行与输出参考](docs/zh-CN/stable-cli-reference.md)。

## 源码与实验

| 入口 | 用途 |
| --- | --- |
| [main.cpp](main.cpp) · [production.hpp](production.hpp) | 运行参数、任务生成、车辆指派、仿真时钟与输出 |
| [routing.hpp](routing.hpp) | A* 搜索、预约表、拥堵和转向代价 |
| [layout.hpp](layout.hpp) · [三产线地图](layout_three_lines.txt) | 文本地图解析、拓扑图和物理路段 |
| [battery.hpp](battery.hpp) | 车辆能耗、剩余电量和充电配置 |
| [dqn_route.hpp](dqn_route.hpp) · [cbs_small_map.cpp](cbs_small_map.cpp) | 实验性 DQN 路由和独立 CBS 小图算例 |
| [路网布局对照](experiments/layout_b_20261126/README.md) | 调整两条内部连接道方向的地图和复跑说明 |
| [按需让行实验](experiments/deadlock/README.md) | C 方案的触发条件、命令行和占位恢复核验。 |
| [订单波次实验](experiments/order_wave_20261126/README.md) | 独立产线订单队列、三类放单场景和复跑说明 |

## 手册与协作

- 第一次运行或排错，读[用户手册](docs/zh-CN/user-guide.md)和[常见问题](docs/zh-CN/faq.md)。
- 修改地图、指派、路由或输出，读[开发者手册](docs/zh-CN/developer-guide.md)和[仿真集成指南](docs/zh-CN/simulation-integration.md)。
- 按五组分工开发，从 `main` 建短期分支，测试后用 Pull Request 提交，由仓库负责人审批后合入。组内分工、代码入口和跨组审阅见[协作指南](CONTRIBUTING.md)。
- [中文文档目录](docs/zh-CN/index.md) · [English documentation](docs/en/index.md)

