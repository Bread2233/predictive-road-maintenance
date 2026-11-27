-- ============================================================================
-- 001_init.sql — 表结构
-- 设计原则：数据库是唯一事实来源；决策可查询、可审计、可复算。
-- 一次运行一个 DB 文件（outputs/runs/<run_id>/run.db），run_id 列保留以支持合并分析。
-- ============================================================================

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------------
-- 迁移账本
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS schema_migrations (
  name       TEXT PRIMARY KEY,
  applied_at TEXT NOT NULL
);

-- ---------------------------------------------------------------------------
-- 运行期参数快照
--   config/*.yaml 是唯一数字来源；runner 启动时把实际生效值写入此表，
--   触发器与视图从这里读阈值/权重，从而不在 SQL 里硬编码魔数。
--   003_seed.sql 提供 bootstrap 默认值，保证裸库可用。
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sim_param (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  note  TEXT
);

-- ---------------------------------------------------------------------------
-- 一次仿真运行
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sim_run (
  run_id        TEXT PRIMARY KEY,
  scenario      TEXT NOT NULL,
  strategy      TEXT NOT NULL,
  seed          INTEGER,
  step_length_s REAL NOT NULL DEFAULT 1.0,
  started_at    TEXT NOT NULL,
  finished_at   TEXT,
  config_hash   TEXT,
  params_json   TEXT,
  git_commit    TEXT,
  sumo_version  TEXT,
  notes         TEXT
);

-- ---------------------------------------------------------------------------
-- 资产登记：road / bridge / tunnel。桥隧为受评的 20 个资产，road 为普通路段。
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS network_asset (
  asset_id         TEXT PRIMARY KEY,
  edge_id          TEXT NOT NULL,
  asset_type       TEXT NOT NULL CHECK (asset_type IN ('road', 'bridge', 'tunnel')),
  road_name        TEXT,
  length_m         REAL NOT NULL CHECK (length_m > 0),
  lanes            INTEGER NOT NULL CHECK (lanes > 0),
  speed_limit_ms   REAL NOT NULL CHECK (speed_limit_ms > 0),
  criticality      REAL NOT NULL DEFAULT 0.5 CHECK (criticality BETWEEN 0 AND 1),
  detour_km        REAL NOT NULL DEFAULT 0 CHECK (detour_km >= 0),
  replacement_cost REAL NOT NULL DEFAULT 0 CHECK (replacement_cost >= 0),
  build_year       INTEGER
);
CREATE INDEX IF NOT EXISTS idx_asset_edge ON network_asset (edge_id);
CREATE INDEX IF NOT EXISTS idx_asset_type ON network_asset (asset_type);

-- ---------------------------------------------------------------------------
-- 边健康（核心表；由触发器维护，不由 Python 直接写）
--   lanes / length_m 刻意冗余在此表，使 uptime 可在单表内算出（ADR-0001）。
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS edge_health (
  edge_id          TEXT PRIMARY KEY,
  lanes            INTEGER NOT NULL DEFAULT 1 CHECK (lanes > 0),
  length_m         REAL NOT NULL DEFAULT 0 CHECK (length_m >= 0),
  health           REAL NOT NULL DEFAULT 100.0 CHECK (health BETWEEN 0 AND 100),
  status           TEXT NOT NULL DEFAULT 'ok'
                     CHECK (status IN ('ok', 'degraded', 'restricted', 'failed', 'repair')),
  cumulative_esal  REAL NOT NULL DEFAULT 0 CHECK (cumulative_esal >= 0),
  cumulative_passes INTEGER NOT NULL DEFAULT 0,
  cumulative_trucks INTEGER NOT NULL DEFAULT 0,
  last_update_step INTEGER NOT NULL DEFAULT 0,
  effective_speed_ms REAL,
  closed_lanes     INTEGER NOT NULL DEFAULT 0 CHECK (closed_lanes >= 0),
  last_repair_step INTEGER
);

-- ---------------------------------------------------------------------------
-- 过车事实表（append-only）：每一行 = 一次「车辆通过某条边」
--   写入后由 002_triggers.sql 的触发器扣减 edge_health。
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS passage_event (
  event_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id       TEXT NOT NULL REFERENCES sim_run(run_id) ON DELETE CASCADE,
  step         INTEGER NOT NULL,
  veh_id       TEXT NOT NULL,
  vclass       TEXT NOT NULL,
  weight_t     REAL NOT NULL CHECK (weight_t > 0),
  edge_id      TEXT NOT NULL REFERENCES edge_health(edge_id),
  speed_ms     REAL NOT NULL DEFAULT 0,
  damage_delta REAL NOT NULL CHECK (damage_delta >= 0)
);
CREATE INDEX IF NOT EXISTS idx_passage_edge_step ON passage_event (edge_id, step);
CREATE INDEX IF NOT EXISTS idx_passage_run_step  ON passage_event (run_id, step);

-- ---------------------------------------------------------------------------
-- 健康度快照（预测的输入）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS edge_health_history (
  run_id  TEXT NOT NULL,
  step    INTEGER NOT NULL,
  edge_id TEXT NOT NULL,
  health  REAL NOT NULL,
  status  TEXT NOT NULL,
  PRIMARY KEY (run_id, step, edge_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_history_edge_step
  ON edge_health_history (run_id, edge_id, step);

-- ---------------------------------------------------------------------------
-- 状态/动作事件：触发器记录「归零→close」，执行器记录 warn / speed_limit / reopen
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS failure_event (
  failure_id         INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id             TEXT NOT NULL,
  step               INTEGER NOT NULL,
  edge_id            TEXT NOT NULL,
  action             TEXT NOT NULL
                       CHECK (action IN ('warn', 'speed_limit', 'close', 'reopen')),
  health_before      REAL NOT NULL,
  effective_speed_ms REAL,
  displaced_vehicles INTEGER
);
CREATE INDEX IF NOT EXISTS idx_failure_run ON failure_event (run_id, step);

-- ---------------------------------------------------------------------------
-- 处治目录（从 config/maintenance.yaml -> treatments 灌入，供调度 SQL 计算成本）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS treatment_catalog (
  treatment         TEXT PRIMARY KEY
                      CHECK (treatment IN ('patch', 'rehab', 'rebuild')),
  health_gain       REAL NOT NULL CHECK (health_gain > 0),
  cost_per_m        REAL NOT NULL CHECK (cost_per_m > 0),
  duration_s        INTEGER NOT NULL CHECK (duration_s > 0),
  lanes_closed      INTEGER NOT NULL CHECK (lanes_closed >= 0),
  max_health_before REAL NOT NULL
);

-- ---------------------------------------------------------------------------
-- 养护工单：由调度器生成，由执行器推进 planned -> active -> done
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS work_order (
  order_id       INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id         TEXT NOT NULL,
  created_step   INTEGER NOT NULL,
  edge_id        TEXT NOT NULL,
  treatment      TEXT NOT NULL REFERENCES treatment_catalog(treatment),
  priority_score REAL NOT NULL,
  benefit_cost_ratio REAL,
  cost           REAL NOT NULL CHECK (cost >= 0),
  duration_s     INTEGER NOT NULL CHECK (duration_s > 0),
  planned_start  INTEGER,
  started_step   INTEGER,
  finished_step  INTEGER,
  status         TEXT NOT NULL DEFAULT 'planned'
                   CHECK (status IN ('planned', 'active', 'done', 'cancelled')),
  health_before  REAL,
  health_after   REAL
);
CREATE INDEX IF NOT EXISTS idx_order_run_status ON work_order (run_id, status);

-- ---------------------------------------------------------------------------
-- 预算窗口（调度器的约束）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS maintenance_budget (
  run_id       TEXT NOT NULL,
  window_start INTEGER NOT NULL,
  window_end   INTEGER NOT NULL,
  budget_total REAL NOT NULL CHECK (budget_total >= 0),
  spent        REAL NOT NULL DEFAULT 0 CHECK (spent >= 0),
  PRIMARY KEY (run_id, window_start)
) WITHOUT ROWID;

-- ---------------------------------------------------------------------------
-- 边交通量窗口（调度排序与 LCCA 的用户成本输入）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS edge_traffic_window (
  run_id       TEXT NOT NULL,
  window_start INTEGER NOT NULL,
  window_end   INTEGER NOT NULL,
  edge_id      TEXT NOT NULL,
  passes       INTEGER NOT NULL DEFAULT 0,
  truck_passes INTEGER NOT NULL DEFAULT 0,
  avg_speed_ms REAL,
  delay_s      REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (run_id, window_start, edge_id)
) WITHOUT ROWID;

-- ---------------------------------------------------------------------------
-- 成本台账：局方（agency_*）与用户（user_*），LCCA 的唯一输入
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS cost_ledger (
  cost_id   INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id    TEXT NOT NULL,
  step      INTEGER NOT NULL,
  edge_id   TEXT,
  cost_type TEXT NOT NULL CHECK (cost_type IN (
              'agency_routine', 'agency_repair', 'agency_rebuild',
              'user_delay', 'user_detour', 'user_voc')),
  amount    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cost_run_type ON cost_ledger (run_id, cost_type);

-- ---------------------------------------------------------------------------
-- 时间序列 KPI
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS kpi_timeseries (
  run_id           TEXT NOT NULL,
  step             INTEGER NOT NULL,
  network_uptime   REAL NOT NULL,
  health_variance  REAL NOT NULL,
  closed_lane_ratio REAL NOT NULL,
  mean_speed_ms    REAL,
  total_delay_s    REAL,
  PRIMARY KEY (run_id, step)
) WITHOUT ROWID;
