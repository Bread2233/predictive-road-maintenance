-- ============================================================================
-- forecast.sql — "未来 N 步最可能失效的边"
-- 方法：最近 k 个健康度快照做最小二乘线性回归，取斜率外推至 0（ADR-0003）。
--   斜率   dh_per_step = (n·Σxy − Σx·Σy) / (n·Σx² − (Σx)²)
--   剩余寿命 steps_to_failure = health / (−dh_per_step)
-- 参数（sqlite3 命名参数，全部必须提供）：
--   :run_id  :k_samples  :horizon_steps  :limit
-- ============================================================================
WITH recent AS (
  SELECT edge_id, step, health,
         ROW_NUMBER() OVER (PARTITION BY edge_id ORDER BY step DESC) AS rn
    FROM edge_health_history
   WHERE run_id = :run_id
),
win AS (
  SELECT edge_id, step, health FROM recent WHERE rn <= :k_samples
),
fit AS (
  SELECT edge_id,
         COUNT(*)           AS n,
         SUM(step)          AS sx,
         SUM(health)        AS sy,
         SUM(step * health) AS sxy,
         SUM(step * step)   AS sxx
    FROM win
   GROUP BY edge_id
),
risk AS (
  SELECT edge_id, n,
         CASE WHEN n >= 2 AND (n * sxx - sx * sx) <> 0
              THEN (n * sxy - sx * sy) * 1.0 / (n * sxx - sx * sx)
              ELSE 0.0
         END AS dh_per_step
    FROM fit
)
SELECT
  e.edge_id,
  COALESCE(a.asset_type, 'road')                          AS asset_type,
  e.health,
  e.status,
  r.n                                                     AS samples,
  ROUND(r.dh_per_step, 6)                                 AS health_per_step,
  ROUND((-r.dh_per_step) * 60.0, 4)                       AS health_loss_per_min,
  ROUND(e.health / (-r.dh_per_step), 1)                   AS steps_to_failure,
  ROUND((SELECT COALESCE(SUM(t.passes), 0)
           FROM edge_traffic_window t
          WHERE t.edge_id = e.edge_id), 0)                AS passes
FROM edge_health e
JOIN risk r              ON r.edge_id = e.edge_id
LEFT JOIN network_asset a ON a.edge_id = e.edge_id
WHERE e.status <> 'repair'
  AND e.health > 0
  AND r.dh_per_step < 0
  AND e.health / (-r.dh_per_step) <= :horizon_steps
ORDER BY steps_to_failure ASC
LIMIT :limit;
