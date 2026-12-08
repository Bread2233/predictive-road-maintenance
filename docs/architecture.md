# 架构

## 分层

```
config/*.yaml  ──▶  common (配置/路径/日志/枚举)
                        │
     ┌──────────────────┴───────────────────────────────────────┐
     │  scenario (M1)     simulation (M2)      database (M3)    │
     │  路网/资产/需求     TraCI 主循环          schema/DAO/SQL   │
     │  伤害系数校准       损伤 → 执行器          触发器 + 视图    │
     └────────┬───────────────┬────────────────────┬────────────┘
              │               │                    │
              ▼               ▼                    ▼
        data/network     outputs/<run>/run.db   maintenance (M4)
        data/demand                             analytics  (M5)
                                                dashboard  (M6)
```

**依赖方向**：M1 → M2 → M3 ← M4 → M5；M6 只读 M3。
`common` 不依赖任何业务模块；M3 不 import M2（数据库不知道 SUMO 存在）。

## 一次仿真的数据流（每一步）

| 步 | 动作 | 写入 | 说明 |
|---|---|---|---|
| 1 | `traci.simulationStep()` | — | 唯一推进时间的入口 |
| 2 | 边订阅差分 | — | 得到本步新进入的 `(veh_id, edge_id)` |
| 3 | 计算 `damage_delta` | `passage_event` | 批量 `executemany`，一步一次提交 |
| 4 | 触发器扣血/分级/记失效 | `edge_health`, `failure_event` | Python **不做** UPDATE |
| 5 | 执行器下发 TraCI 动作 | `failure_event` (warn/speed_limit/reopen) | 限速、封道、重路由 |
| 6 | 快照 | `edge_health_history` | 每 `snapshot_interval_s` |
| 7 | KPI | `kpi_timeseries` | 每 `kpi_interval_s` |
| 8 | 调度 | `work_order`, `maintenance_budget` | 每 `scheduler.interval_steps` |
| 9 | 收尾 | `sim_run.finished_at/notes` + `manifest.json` | 运行目录自证：config_hash / seed / 资源 / 结果 |

顺序即语义：**先扣血、再执行、后快照**。若颠倒，快照会记录尚未生效的失效状态，
预测的"剩余步数"会系统性偏乐观。

## 模块职责边界

| 模块 | 负责 | **不**负责 |
|---|---|---|
| `scenario` | 生成 `.net.xml` / `.rou.xml` / `assets.csv`；反解 damage scale | 不启动 SUMO |
| `simulation` | TraCI 交互、过边检测、动作下发 | 不决定"该修哪条路" |
| `database` | schema、触发器、视图、SQL 查询 | 不做单位换算、不持有业务阈值 |
| `maintenance` | 处治选择、预算贪心、工单生命周期 | 不直接读写 TraCI |
| `analytics` | KPI、LCCA、图表、报告 | 不修改业务数据 |
| `dashboard` | 只读展示（单次运行 + 四臂对比） | 不写库、不重算指标、不做决策 |

## 不变量

1. 健康度只能由 `passage_event` 触发器修改（除"修复完成"外）。
2. 阈值与权重来自 `sim_param`（运行时由 config 灌入），SQL 里不出现魔数。
3. 一次运行一个 DB 文件，`run_id` 冗余在表里以支持后续合并分析。
4. 任何封道动作必须保证该边至少留 1 条车道，除非执行"全封"分支。

## 关键决策索引

| ADR | 主题 |
|---|---|
| [0001](adr/0001-uptime-definition.md) | 网络可用率与健康方差的口径 |
| [0002](adr/0002-damage-model.md) | 损伤模型（ESAL 四次方 + 校准） |
| [0003](adr/0003-forecast-method.md) | 预测方法（SQL 线性外推 vs ML） |
| [0004](adr/0004-scheduler-objective.md) | 调度目标（收益/成本 vs 加权打分） |
| [0005](adr/0005-network-topology.md) | 路网拓扑（为什么必须有辅路） |
| [0006](adr/0006-lcca-boundary.md) | LCCA 边界与折现 |
| [0007](adr/0007-third-party-reuse.md) | 第三方代码/数据引用与许可 |
| [0008](adr/0008-experiment-design.md) | 对比实验设计（四臂，零养护为基线） |
| [0009](adr/0009-network-refinement.md) | 路网细化（单向环线 + 每节点联络线） |
| [0010](adr/0010-demand-design.md) | 需求设计（短环制造流量热点） |
| [0011](adr/0011-calibration.md) | 损伤系数校准口径（加速时间尺度） |
| [0012](adr/0012-simulation-loop.md) | 仿真主循环（订阅差分 / 事务边界） |
| [0013](adr/0013-maintenance-execution.md) | 养护执行语义（三态工单 / 动员 / 产能） |
| [0014](adr/0014-priority-objective.md) | 排序目标（`expected_loss`）与流量排序的局限 |
| [0015](adr/0015-rerouting-scale.md) | 动态重路由否决（正反馈与过边口径） |
| [0016](adr/0016-forecast-revisited.md) | 预测的负结果（1,000 步视野不如看健康度） |
| [0017](adr/0017-lcc-annualization.md) | LCC 年化（周期 LCC = 台账 + 期末续建负债） |
| [0018](adr/0018-report-layer.md) | 报告层（零依赖内联 SVG + 数据驱动结论） |
| [0019](adr/0019-resource-gradient.md) | 资源梯度（预算与产能同缩放） |
| [0020](adr/0020-dashboard.md) | 看板（只读 / 分层 / 可测试） |
| [0021](adr/0021-traffic-weighted-uptime.md) | 车公里加权可用率（复议口径：换度量也不翻盘） |
