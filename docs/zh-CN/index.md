# 光伏车间 AGV 仿真文档

[English edition](../en/index.md) · [语言入口](../README.md)

本项目模拟光伏电池片车间的多 AGV 取送任务、交通预约与生产过程。文档对应 2026-11-27 的 C++17 仿真工程快照。参考 openTCS 的文档分区，运行手册与接口按本项目实现编写。默认交互入口是命令行，程序通过 CSV 导出执行记录。真实车辆接入内容为设计参考。

## 用户资源

| 文档 | 适合用来做什么 |
| --- | --- |
| [用户手册](user-guide.md) | 构建项目、检查地图、运行一轮仿真并读取结果。 |
| [仿真集成指南](simulation-integration.md) | 串起地图、指派、路由和时钟，复跑两档拥堵权重并检查预约与执行记录。 |
| [车辆适配器集成指南](vehicle-adapter-integration.md) | 查当前执行记录如何交接，以及未来 VDA 5050 1.1、2.0 车辆接入要验证什么。 |
| [常见问题](faq.md) | 排查地图、运行参数、未完工、拥堵权重和回放问题。 |

## 开发者资源

| 文档 | 适合用来做什么 |
| --- | --- |
| [开发者手册](developer-guide.md) | 了解架构与任务流转，定位源码入口、模块边界和测试。 |
| [C++ 基础接口参考](cpp-api-reference.md) | 查地图、任务、车辆、路径、预约、电量和模拟循环的数据语义。 |
| [组件扩展指南](extension-guide.md) | 在现有代码入口中接入或调整路由、指派和实验策略。 |
| [稳定命令行与输出参考](stable-cli-reference.md) | 查常用命令、配置、退出码及输出字段。 |
| [按需让行实验](../../experiments/deadlock/README.md) | 复跑方案 C，核查空闲车驶离与订单恢复。 |
| [实验性接口参考](experimental-interfaces.md) | 查 DQN、周期性重规划、低电量返程优先和独立 CBS 小图算例。 |

## 发行与协作

| 文档 | 主要内容 |
| --- | --- |
| [更新日志](changelog.md) | 有证据可追溯的实现进展和复跑注意事项。 |
| [贡献者与职责](contributors.md) | 五组职责和提交方式。 |

## 建议阅读顺序

1. **第一次运行**先读 [用户手册](user-guide.md)，跑一次地图检查和小场景。
2. **准备跨组联调**先读 [仿真集成指南](simulation-integration.md)，再用 [C++ 基础接口参考](cpp-api-reference.md) 核对数据。
3. **修改策略或解释结果**查看 [组件扩展指南](extension-guide.md) 和 [实验性接口参考](experimental-interfaces.md)，复跑同输入对照并保留日志。

复跑配置见[订单波次实验](../../experiments/order_wave_20261126/README.md)。各组提交和审阅代码见[协作指南](../../CONTRIBUTING.md)。文档分类参考 [openTCS 用户手册](https://opentcs.org/docs/7/users-guide.html#_environmental_entities)。
