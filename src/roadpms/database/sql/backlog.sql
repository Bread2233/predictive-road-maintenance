-- ============================================================================
-- backlog.sql — 期末续建负债（LCCA 里"还没付的那笔钱"）
--
-- 为什么需要它：12 h 窗口结束时仍然 health = 0 的资产不能留在原地——必须重建
-- 才能恢复服务。但这些重建在窗口内**没有**进 cost_ledger（工单没完工），
-- 所以只比 cost_ledger 会把"把路网跑废"算成最省（A0 局方成本 = 0）。
-- 本查询把这份"续建负债"显式算出来，作为周期 LCC 的期末项。
--
-- 单价口径：treatment_catalog.rebuild（与调度器、cost_ledger 同源）。
--   不混用 network_asset.replacement_cost：那是**结构级**资产价值（52,000/m 起），
--   比路面级 rebuild 单价高约 29 倍。把存量价值和流量成本加在一起是口径错误；
--   资产价值只作为"剩余资产价值"单独报告（见 ADR-0017）。
--
-- 返回一行（一次运行一个 DB，无需 run_id 参数）：
--   failed_edges            仍为 health = 0 的边数
--   rebuild_liability       把它们全部重建的金额（周期 LCC 的期末项）
--   asset_value             登记资产的重量价值合计（存量指标）
--   remaining_asset_value   按 health 折算的剩余资产价值（存量指标）
--   network_km              参与健康度评估的里程（主环线）
-- ============================================================================
SELECT
  COUNT(CASE WHEN e.health <= 0 THEN 1 END) AS failed_edges,
  ROUND(COALESCE(SUM(
      CASE WHEN e.health <= 0
           THEN e.length_m * COALESCE(
                    (SELECT cost_per_m FROM treatment_catalog WHERE treatment = 'rebuild'),
                    0.0)
           ELSE 0.0
      END), 0.0), 2)                          AS rebuild_liability,
  ROUND(COALESCE(SUM(a.replacement_cost), 0.0), 2)              AS asset_value,
  ROUND(COALESCE(SUM(a.replacement_cost * MAX(e.health, 0.0) / 100.0), 0.0), 2)
                                                AS remaining_asset_value,
  ROUND(COALESCE(SUM(e.length_m), 0.0) / 1000.0, 3)             AS network_km
FROM edge_health e
LEFT JOIN network_asset a ON a.edge_id = e.edge_id;
