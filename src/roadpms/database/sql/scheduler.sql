-- ============================================================================
-- scheduler.sql — 养护候选排序（SQL 侧的"优先级决策"）
-- 处治选择按健康度分档；收益/成本比 = 期望避免失效损失 / 修复成本。
-- 预算与产能约束由 maintenance/scheduler.py 在排序结果上做贪心（ADR-0004）。
-- 参数：:min_health_to_repair  :delay_value_per_pass  :limit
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
  -- 收益/成本比：预算约束下的排序主键
  ROUND(
    ((100.0 - ch.health) / 100.0 * COALESCE(ch.passes, 0) * :delay_value_per_pass)
    / NULLIF(tc.cost_per_m * ch.length_m, 0)
  , 4) AS benefit_cost_ratio
FROM choice ch
JOIN treatment_catalog tc ON tc.treatment = ch.treatment
ORDER BY benefit_cost_ratio DESC, ch.priority_score DESC
LIMIT :limit;
