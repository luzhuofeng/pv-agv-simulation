# 订单波次实验

这个实验用三种放单方式测试同一套三产线地图。每种方式都有 180 批订单，每条产线分到 60 批。仿真为每条产线保留独立的订单队列，订单达到放单时间后才进入本产线的派单流程。

| 场景 | 放单方式 |
| --- | --- |
| `steady` | 每隔 120 秒给每条产线各发 1 批 |
| `balanced` | 每隔 1200 秒放单 30 批，三条产线各分 10 批 |
| `localized` | 每隔 1200 秒给一条产线发 30 批，六波按顺序轮换产线 |

正式矩阵共有 108 次运行。三个场景分别组合 12、30、48 辆车，系数 0、0.75、1.5、4 以及种子 449、563、677。固定速度 0.8 m/s、电池容量 600 Wh、观察期 4 小时和拥堵窗口 30 秒。

## 构建和运行

在仓库根目录执行。需要支持 C++17 的编译器、CMake 和 Python 3.9 或更新版本。

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release --target pv_agv_order_wave
python experiments/order_wave_20261126/run_independent.py --output build/wave-smoke --smoke
python experiments/order_wave_20261126/audit_traffic.py build/wave-smoke/runs.csv
```

使用 Visual Studio 等多配置生成器时，给运行器加上 `--binary build/Release/pv_agv_order_wave.exe`。快速检查运行平稳放单、12 辆、种子 449 下的系数 0 和 0.75。运行正式矩阵时省略 `--smoke`，把 `--output` 改为新的目录，例如 `build/wave-full`，再对该目录中的 `runs.csv` 运行审计。完整矩阵的路段和事件记录会占用较多磁盘空间。

## 读取结果

- `status.json` 记录计划数、实际收集数和运行错误。`config.json` 记录实验参数、输入和程序的 SHA-256。`runs.csv` 每行对应一次运行，附有路段通行记录和订单事件的相对路径。
- `audit_traffic.csv` 核对路段预约区间、停摆、预约冲突、死锁和订单是否在正确的产线、正确的时间进入。它也汇总道路等待、热点等待和通行次数。波后等待按路段进入时间归入每波放单后 300 秒的窗口。
- `audit_paired.csv` 在相同场景、车数和种子内对照系数 0。4 小时内的完工批数适用于全部配对，完工用时差仅统计双方都完成 180 批的配对。
- [历史配置与结果](reference/) 保存当时的运行索引、热点路段、配对汇总和组均值。历史索引中的路段、订单事件文件需要重跑生成。编译环境不同会产生不同的可执行文件哈希。

[实验程序](src_independent/) 保留当时的独立产线订单队列实现，用于复现实验。[放单文件](profiles/) 中每行给出批次号、放单时刻、产线和波次。日常算法修改的入口见[开发指南](../../docs/zh-CN/developer-guide.md)。
