-- ============================================================================
-- forecast.sql — "未来 N 步最可能失效的边"
-- 方法：最近 k 个健康度快照做最小二乘线性回归，取斜率外推至 0（ADR-0003）；
--       但斜率以**长期车流损伤速率**为下限（ADR-0016）。为什么：
--       健康度是台阶函数（一次重卡 ≈ 11.7 点），600 s 窗口里常常整段是平台，
--       斜率恰好为 0 -> 剩余寿命无穷大 -> "暂无风险边"，而下一秒重卡就把它打到 0。
--       实测这样做的 recall 只有 0–35%，而"按健康度排序"有 76–94%。
--       加上下限后 recall 回到 93–96%，且仍给出可解释的剩余步数。
--
--   斜率        dh_per_step   = (n·Σxy − Σx·Σy) / (n·Σx² − (Σx)²)
--   车流速率    traffic_rate  = Σ damage_delta / 已运行步数
--   采用速率    loss_per_step = max(−dh_per_step, traffic_rate)
--   剩余寿命    steps_to_failure = health / loss_per_step
--
-- 参数（sqlite3 命名参数，全部必须提供）：
--   :run_id  :k_samples  :horizon_steps  :limit  :as_of_step  :include_failed
--   :as_of_step = 2147483647 表示"用全部历史"（实时查询）；回放评估时传 t，
--   只用 step <= t 的快照与过边，保证与当时能看到的信息一致。
--
-- 两类结果（risk_kind）：
--   failed   —— health 已经为 0（已经失效），steps_to_failure = 0，排最前。
--               旧版用 health > 0 把它们排除在外，于是"库里有 10 条边烂到 0"
--               时反而报"暂无风险边"——已失效的边恰恰是最该出现在榜上的。
--   forecast —— 健康度仍 > 0，但按速率会在 horizon 步内归零。
--
-- rate_source 说明剩余寿命是按哪一项算的（slope = 实测斜率，traffic = 车流下限），
-- 报告里可以直接展示"斜率已经平了，但按车流速率还有 N 步"。
-- :include_failed = 0 时只返回 forecast 类（命中率评估用）。
-- ============================================================================
WITH latest AS (
  SELECT edge_id, step, health, status,
         ROW_NUMBER() OVER (PARTITION BY edge_id ORDER BY step DESC) AS rn
    FROM edge_health_history
   WHERE run_id = :run_id
     AND step <= :as_of_step
),
state AS (
  SELECT edge_id, health, status FROM latest WHERE rn = 1
),
span AS (
  SELECT COALESCE(MAX(step), 1) AS elapsed FROM latest
),
traffic_rate AS (
  SELECT p.edge_id,
         SUM(p.damage_delta) * 1.0 / (SELECT elapsed FROM span) AS loss_per_step
    FROM passage_event p
   WHERE p.run_id = :run_id
     AND p.step <= (SELECT elapsed FROM span)
   GROUP BY p.edge_id
),
win AS (
  SELECT edge_id, step, health FROM latest WHERE rn <= :k_samples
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
),
loss AS (
  SELECT st.edge_id,
         st.health,
         st.status,
         COALESCE(r.n, 0)              AS samples,
         COALESCE(r.dh_per_step, 0)    AS dh_per_step,
         COALESCE(tr.loss_per_step, 0) AS traffic_loss_per_step,
         MAX(-COALESCE(r.dh_per_step, 0), COALESCE(tr.loss_per_step, 0)) AS loss_per_step
    FROM state st
    LEFT JOIN risk r          ON r.edge_id = st.edge_id
    LEFT JOIN traffic_rate tr ON tr.edge_id = st.edge_id
),
pred AS (
  SELECT l.edge_id,
         l.health,
         l.status,
         l.samples,
         l.dh_per_step,
         l.traffic_loss_per_step,
         l.loss_per_step,
         CASE WHEN l.health <= 0 THEN 'failed' ELSE 'forecast' END AS risk_kind,
         CASE WHEN l.health <= 0 THEN 0.0
              WHEN l.loss_per_step > 0 THEN l.health / l.loss_per_step
         END AS steps_to_failure
    FROM loss l
)
SELECT
  p.edge_id,
  COALESCE(a.asset_type, 'road')                          AS asset_type,
  p.risk_kind,
  p.health,
  p.status,
  p.samples,
  ROUND(p.dh_per_step, 6)                                 AS health_per_step,
  ROUND(p.loss_per_step, 6)                               AS assumed_loss_per_step,
  ROUND(p.loss_per_step * 60.0, 4)                        AS assumed_loss_per_min,
  CASE WHEN p.loss_per_step <= 0 THEN NULL
       WHEN -p.dh_per_step >= p.loss_per_step THEN 'slope'
       ELSE 'traffic'
  END                                                     AS rate_source,
  ROUND(p.steps_to_failure, 1)                            AS steps_to_failure,
  ROUND((SELECT COALESCE(SUM(t.passes), 0)
           FROM edge_traffic_window t
          WHERE t.edge_id = p.edge_id
            AND t.run_id = :run_id
            AND t.window_end <= :as_of_step), 0)          AS passes
FROM pred p
LEFT JOIN network_asset a ON a.edge_id = p.edge_id
WHERE p.status <> 'repair'
  AND (:include_failed <> 0 OR p.risk_kind = 'forecast')
  AND (p.risk_kind = 'failed'
       OR (p.steps_to_failure IS NOT NULL AND p.steps_to_failure <= :horizon_steps))
ORDER BY p.steps_to_failure ASC, p.edge_id ASC
LIMIT :limit;
