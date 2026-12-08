# Predictive Road Maintenance & Asset Management

用 **SUMO + TraCI + SQLite** 模拟高速公路网在重载交通下的**累积损伤**，并让数据库本身承担三件事：
**扣血（触发器）**、**预测（窗口函数 + 回归）**、**派工（优先级 + 预算约束）**。

[![ci](https://github.com/Bread2233/predictive-road-maintenance/actions/workflows/ci.yml/badge.svg)](https://github.com/Bread2233/predictive-road-maintenance/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![tests](https://img.shields.io/badge/tests-182%20passed-brightgreen)
![license](https://img.shields.io/badge/license-MIT-green)

> 一句话：决策逻辑写在 SQL 里，Python 只做编排。所以"为什么修这条路"永远可查询、可审计、可复算。

**结果速览**（4 臂 × 10 seed，同需求、同预算、同路网，只改排序/触发逻辑）

- 网络可用率 **79.3% → 87.9%**（不养护 → 均匀预防）；换车公里加权口径 **77.0% → 86.5%**
- 周期 LCC **$90.1k → $64.7k /(km·年)**，降 **28%**：局方花 1 元少欠 2 元续建债
- **"按流量排序"没有额外收益**：A3 − A2 = −0.40 pp；换车公里口径 −0.46 pp（10/10 个 seed 同号）
- **事后修 = 不修**：A1 与 A0 逐 seed 差 ≤ 123 元（钱只是从"负债"栏搬到"台账"栏）

![看板概览](docs/images/dashboard-overview.jpg)

## 先看结果（不用装 SUMO）

| 想看什么 | 打开 |
|---|---|
| 四臂主对比（可用率 / 失效 / LCC / 6 张图 / 结论） | [`docs/reports/comparison.html`](docs/reports/comparison.html) · [在线预览](https://bread2233.github.io/predictive-road-maintenance/reports/comparison.html) |
| 车公里加权口径复查（换度量会不会翻盘） | [`docs/reports/vkt-uptime.md`](docs/reports/vkt-uptime.md) |
| 资源梯度（预算与产能同乘 ×0.5/×1/×2） | [`docs/reports/gradient.html`](docs/reports/gradient.html) · [在线预览](https://bread2233.github.io/predictive-road-maintenance/reports/gradient.html) |
| 一页结论（三层读法、敏感性、局限） | [`docs/results.md`](docs/results.md) |
| 项目主页（GitHub Pages） | <https://bread2233.github.io/predictive-road-maintenance/> |

两个 HTML 都是单文件、零依赖，下载后双击可看（生成方式见
[`docs/reports/README.md`](docs/reports/README.md)）。上面的截图来自交互看板
`roadpms-dashboard`（可选依赖 `.[dashboard]`，见 [ADR-0020](docs/adr/0020-dashboard.md)）。

## 为什么值得看

1. **累积损伤由数据库承担**：每次卡车过边只 `INSERT passage_event`，
   扣血、分级、失效事件全在 `trg_passage_damage` 里完成。Python 不碰 `edge_health`。
2. **预测是一条 SQL**：最近 k 个健康快照做最小二乘回归，直接给出
   `steps_to_failure`。没有模型服务，评审可以手算复核。
3. **四臂对照实验**：零养护 / 反应式 / 均匀预防 / 优先级预防，同 seed、同预算，
   只改排序逻辑。结论拆得开：养护值不值、预防值不值、按流量排序值不值。

## 规模口径（题目给定，见 `docs/requirements.md`）

| 维度 | 目标值 | 落在哪个配置键 |
|---|---|---|
| 路网总长 | 50 km | `scenario.network.target_length_km` |
| 桥隧资产 | 20 个 | `scenario.assets.count` |
| 累计过边 | 10,000 次（**不是** 10,000 辆车） | `scenario.simulation.target_edge_passes` |
| 仿真窗口 | 43,200 s（12 h 加速窗口） | `scenario.simulation.duration_s` |
| 评估指标 | 网络可用率 %、健康方差、全寿命成本 | `docs/adr/0001`、`0006` |

## 四臂对比设计（ADR-0008）

| 臂 | `trigger` | `selection` | 预算 | 回答什么问题 |
|---|---|---|---|---|
| `do_nothing` | `never` | `none` | 0 | 不作为的代价是多少 |
| `reactive` | `on_failure` | `lowest_health_first` | 1× | 现状养护模式 |
| `uniform` | `preventive` | `lowest_health_first` | 1× | 只做预防、不看流量 |
| `priority_preventive` | `preventive` | `expected_loss` | 1× | 本文主张 |

四臂**没有代码分支**：差异全部来自 `config/strategies/*.yaml` 的三个字段，
排序仍在 `database/sql/scheduler.sql`。`do_nothing` 依然执行限速与封道，
它回答的是"完全不养护会怎样"，不是"不管安全会怎样"。

### LCC 口径（ADR-0006 / ADR-0017）

```
周期 LCC = 局方成本 + 用户成本 + 期末续建负债
期末续建负债 = Σ(health = 0 的边长度 × rebuild 单价)
年化 = 周期 LCC × CRF(5%, 20 年)  →  $/(km·年)
```

只累加 `cost_ledger` 会让 `do_nothing` 看起来最省（局方成本 = 0）——它只是把
15.6 条边的重建账单留在了窗口之外。计入负债后（10 seed 均值）：**A0 $90.1k、
A1 $90.1k（反应式是零和）、A2 $64.7k、A3 $65.6k /(km·年)**。报告见
`docs/adr/0017-lcc-annualization.md`。

完整结果（三层结论 + 资源梯度 + 预测负结果 + 局限）见 **[`docs/results.md`](docs/results.md)**。

## 架构

```
config/*.yaml ──┐
                ▼
        ┌───────────────┐   TraCI 边订阅差分    ┌──────────────────────────────┐
        │ scenario  M1  │──────────────────────▶│ simulation  M2               │
        │ 50km 环线+辅路│                       │ step ─▶ passage_event 批量插入│
        │ 20 桥/隧资产  │◀──────────────────────│ TraCI 状态 ◀─ actuator 状态机 │
        └───────────────┘   net.xml / rou.xml  └──────────────┬───────────────┘
                                                               │ 唯一事实来源
        ┌──────────────────────────────────────────────────────▼───────────────┐
        │ database  M3 (SQLite, WAL)                                           │
        │  passage_event ──触发器──▶ edge_health ──▶ failure_event              │
        │  views: v_edge_risk / v_top5_at_risk / v_maintenance_candidates        │
        └───────▲──────────────────────────────────────────▲───────────────────┘
                │ 每步查 Top5                              │ 每窗口派工
        ┌───────┴────────┐                       ┌─────────┴──────────────┐
        │ analytics  M5  │                       │ maintenance  M4        │
        │ uptime/variance│                       │ 优先级 + 预算贪心      │
        │ LCCA + 报告    │                       │ work_order / cost_ledger│
        └────────────────┘                       └────────────────────────┘
                │                                          │
        ┌───────▼──────────┐                    ┌──────────▼─────────┐
        │ dashboard  M6    │                    │ experiments  M7    │
        │ Streamlit 只读   │                    │ 四臂/梯度跑批      │
        └──────────────────┘                    └────────────────────┘
```

## 快速开始

```powershell
# 0) 环境（SUMO 1.26 已在 PATH，SUMO_HOME 已设置）
python -m pip install -e ".[dev]"

# 1) 自检：不启动 SUMO，只打印将要生成的场景
roadpms-build --dry-run

# 2) 校准损伤系数（改车队/需求后必须重跑；漂移即返回非零）
roadpms-calibrate

# 3) 跑一次完整仿真（12 h 加速窗口，约 30 s；自动建库 + 迁移）
roadpms-sim --strategy priority_preventive

# 4) 测试
python -m pytest -q

# 5) 四臂对比（P2 之后才有数据；零养护为基线）
roadpms-compare --runs-dir outputs/runs --reference do_nothing

# 6) 一页报告：单次运行明细 / 四臂对比页（含内联 SVG 图，零依赖）
roadpms-report outputs/runs/uniform_s42/run.db
roadpms-report --compare --runs-dir outputs/runs --out outputs/comparison.html

# 7) 资源梯度：预算与施工队同乘 ×0.5/×1/×2（单扫预算曲线是平的，见 R-5）
roadpms-gradient --seeds 42 43 44 45 46 47 48 49 50 51 --scales 0.5 1 2 `
  --summary outputs/gradient_summary.md --html outputs/gradient.html

# 8) 换口径复查：车公里加权可用率（ADR-0021，不需要 SUMO，约 20 s）
roadpms-vkt --runs-dir outputs/runs --markdown docs/reports/vkt-uptime.md

# 9) 交互看板（可选依赖；只读，不改任何事实）
python -m pip install -e ".[dashboard]"
roadpms-dashboard --check          # 不装 streamlit 也能跑，验证数据层可读
roadpms-dashboard                  # http://localhost:8501
```

`roadpms-report --compare` 生成的是一页 HTML：策略汇总表 + 逐 seed 明细 +
6 张内联 SVG（可用率、失效次数、LCC 构成、年化单位成本、两条时间曲线）+
数据驱动的一页结论 + 预测的负结果 + 局限。不需要 matplotlib，双击就能看
（ADR-0018）。

> 若控制台脚本不在 PATH（Windows 用户级安装常见），等价写法：
> `python -m roadpms.cli.build_scenario --dry-run`、`python -m roadpms.cli.calibrate`、
> `python -m roadpms.cli.run_sim --strategy priority_preventive`、
> `python -m roadpms.cli.forecast <run.db>`、`python -m roadpms.cli.report <run.db>`。

## 目录结构

```
config/                       可调参数（唯一数字来源，文档只引用键名）
  strategies/                 四臂：do_nothing / reactive / uniform / priority_preventive
src/roadpms/
  common/                     配置加载 / 路径 / 日志 / 枚举
  cli/                       10 个命令行入口（含 roadpms-dashboard / roadpms-vkt）
  scenario/    M1             路网、资产、需求、伤害系数校准
  simulation/  M2             TraCI 主循环、边订阅、损伤模型、失效执行器
  database/    M3             schema.sql、连接、DAO、SQL 查询库
  maintenance/ M4             调度器、工单执行、成本模型
  analytics/   M5             KPI、LCCA、四臂对比、绘图、报告
  dashboard/   M6             Streamlit 看板（可选依赖）
  experiments/ M7             四臂 × 多 seed 跑批
scripts/                      Windows 便捷脚本（等价于 roadpms-*，见 scripts/README.md）
docs/adr/                     正式架构决策记录（交付物）
.agent/                       工程过程记录（见下节）
```

## 当前状态与路线图

- [x] **P0** 骨架：配置、schema、触发器、视图、CLI、50 个测试
- [x] **P0.1** 四臂实验设计：`do_nothing` 基线 + 对比算术 + ADR-0008
- [x] **P1a** 50 km 路网（100 条边，单点封闭可绕行）
- [x] **P1b** 需求（670 车次 / 10,000 过边 / 2.02× 流量差异）
- [x] **P1c** 伤害系数校准（15/20 资产会失效，1.6 次上限）
- [x] **P2** TraCI 主循环（10,000 次过边一行不差，15 次失效，28 s）
- [x] **P3** 失效执行器（限速 / 封道；动态绕行经实验否决，ADR-0015）
- [x] **P4** 预测命中率实验（1,000 步视野下不如看健康度，ADR-0016）
- [x] **P7a** LCC 年化（周期 LCC + 期末续建负债，ADR-0017）
- [x] **P5** 图表 + HTML 报告（零依赖内联 SVG + 数据驱动结论，ADR-0018）
- [x] **P6** Streamlit 看板（只读 / 分层 / AppTest 冒烟，ADR-0020）
- [x] **P7b** 资源梯度（预算与产能同缩放，ADR-0019）

逐阶段进度见 `.agent/STATE.md`。

## 工程过程记录

`.agent/` 与 `docs/adr/` 记录了这个项目**怎么被做出来**的：当前状态、未决假设、
每条决策的复议条件、以及被推翻过的想法。代码只说明"是什么"，这两处说明"为什么"。

- `docs/adr/` — 21 份正式决策记录（可用率口径、损伤模型、预测方法、调度目标、
  路网拓扑、LCCA 边界、第三方许可、实验设计、路网细化、需求设计、校准口径、
  仿真主循环、执行语义、排序目标、重路由否决、预测复议、LCC 年化、报告层、
  资源梯度、看板、车公里加权可用率）
- `.agent/` — 工作记忆（STATE / DECISIONS / OPEN / WORKLOG / COLDSTART）

> 如果这个仓库被用于课程提交，按 `SUBMISSION_CHECKLIST.md` 删除 `.agent/`；
> 作为公开项目则保留，它是工程过程的一部分。

## 许可

MIT，见 `LICENSE`。借用/参考的开源项目清单与许可注意事项见 `docs/adr/0007`。
