-- ============================================================================
-- scheduler.sql — 养护候选排序（SQL 侧的"优先级决策"）
-- 处治选择按健康度分档；收益/成本比 = 期望避免失效损失 / 修复成本。
-- 预算与产能约束由 maintenance/scheduler.py 在排序结果上做贪心（ADR-0004）。
--
-- 参数：
--   :run_id  :selection  'expected_loss' | 'benefit_cost' | 'lowest_health_first'
--   :min_health_to_repair  :delay_value_per_pass  :limit
-- 排序逻辑留在 SQL 里（不变量），所以策略差异只体现为参数，不体现为代码分支。
--
-- 为什么 A3 用 expected_loss 而不是 benefit_cost（ADR-0014）：
--   ratio 的分母是**修复成本**，而本工况下预算从不绑定（实测每窗口花费 2.8M < 4M
--   上限），真正稀缺的是施工队（5 支）。除以一个不绑定的约束系数，会把排序推向
--   "便宜的补丁"，于是工单优先落在 health≈53 的边、而 health≈10 的边排队等
--   3.6M 的 rebuild —— 实测 A3 出现"给 53 分的边打补丁、任 10 条边死掉"。
--   去掉分母后，排序退化为"期望损失 = 健康缺口 × 流量"，与题目
--   "优先修高流量路段" 一致，且不会系统性回避大修。
-- ============================================================================
WITH candidate AS (
  SELECT c.edge_id, c.asset_type, c.health, c.status,
         c.passes, c.truck_passes, c.priority_score,
         COALESCE(a.length_m, 1000.0) AS length_m,
         COALESCE(a.detour_km, 0.0)   AS detour_km
    FROM v_maintenance_candidates c
    LEFT JOIN network_asset a ON a.edge_id = c.edge_id
   WHERE c.health < :min_health_to_repair
     AND c.status <> 'repair'
     -- 已有未完工工单的边不再重复派工（否则预算被同一处反复吃掉）
     AND NOT EXISTS (
       SELECT 1 FROM work_order o
        WHERE o.run_id = :run_id
          AND o.edge_id = c.edge_id
          AND o.status IN ('planned', 'active')
     )
),
choice AS (
  SELECT *,
         CASE WHEN health <= 5.0  THEN 'rebuild'
              WHEN health <= 30.0 THEN 'rehab'
              ELSE 'patch'
         END AS treatment
    FROM candidate
)
SELECT
  ch.edge_id,
  ch.asset_type,
  ch.health,
  ch.status,
  ch.treatment,
  tc.health_gain,
  tc.duration_s,
  tc.lanes_closed,
  ch.length_m,
  ROUND(tc.cost_per_m * ch.length_m, 2)  AS repair_cost,
  ch.passes,
  ch.priority_score,
  -- 期望失效损失：剩余健康缺口 × 流量 × 单次通过的用户成本
  ROUND((100.0 - ch.health) / 100.0 * COALESCE(ch.passes, 0) * :delay_value_per_pass, 2)
    AS expected_failure_cost,
  -- 收益/成本比：仅作诊断列（A3 已改为 expected_loss，见文件头注释）
  ROUND(
    ((100.0 - ch.health) / 100.0 * COALESCE(ch.passes, 0) * :delay_value_per_pass)
    / NULLIF(tc.cost_per_m * ch.length_m, 0)
  , 4) AS benefit_cost_ratio
FROM choice ch
JOIN treatment_catalog tc ON tc.treatment = ch.treatment
ORDER BY
  CASE WHEN :selection = 'expected_loss' THEN
    (100.0 - ch.health) / 100.0 * COALESCE(ch.passes, 0)
  END DESC,
  CASE WHEN :selection = 'benefit_cost' THEN
    ((100.0 - ch.health) / 100.0 * COALESCE(ch.passes, 0) * :delay_value_per_pass)
    / NULLIF(tc.cost_per_m * ch.length_m, 0)
  END DESC,
  CASE WHEN :selection = 'lowest_health_first' THEN ch.health END ASC,
  ch.priority_score DESC
LIMIT :limit;
