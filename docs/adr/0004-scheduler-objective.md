# ADR-0004 调度目标：收益/成本比 + 预算贪心

- **状态**：已采纳；**排序口径已于 2026-11-30 被 ADR-0014 复议替换**
  （两段式结构、预算贪心、处治分档不变，只把 `benefit_cost` 换成 `expected_loss`）
- **日期**：2026-11-27

## 背景

题目："设计一个基于 SQL 的调度器，优先修复高流量道路。"
难点在于"高流量"不是唯一目标——还要考虑健康度、资产重要性、绕行代价、预算与工期。

## 决策

**两段式**：

1. **SQL 负责排序**（`database/sql/scheduler.sql`）：
   ```
   benefit_cost_ratio = 期望避免的失效损失 / 修复成本
   期望避免损失 = (100 − health)/100 · passes · delay_value_per_pass
   修复成本     = cost_per_m(treatment) · length_m
   ```
   `treatment` 按健康度分档：`≤5 rebuild`、`≤30 rehab`、其余 `patch`。

   > ⚠️ 2026-11-30 复议：预算实测从不绑定（2.8 M < 4 M），除以成本会让排序
   > 系统性回避 rebuild——A3 曾出现"给 53 分的边打补丁、任 10 条边死掉"。
   > 现行口径见 `docs/adr/0014-priority-objective.md`（`expected_loss = 缺口 × 流量`）。

2. **Python 负责约束**（`maintenance/scheduler.py#greedy_budget_selection`）：
   按排序结果依次放入预算（`budget.per_window`）与产能
   （`max_orders_per_window`），放不下就跳过并记录原因。

另有 `v_maintenance_candidates` 提供**加权打分**（健康 0.40 / 流量 0.25 /
重要性 0.20 / 绕行 0.15），作为报告中的"可解释性视图"与排序的交叉验证。

## 备选方案

- 纯加权打分排序：权重主观，且不体现"花多少钱救多少损失"。
- 0/1 背包（DP）：理论最优，但预算连续、候选 ≤ 25，贪心与最优差距可忽略；
  且背包解不能逐条解释。纯 SQL 递归 CTE 版本可作为附录。
- 多目标优化（NSGA-II）：超出题目范围。

## 后果

- 贪心会系统性偏好"便宜且流量高"的小修补，可能推迟大桥重建 →
  报告里必须给出"失效次数 vs 总成本"的权衡曲线（预算 ×1/×2/×3）。
- 三种策略可对比：`reactive`（零预防）、`priority_preventive`（本决策）、
  `uniform`（只看健康度，忽略流量）——后者用来隔离"按流量排序"的贡献。

## 复议触发

若 `priority_preventive` 在同等预算下的 LCC 反而高于 `uniform`，
说明权重或收益函数失真，回到本 ADR 重算。
