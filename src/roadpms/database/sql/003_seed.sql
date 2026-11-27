-- ============================================================================
-- 003_seed.sql — bootstrap 默认值
-- 注意：真正的数值来源是 config/*.yaml；runner 启动时用 INSERT OR REPLACE 覆盖。
-- 这里保留一份默认值，保证「裸库 + 迁移」即可查询、测试、演示。
-- ============================================================================

INSERT OR IGNORE INTO sim_param (key, value, note) VALUES
  ('health_degraded_band',     '50.0', 'health <= 50  → degraded'),
  ('health_restricted_band',   '25.0', 'health <= 25  → restricted'),
  ('health_failed_band',       '0.0',  'health <= 0   → failed'),
  ('weight_health',       '0.40', '调度权重：健康度'),
  ('weight_traffic',      '0.25', '调度权重：交通量'),
  ('weight_criticality',  '0.20', '调度权重：资产重要性'),
  ('weight_detour',       '0.15', '调度权重：绕行惩罚'),
  ('detour_norm_km',      '20.0', '绕行距离归一化上限'),
  ('forecast_horizon_steps', '1000', '预测视野（与题目对齐）'),
  ('forecast_k_samples',  '10',   '回归使用的快照个数');

INSERT OR IGNORE INTO treatment_catalog
  (treatment, health_gain, cost_per_m, duration_s, lanes_closed, max_health_before) VALUES
  ('patch',   25.0,  120.0,   900, 1, 45.0),
  ('rehab',   60.0,  450.0,  3600, 2, 30.0),
  ('rebuild', 100.0, 1800.0, 14400, 3,  5.0);
