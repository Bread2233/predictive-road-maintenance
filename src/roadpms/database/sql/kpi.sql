-- ============================================================================
-- kpi.sql — 单步 KPI 快照（由 analytics/kpi.py 每 kpi_interval_s 调用一次并入库）
-- 定义：
--   network_uptime  = 1 − Σclosed_lanes / Σlanes          （容量加权瞬时可用率）
--   health_variance = E[h²] − E[h]²                        （SQLite 无 VAR/STDDEV）
--   capacity_weighted_health = Σ(lanes·h) / Σlanes
-- 时间积分口径（真正的"网络可用率 %"）由 kpi.py 对快照做梯形/矩形积分（ADR-0001）。
-- ============================================================================
SELECT
  COUNT(*)                                                     AS edges,
  ROUND(1.0 - COALESCE(SUM(closed_lanes), 0) * 1.0
              / NULLIF(SUM(lanes), 0), 6)                      AS network_uptime,
  ROUND(COALESCE(SUM(lanes * health), 0) * 1.0
              / NULLIF(SUM(lanes), 0), 4)                      AS capacity_weighted_health,
  ROUND(MAX(0.0, AVG(health * health) - AVG(health) * AVG(health)), 4)
                                                               AS health_variance,
  ROUND(COALESCE(SUM(closed_lanes), 0) * 1.0
              / NULLIF(SUM(lanes), 0), 6)                      AS closed_lane_ratio,
  ROUND(AVG(health), 4)                                        AS mean_health,
  SUM(CASE WHEN status = 'failed'     THEN 1 ELSE 0 END)       AS failed_edges,
  SUM(CASE WHEN status = 'restricted' THEN 1 ELSE 0 END)       AS restricted_edges
FROM edge_health;
