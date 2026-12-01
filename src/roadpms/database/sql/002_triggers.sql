-- ============================================================================
-- 002_triggers.sql — 让数据库自己扣血、自己发现失效、自己记账
-- 这是本项目「DB-driven」主张的落点：Python 只 INSERT 事实，不做 UPDATE。
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 过车 → 扣血 → 分级 → 归零即记失效
--   阈值来自 sim_param（由 config 在运行时灌入），不硬编码。
--   小技巧：UPDATE 里反复引用 MAX(0.0, health - NEW.damage_delta)，
--   因为 SQLite 的 UPDATE 不保证 SET 子句右侧看到的是旧值。
-- ---------------------------------------------------------------------------
CREATE TRIGGER IF NOT EXISTS trg_passage_damage
AFTER INSERT ON passage_event
BEGIN
  UPDATE edge_health
     SET health = MAX(0.0, health - NEW.damage_delta),
         cumulative_esal   = cumulative_esal + NEW.damage_delta,
         cumulative_passes = cumulative_passes + 1,
         cumulative_trucks = cumulative_trucks
           + CASE WHEN NEW.vclass IN ('truck', 'trailer', 'bus') THEN 1 ELSE 0 END,
         last_update_step  = NEW.step,
         status = CASE
           -- 在修边保持 'repair'：否则过车会把工单状态覆盖成 'degraded'，
           -- 调度 SQL 的 "status <> 'repair'" 就失效，同一条边会被重复派工。
           WHEN status = 'repair' THEN 'repair'
           WHEN MAX(0.0, health - NEW.damage_delta)
                <= COALESCE((SELECT CAST(value AS REAL) FROM sim_param
                             WHERE key = 'health_failed_band'), 0.0) THEN 'failed'
           WHEN MAX(0.0, health - NEW.damage_delta)
                <= COALESCE((SELECT CAST(value AS REAL) FROM sim_param
                             WHERE key = 'health_restricted_band'), 25.0) THEN 'restricted'
           WHEN MAX(0.0, health - NEW.damage_delta)
                <= COALESCE((SELECT CAST(value AS REAL) FROM sim_param
                             WHERE key = 'health_degraded_band'), 50.0) THEN 'degraded'
           ELSE 'ok'
         END
   WHERE edge_id = NEW.edge_id;

  -- 归零 → 记一条 close 事件。
  -- 判重口径：**上一次 reopen 之后**没有记过 close。修好又坏的边必须能再次计数，
  -- 否则 failures 会永远停在第一次失效的数量上（对比实验直接失真）。
  INSERT INTO failure_event (run_id, step, edge_id, action, health_before, effective_speed_ms)
  SELECT NEW.run_id, NEW.step, NEW.edge_id, 'close', 0.0, NULL
   WHERE (SELECT health FROM edge_health WHERE edge_id = NEW.edge_id) <= 0.0
     AND NOT EXISTS (
       SELECT 1 FROM failure_event f
        WHERE f.run_id = NEW.run_id
          AND f.edge_id = NEW.edge_id
          AND f.action = 'close'
          AND f.step > COALESCE(
                (SELECT MAX(r.step) FROM failure_event r
                  WHERE r.run_id = NEW.run_id
                    AND r.edge_id = NEW.edge_id
                    AND r.action = 'reopen'), -1)
     );
END;

-- ---------------------------------------------------------------------------
-- 工单完工 → 自动记局方成本（避免 Python 与 SQL 双写导致重复计费）
-- ---------------------------------------------------------------------------
CREATE TRIGGER IF NOT EXISTS trg_work_order_done_cost
AFTER UPDATE OF status ON work_order
WHEN NEW.status = 'done' AND OLD.status <> 'done'
BEGIN
  INSERT INTO cost_ledger (run_id, step, edge_id, cost_type, amount)
  VALUES (
    NEW.run_id,
    COALESCE(NEW.finished_step, NEW.created_step),
    NEW.edge_id,
    CASE NEW.treatment WHEN 'rebuild' THEN 'agency_rebuild' ELSE 'agency_repair' END,
    NEW.cost
  );
END;
