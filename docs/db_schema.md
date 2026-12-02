# 数据库设计

一次运行一个 SQLite 文件：`outputs/runs/<run_id>/run.db`（WAL 模式）。
迁移：`python -m roadpms.database.migrate --db <path>`（幂等）。

## 表

| 表 | 作用 | 关键约束 |
|---|---|---|
| `schema_migrations` | 迁移账本 | 防重复执行 |
| `sim_param` | 运行期参数快照 | 触发器/视图从这里读阈值，SQL 无魔数 |
| `sim_run` | 运行元数据 | seed / config_hash / sumo_version 用于溯源 |
| `network_asset` | 资产登记（road/bridge/tunnel） | 20 个桥隧；`criticality`、`detour_km` |
| `edge_health` | **核心表**：健康度与运行态 | `health ∈ [0,100]`；`lanes` 冗余以便算 uptime |
| `passage_event` | 过车事实表（append-only） | `damage_delta >= 0`；FK → `edge_health` |
| `edge_health_history` | 健康度快照 | 预测的唯一输入 |
| `failure_event` | 失效/动作事件 | `close` 由触发器写，其余由执行器写 |
| `treatment_catalog` | 处治目录（patch/rehab/rebuild） | 供调度 SQL 算成本 |
| `work_order` | 工单 | `planned → active → done` |
| `maintenance_budget` | 预算窗口 | 与 `max_orders_per_window` 共同约束调度 |
| `edge_traffic_window` | 边流量窗口 | 调度排序与用户成本输入 |
| `cost_ledger` | 成本台账 | 局方/用户分离，LCCA 唯一输入 |
| `kpi_timeseries` | KPI 时间序列 | `(run_id, step)` 主键 |

## 视图

| 视图 | 用途 |
|---|---|
| `v_edge_risk` | 最近 10 个快照的斜率、车流下限与剩余寿命；含 `risk_kind`（fixed 窗口的"快速查看版"） |
| `v_top5_at_risk` | 无视野限制的 Top-5 |
| `v_maintenance_candidates` | 优先级打分（权重读 `sim_param`） |
| `v_network_uptime` | 每次运行的可用率/方差汇总 |
| `v_run_summary` | 单次运行一页摘要 |

> 正式的风险查询用 `sql/forecast.sql`（可传 `horizon_steps` / `k_samples` / `as_of_step`）。
> 视图没有参数，所以保留固定窗口版本；两者算法一致（斜率 + 车流下限，ADR-0016），
> 改动须同步（有测试兜底）。`risk_kind='failed'` 表示已经失效（health = 0），
> 必须出现在榜上——旧版把它们过滤掉，会报"暂无风险边"。

## 触发器

| 触发器 | 时机 | 行为 |
|---|---|---|
| `trg_passage_damage` | `passage_event` AFTER INSERT | 扣血、累计 ESAL/过车/卡车数、按阈值分级、归零时写一条 `close` |
| `trg_work_order_done_cost` | `work_order` status → done | 自动写 `cost_ledger`，避免 Python 双写重复计费 |

## 已知 SQLite 坑（踩过）

1. `INSERT ... SELECT ... ON CONFLICT` 会解析失败，必须在 SELECT 后加 `WHERE true`。
   （`repo.snapshot_health` 已处理，有测试 `test_snapshot_health_is_upsert` 兜底。）
2. SQLite 没有 `VAR/STDDEV`，方差写成 `E[x²] − E[x]²`，并 `MAX(0.0, ...)` 防浮点负值。
3. 触发器里不要依赖 `OLD.field` 判断"刚越过 0"，因为同一语句的 UPDATE 已经改了值；
   用 `failure_event` 的 `NOT EXISTS` 做幂等。

## 期末续建负债（LCC 的期末项）

`sql/backlog.sql` 返回 `failed_edges` / `rebuild_liability` / `asset_value` /
`remaining_asset_value` / `network_km`。`rebuild_liability` 是窗口结束时仍
`health = 0` 的边的重建成本，计入周期 LCC（ADR-0017）。**它不在 `cost_ledger` 里**，
因为那些工单还没完工；只看台账会让"不修"显得最省。

## 常用查询

```sql
-- Top 5 风险边
SELECT * FROM v_top5_at_risk;

-- 派工候选（按优先级）
SELECT * FROM v_maintenance_candidates ORDER BY priority_score DESC LIMIT 10;

-- 本次运行摘要
SELECT * FROM v_run_summary;

-- 卡车伤害贡献（谁在毁路）
SELECT vclass, COUNT(*) passes, ROUND(SUM(damage_delta),1) total_damage
  FROM passage_event GROUP BY vclass ORDER BY total_damage DESC;
```
