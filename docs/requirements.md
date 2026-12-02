# 需求原文与拆解

> 来源：项目根目录 `项目描述.txt`（原文件名是 GBK 乱码，内容原样转写于此）。
> 该文件在提交前可删除，本文件是唯一需求基线。

## 原文

**Predictive Road Maintenance and Asset Management**

- **The Goal**: Balance road longevity with traffic flow by simulating cumulative damage.
- **Detailed Tasks**:
  - **Durability Schema**: Create an `Edge_Health` table; roads lose "health" based on vehicle
    weight and volume.
  - **Cumulative Damage**: Every time a "Truck" class vehicle passes an edge in TraCI, execute a
    SQL UPDATE to decrement health.
  - **Failure Simulation**: When health drops to zero, use TraCI to close the lane or reduce the
    speed limit to 10 km/h.
  - **Predictive Querying**: Use SQL to identify the "Top 5 edges likely to fail in the next
    1000 steps."
  - **Maintenance Planning**: Design a SQL-based scheduler that prioritizes repairs on
    high-traffic roads.
- **Performance Evaluation Scale**:
  - Network: 50 km highway network with 20 bridge/tunnel assets.
  - Scale: 10,000 total vehicle passes (simulated over accelerated multi-day cycles).
  - Time: 43,200 s (12-hour accelerated window).
- **Topic Metrics**: Network Uptime (%) and Infrastructure Health Variance.
- **Analyze** how the DB-driven maintenance priority affects the "Life-Cycle Cost" of the road
  segments.

## 拆解（任务 → 交付物 → 验收）

| # | 要求 | 交付物 | 验收标准 |
|---|---|---|---|
| 1 | Durability Schema | `database/sql/001_init.sql`：`edge_health` + `passage_event` | 表、约束、索引齐备；健康度只能经触发器变化 |
| 2 | Cumulative Damage | `002_triggers.sql#trg_passage_damage` + `simulation/damage.py` | 卡车过边后 `edge_health.health` 严格下降；伤亡量随载重超线性增长 |
| 3 | Failure Simulation | `simulation/actuator.py` + `003` 阈值入 `sim_param` | health=0 → 限速 10 km/h + 封 2 车道（保留 1 条）；该动作**四臂全部执行**（ADR-0013） |
| 4 | Predictive Querying | `database/sql/forecast.sql` + `v_top5_at_risk` | 单条 SQL 返回 Top-5 与 `steps_to_failure`；命中率可量化（见 ADR-0016） |
| 5 | Maintenance Planning | `database/sql/scheduler.sql` + `maintenance/scheduler.py` | 预算/产能内按「健康缺口 × 流量」派工；高流量段优先，可逐条解释（ADR-0014） |
| 6 | 规模 | `config/scenario.yaml` + `scenario/*` | 主环线 50.00 km、20 个桥/隧、10,000 次过边、43,200 s |
| 7 | 指标 | `analytics/kpi.py` + `v_network_uptime` | 网络可用率 %、健康方差时间序列（定义见 ADR-0001） |
| 8 | 分析 | `analytics/lcca.py` + `analytics/compare.py` + `sql/backlog.sql` | 零养护 / 反应式 / 均匀 / 优先级预防 四臂的 $/(km·年)（周期 LCC = 台账 + 期末续建负债，CRF 年化）、可用率、失效次数对比（ADR-0006、0008、0017） |
| 9 | 报告 | `analytics/plots.py` + `analytics/report.py#render_comparison_report` | 一页 HTML：四臂汇总 + 逐 seed 明细 + 内联 SVG 图 + 数据驱动结论；零依赖、可离线打开（ADR-0018） |

## 三个必须在实现前钉死的口径

1. **10,000 是"过边次数"，不是车辆数。**
   主环线 25 段，一辆车跑满一圈就是 25 次过边 → 约 400 车次 × 25 边。
   若按 1 万辆车配流，实际过边会到 25 万次，损伤与拥堵全部失真。

2. **"12 小时窗口"与"多日累积"并不冲突，但必须显式建模。**
   `simulation.cycles > 1` 时跨周期保留健康度；`damage_time_compression` 把每步代表的
   真实损伤时长放大。两者都在 `config/scenario.yaml` 里，报告必须写明用了哪组值。

3. **封路必须有替代路径。**
   纯单线高速一旦封道，网络会死锁，可用率与延误成本失去意义——所以路网是
   "环线 + 平行辅路 + 2 条横向联络线"（ADR-0005）。
