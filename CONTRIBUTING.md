# 参与项目开发

五组成员共用一个仓库，都可以在工作分支上修改项目代码。分工用来确定联调和审查时该找谁。每项改动从 `main` 开短期分支，完成后提交 Pull Request（PR），由仓库负责人 @luzhuofeng 审核同意后合入 `main`。

## 按分工找到代码

| 小组 | 工作内容和入口 | 分支示例 |
| --- | --- | --- |
| 架构设计组 | 维护模块边界和数据接口，参考 `docs/zh-CN/developer-guide.md` 和 `docs/zh-CN/cpp-api-reference.md`，在 `main.cpp` 核对模块调用。 | `feature/arch-routing-interface` |
| 路网与场景组 | 维护 `layout.hpp`、`layout*.txt` 和地图网格 CSV。新增任务流可参考 `experiments/order_wave_20261126/profiles/`。 | `feature/layout-cross-aisle` |
| 核心路由与代价函数研发组、任务指派与重规划组 | 在 `routing.hpp` 查找拥堵代价与预约逻辑，在 `main.cpp` 查找任务指派与重规划。CBS 小图实现见 `cbs_small_map.cpp`。 | `feature/routing-congestion-cost`、`feature/dispatch-replan` |
| 仿真与对比实验组 | 在 `main.cpp` 和 `production.hpp` 查找仿真及生产逻辑。将新场景参数与对照脚本放在实验目录下，复用现有测试。 | `feature/sim-queue-metrics` |
| 集成与文档组 | 维护 `CMakeLists.txt`、测试、文档和合入流程，核对实验结果对应的地图、参数和代码版本。 | `docs/cli-congestion-setup` |

`main.cpp` 由多个组共同使用。改动接口、地图文件格式、命令行参数或输出字段时，在 PR 中写清影响范围，并请下游使用这些数据的组一起核对。

## 加入并提交代码

仓库负责人可在 GitHub 仓库的 **Settings → Collaborators → Add people** 中按用户名发邀请。成员接受后，可以推送自己的工作分支。 [GitHub 协作者邀请说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/repository-access-and-collaboration/inviting-collaborators-to-a-personal-repository)

首次克隆仓库。

```sh
git clone https://github.com/luzhuofeng/pv-agv-simulation.git
cd pv-agv-simulation
```

下面以改拥堵代价为例。先同步 `main` 并创建分支。

```sh
git switch main
git pull --ff-only
git switch -c feature/routing-congestion-cost
```

改完后在仓库根目录构建并运行测试。构建需要 CMake 和支持 C++17 的编译器。

```sh
cmake -S . -B build
cmake --build build --config Release
cd build
ctest -C Release --output-on-failure
cd ..
```

检查差异后，只暂存本次涉及的文件，再推送分支。

```sh
git status --short
git diff
git add routing.hpp
git diff --cached
git commit -m "feat: 调整路段拥堵代价"
git push -u origin feature/routing-congestion-cost
```

在 GitHub 上创建 PR，将目标分支选为 `main`。按模板写明改动目的、接口影响和验证结果，请相关小组核对，再由 @luzhuofeng 审核。尚未加入仓库的贡献者可以先 Fork，在自己账号的仓库推送分支，再向本仓库的 `main` 提交 PR，走同样的审核流程。 [GitHub 从 Fork 提交 PR 的说明](https://docs.github.com/en/pull-requests/how-tos/create-pull-requests/creating-a-pull-request-from-a-fork)

## 提交到 PR 的验证材料

- **改算法**时，给出同一地图、同一订单、同一车数和同一种子下的对照命令。只调整本次比较的参数，改拥堵代价时可以用拥堵系数 `0` 作为对照。
- **改地图或任务流**时，写清新增点位、路段方向或放单条件。对地图运行程序的 `check` 命令，并选一个小场景检查任务能够执行。
- **改统计或接口**时，给出受影响的字段、单位、输入样例和对旧配置的影响。
- **提交实验结果**时，附代码提交号、地图和任务文件、车辆数、随机种子、观察时长、运行命令及汇总指标。保留失败或未完工样本并标明状态。提交最小可复现的配置和汇总即可，批量轨迹可单独保存。
- 此仓库可公开浏览。提交前检查暂存内容，仅上传可公开的源码、文档和数据，避免纳入密钥、企业内部资料、编译产物和个人配置。

构建和命令细节见 [用户指南](docs/zh-CN/user-guide.md) 和 [命令行参数](docs/zh-CN/stable-cli-reference.md)。

`main` 的分支保护会要求代码负责人审批。审批后再推送新提交，需要重新审批。GitHub 禁止 PR 作者审批自己的 PR。如果仓库负责人也参与编写，可以由另一位成员复核并提交 PR，再由负责人审阅。
