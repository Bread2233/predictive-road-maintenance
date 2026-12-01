-- ============================================================================
-- 004_views.sql — 可查询的"决策面板"
-- 视图故意只依赖 sim_param 里的权重，确保调参不用改 SQL。
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 最新的那一次运行（一次运行一个 DB 文件；此子查询让视图无需传参）
-- ---------------------------------------------------------------------------
-- 用法提示：正式的风险查询请用 database/sql/forecast.sql（可传 horizon / k 参数）。
-- 本视图是固定窗口（最近 10 个快照）的"快速查看版"，口径与 forecast.sql 一致：
--   1) 已失效（health = 0）也要出现（risk_kind='failed'），不能报"暂无风险边"；
--   2) 斜率以长期车流损伤速率为下限（ADR-0016），否则平台段斜率 0 会被当成"永不失效"。
CREATE VIEW IF NOT EXISTS v_edge_risk AS
WITH latest AS (
  SELECT run_id FROM sim_run ORDER BY started_at DESC, rowid DESC LIMIT 1
),
recent AS (
  SELECT h.edge_id, h.step, h.health,
         ROW_NUMBER() OVER (PARTITION BY h.edge_id ORDER BY h.step DESC) AS rn
    FROM edge_health_history h
   WHERE h.run_id = (SELECT run_id FROM latest)
),
span AS (
  SELECT COALESCE(MAX(step), 1) AS elapsed FROM recent WHERE rn = 1
),
traffic_rate AS (
  SELECT p.edge_id,
         SUM(p.damage_delta) * 1.0 / (SELECT elapsed FROM span) AS loss_per_step
    FROM passage_event p
   WHERE p.run_id = (SELECT run_id FROM latest)
   GROUP BY p.edge_id
),
win AS (
  SELECT edge_id, step, health FROM recent WHERE rn <= 10
),
fit AS (
  SELECT edge_id,
         COUNT(*)            AS n,
         SUM(step)           AS sx,
         SUM(health)         AS sy,
         SUM(step * health)  AS sxy,
         SUM(step * step)    AS sxx
    FROM win
   GROUP BY edge_id
),
slope AS (
  SELECT edge_id, n,
         CASE WHEN n >= 2 AND (n * sxx - sx * sx) <> 0
              THEN (n * sxy - sx * sy) * 1.0 / (n * sxx - sx * sx)
              ELSE 0.0
         END AS dh_per_step
    FROM fit
)
SELECT e.edge_id,
       COALESCE(a.asset_type, 'road') AS asset_type,
       e.health,
       e.status,
       s.n AS samples,
       ROUND(s.dh_per_step, 6) AS health_per_step,
       ROUND(MAX(-s.dh_per_step, COALESCE(rt.loss_per_step, 0)), 6) AS assumed_loss_per_step,
       CASE WHEN e.health <= 0 THEN 'failed' ELSE 'forecast' END AS risk_kind,
       CASE WHEN e.health <= 0 THEN 0.0
            WHEN MAX(-s.dh_per_step, COALESCE(rt.loss_per_step, 0)) > 0
            THEN ROUND(e.health / MAX(-s.dh_per_step, COALESCE(rt.loss_per_step, 0)), 1)
       END AS steps_to_failure
  FROM edge_health e
  JOIN slope s              ON s.edge_id = e.edge_id
  LEFT JOIN traffic_rate rt ON rt.edge_id = e.edge_id
  LEFT JOIN network_asset a ON a.edge_id = e.edge_id;

-- ---------------------------------------------------------------------------
-- Top 5 风险边（无 horizon 限制；正式口径见 forecast.sql）
-- ---------------------------------------------------------------------------
CREATE VIEW IF NOT EXISTS v_top5_at_risk AS
SELECT *
  FROM v_edge_risk
 WHERE steps_to_failure IS NOT NULL
 ORDER BY steps_to_failure ASC
 LIMIT 5;

-- ---------------------------------------------------------------------------
-- 养护候选与优先级
--   priority = w_health·(100-health)/100 + w_traffic·流量归一化
--            + w_criticality·重要性 + w_detour·(1 - 绕行/上限)
--   权重从 sim_param 读，默认值与 config/maintenance.yaml#scheduler.weights 一致。
-- ---------------------------------------------------------------------------
CREATE VIEW IF NOT EXISTS v_maintenance_candidates AS
WITH w AS (
  SELECT
    COALESCE((SELECT CAST(value AS REAL) FROM sim_param WHERE key = 'weight_health'),      0.40) AS w_health,
    COALESCE((SELECT CAST(value AS REAL) FROM sim_param WHERE key = 'weight_traffic'),     0.25) AS w_traffic,
    COALESCE((SELECT CAST(value AS REAL) FROM sim_param WHERE key = 'weight_criticality'), 0.20) AS w_criticality,
    COALESCE((SELECT CAST(value AS REAL) FROM sim_param WHERE key = 'weight_detour'),      0.15) AS w_detour,
    COALESCE((SELECT CAST(value AS REAL) FROM sim_param WHERE key = 'detour_norm_km'),     20.0) AS detour_norm_km
),
traffic AS (
  SELECT edge_id,
         SUM(passes)       AS passes,
         SUM(truck_passes) AS truck_passes,
         SUM(delay_s)      AS delay_s,
         AVG(avg_speed_ms) AS avg_speed_ms
    FROM edge_traffic_window
   GROUP BY edge_id
),
traffic_norm AS (
  SELECT edge_id, passes, truck_passes, delay_s, avg_speed_ms,
         CASE WHEN MAX(passes) OVER () > 0
              THEN passes * 1.0 / MAX(passes) OVER ()
              ELSE 0.0
         END AS traffic_norm
    FROM traffic
)
SELECT
  e.edge_id,
  COALESCE(a.asset_type, 'road') AS asset_type,
  e.health,
  e.status,
  COALESCE(t.passes, 0)       AS passes,
  COALESCE(t.truck_passes, 0) AS truck_passes,
  COALESCE(t.traffic_norm, 0.0) AS traffic_norm,
  COALESCE(a.criticality, 0.30) AS criticality,
  COALESCE(a.detour_km, 0.0)    AS detour_km,
  ROUND(
      w.w_health      * (100.0 - e.health) / 100.0
    + w.w_traffic     * COALESCE(t.traffic_norm, 0.0)
    + w.w_criticality * COALESCE(a.criticality, 0.30)
    + w.w_detour      * (1.0 - MIN(COALESCE(a.detour_km, 0.0) / w.detour_norm_km, 1.0))
  , 4) AS priority_score
FROM edge_health e
CROSS JOIN w
LEFT JOIN traffic_norm t  ON t.edge_id = e.edge_id
LEFT JOIN network_asset a ON a.edge_id = e.edge_id;

-- ---------------------------------------------------------------------------
-- 网络可用率与健康方差（按容量加权；定义见 docs/adr/0001）
-- ---------------------------------------------------------------------------
CREATE VIEW IF NOT EXISTS v_network_uptime AS
SELECT k.run_id,
       ROUND(MIN(k.network_uptime), 6)  AS min_uptime,
       ROUND(AVG(k.network_uptime), 6)  AS avg_uptime,
       ROUND(MAX(k.closed_lane_ratio), 6) AS max_closed_lane_ratio,
       ROUND(AVG(k.health_variance), 4) AS avg_health_variance,
       (SELECT k2.network_uptime FROM kpi_timeseries k2
         WHERE k2.run_id = k.run_id ORDER BY k2.step DESC LIMIT 1) AS final_uptime
  FROM kpi_timeseries k
 GROUP BY k.run_id;

-- ---------------------------------------------------------------------------
-- 单次运行的一页摘要（报告 / 策略对比的取数口）
-- ---------------------------------------------------------------------------
CREATE VIEW IF NOT EXISTS v_run_summary AS
SELECT r.run_id,
       r.scenario,
       r.strategy,
       r.seed,
       r.started_at,
       r.finished_at,
       (SELECT COUNT(*) FROM passage_event p WHERE p.run_id = r.run_id) AS passages,
       (SELECT COUNT(*) FROM failure_event f
         WHERE f.run_id = r.run_id AND f.action = 'close')             AS failures,
       (SELECT COUNT(*) FROM work_order o
         WHERE o.run_id = r.run_id AND o.status = 'done')              AS repairs_done,
       (SELECT COALESCE(ROUND(SUM(c.amount), 2), 0) FROM cost_ledger c
         WHERE c.run_id = r.run_id AND c.cost_type LIKE 'agency%')     AS agency_cost,
       (SELECT COALESCE(ROUND(SUM(c.amount), 2), 0) FROM cost_ledger c
         WHERE c.run_id = r.run_id AND c.cost_type LIKE 'user%')       AS user_cost,
       (SELECT COALESCE(ROUND(AVG(e.health), 2), 0) FROM edge_health e) AS mean_health
  FROM sim_run r;
