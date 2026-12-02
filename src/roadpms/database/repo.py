"""DAO：把 SQL 文件与表操作收敛到一处。

设计约束：
* 除 ``edge_health`` 的运行态字段（限速/封道/状态）外，Python **不直接扣血**；
  健康度只能由 ``passage_event`` 插入经触发器修改。
* 所有"决策查询"都读 ``database/sql/*.sql``，不在 Python 里拼 WHERE 条件树。
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from roadpms.common.paths import SQL_DIR
from roadpms.common.types import Passage

_SQL_CACHE: dict[str, str] = {}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_sql(name: str, *, sql_dir: str | Path = SQL_DIR) -> str:
    """读取并缓存 SQL 片段（``forecast.sql`` 等）。"""
    if name not in _SQL_CACHE:
        path = Path(sql_dir) / name
        if not path.exists():
            raise FileNotFoundError(f"SQL 片段不存在：{path}")
        _SQL_CACHE[name] = path.read_text(encoding="utf-8")
    return _SQL_CACHE[name]


def _rows(cursor: sqlite3.Cursor) -> list[dict[str, Any]]:
    return [dict(row) for row in cursor.fetchall()]


# ---------------------------------------------------------------------------
# 参数 / 目录种子
# ---------------------------------------------------------------------------
def get_param(con: sqlite3.Connection, key: str, default: Any = None, *, cast=float) -> Any:
    try:
        row = con.execute("SELECT value FROM sim_param WHERE key = ?", (key,)).fetchone()
    except sqlite3.OperationalError:
        return default
    if row is None:
        return default
    value = row["value"]
    return cast(value) if cast is not None else value


def seed_params(con: sqlite3.Connection, values: Mapping[str, Any]) -> None:
    """把 config 里的阈值/权重镜像进 sim_param，供触发器与视图读取。"""
    con.executemany(
        """
        INSERT INTO sim_param (key, value, note) VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        [(k, str(v), None) for k, v in values.items()],
    )
    con.commit()


def seed_treatments(con: sqlite3.Connection, treatments: Mapping[str, Mapping[str, Any]]) -> None:
    con.executemany(
        """
        INSERT INTO treatment_catalog
            (treatment, health_gain, cost_per_m, duration_s, lanes_closed, max_health_before)
        VALUES (:treatment, :health_gain, :cost_per_m, :duration_s, :lanes_closed, :max_health_before)
        ON CONFLICT(treatment) DO UPDATE SET
            health_gain       = excluded.health_gain,
            cost_per_m        = excluded.cost_per_m,
            duration_s        = excluded.duration_s,
            lanes_closed      = excluded.lanes_closed,
            max_health_before = excluded.max_health_before
        """,
        [{"treatment": name, **dict(cfg)} for name, cfg in treatments.items()],
    )
    con.commit()


def seed_edges(con: sqlite3.Connection, edges: Iterable[Mapping[str, Any]]) -> int:
    """初始化 edge_health 的静态字段（lane 数 / 长度），不重置已有健康度。"""
    payload = [
        {"edge_id": e["edge_id"], "lanes": int(e["lanes"]), "length_m": float(e["length_m"])}
        for e in edges
    ]
    con.executemany(
        """
        INSERT INTO edge_health (edge_id, lanes, length_m)
        VALUES (:edge_id, :lanes, :length_m)
        ON CONFLICT(edge_id) DO UPDATE SET
            lanes    = excluded.lanes,
            length_m = excluded.length_m
        """,
        payload,
    )
    con.commit()
    return len(payload)


def seed_assets(con: sqlite3.Connection, assets: Iterable[Mapping[str, Any]]) -> int:
    """登记桥/隧资产（网络重要性、绕行距离、重建单价——LCCA 的资产基准）。"""
    payload = [
        {
            "asset_id": a["asset_id"],
            "edge_id": a["edge_id"],
            "asset_type": a["asset_type"],
            "road_name": a.get("road_name"),
            "length_m": float(a["length_m"]),
            "lanes": int(a["lanes"]),
            "speed_limit_ms": float(a["speed_limit_ms"]),
            "criticality": float(a["criticality"]),
            "detour_km": float(a["detour_km"]),
            "replacement_cost": float(a["replacement_cost"]),
            "build_year": int(a["build_year"]) if a.get("build_year") is not None else None,
        }
        for a in assets
    ]
    if not payload:
        return 0
    con.executemany(
        """
        INSERT INTO network_asset
            (asset_id, edge_id, asset_type, road_name, length_m, lanes, speed_limit_ms,
             criticality, detour_km, replacement_cost, build_year)
        VALUES (:asset_id, :edge_id, :asset_type, :road_name, :length_m, :lanes,
                :speed_limit_ms, :criticality, :detour_km, :replacement_cost, :build_year)
        ON CONFLICT(asset_id) DO UPDATE SET
            edge_id          = excluded.edge_id,
            asset_type       = excluded.asset_type,
            road_name        = excluded.road_name,
            length_m         = excluded.length_m,
            lanes            = excluded.lanes,
            speed_limit_ms   = excluded.speed_limit_ms,
            criticality      = excluded.criticality,
            detour_km        = excluded.detour_km,
            replacement_cost = excluded.replacement_cost,
            build_year       = excluded.build_year
        """,
        payload,
    )
    con.commit()
    return len(payload)


# ---------------------------------------------------------------------------
# 运行生命周期
# ---------------------------------------------------------------------------
def start_run(
    con: sqlite3.Connection,
    *,
    run_id: str,
    scenario: str,
    strategy: str,
    seed: int | None,
    step_length_s: float,
    config_hash: str,
    params: Mapping[str, Any] | None = None,
    sumo_version: str | None = None,
    git_commit: str | None = None,
    notes: str | None = None,
) -> None:
    con.execute(
        """
        INSERT INTO sim_run
            (run_id, scenario, strategy, seed, step_length_s, started_at,
             config_hash, params_json, git_commit, sumo_version, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            scenario,
            strategy,
            seed,
            step_length_s,
            utcnow(),
            config_hash,
            json.dumps(params or {}, ensure_ascii=False, default=str),
            git_commit,
            sumo_version,
            notes,
        ),
    )
    con.commit()


def finish_run(con: sqlite3.Connection, run_id: str, *, notes: str | None = None) -> None:
    con.execute(
        "UPDATE sim_run SET finished_at = ?, notes = COALESCE(?, notes) WHERE run_id = ?",
        (utcnow(), notes, run_id),
    )
    con.commit()


def latest_run(con: sqlite3.Connection) -> str | None:
    row = con.execute(
        "SELECT run_id FROM sim_run ORDER BY started_at DESC, rowid DESC LIMIT 1"
    ).fetchone()
    return row["run_id"] if row else None


# ---------------------------------------------------------------------------
# 事实写入
# ---------------------------------------------------------------------------
def insert_passages(
    con: sqlite3.Connection, run_id: str, passages: Iterable[Passage]
) -> int:
    rows = [
        (
            run_id,
            p.step,
            p.veh_id,
            p.vclass,
            p.weight_t,
            p.edge_id,
            p.speed_ms,
            p.damage_delta,
        )
        for p in passages
    ]
    if not rows:
        return 0
    con.executemany(
        """
        INSERT INTO passage_event
            (run_id, step, veh_id, vclass, weight_t, edge_id, speed_ms, damage_delta)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    return len(rows)


def record_action(
    con: sqlite3.Connection,
    run_id: str,
    *,
    step: int,
    edge_id: str,
    action: str,
    health_before: float,
    effective_speed_ms: float | None = None,
    displaced_vehicles: int | None = None,
) -> None:
    con.execute(
        """
        INSERT INTO failure_event
            (run_id, step, edge_id, action, health_before, effective_speed_ms, displaced_vehicles)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (run_id, step, edge_id, action, health_before, effective_speed_ms, displaced_vehicles),
    )


def set_edge_operational(
    con: sqlite3.Connection,
    edge_id: str,
    *,
    closed_lanes: int,
    speed_ms: float | None,
) -> None:
    con.execute(
        "UPDATE edge_health SET closed_lanes = ?, effective_speed_ms = ? WHERE edge_id = ?",
        (closed_lanes, speed_ms, edge_id),
    )


def snapshot_health(con: sqlite3.Connection, run_id: str, step: int) -> int:
    cursor = con.execute(
        """
        INSERT INTO edge_health_history (run_id, step, edge_id, health, status)
        SELECT ?, ?, edge_id, health, status FROM edge_health
        WHERE true
        ON CONFLICT(run_id, step, edge_id) DO UPDATE SET
            health = excluded.health,
            status = excluded.status
        """,
        (run_id, step),
    )
    return cursor.rowcount


def insert_traffic_window(
    con: sqlite3.Connection,
    run_id: str,
    *,
    window_start: int,
    window_end: int,
    rows: Sequence[Mapping[str, Any]],
) -> None:
    con.executemany(
        """
        INSERT OR REPLACE INTO edge_traffic_window
            (run_id, window_start, window_end, edge_id, passes, truck_passes, avg_speed_ms, delay_s)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                window_start,
                window_end,
                r["edge_id"],
                int(r.get("passes", 0)),
                int(r.get("truck_passes", 0)),
                r.get("avg_speed_ms"),
                float(r.get("delay_s", 0.0)),
            )
            for r in rows
        ],
    )


def insert_kpi(
    con: sqlite3.Connection, run_id: str, step: int, snapshot: Mapping[str, Any]
) -> None:
    con.execute(
        """
        INSERT OR REPLACE INTO kpi_timeseries
            (run_id, step, network_uptime, health_variance, closed_lane_ratio,
             mean_speed_ms, total_delay_s)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            step,
            float(snapshot["network_uptime"]),
            float(snapshot["health_variance"]),
            float(snapshot["closed_lane_ratio"]),
            snapshot.get("mean_speed_ms"),
            snapshot.get("total_delay_s"),
        ),
    )


# ---------------------------------------------------------------------------
# 决策查询（全部来自 sql/*.sql）
# ---------------------------------------------------------------------------
def forecast(
    con: sqlite3.Connection,
    *,
    run_id: str | None = None,
    k_samples: int | None = None,
    horizon_steps: int | None = None,
    limit: int = 5,
    as_of_step: int | None = None,
    include_failed: bool = True,
) -> list[dict[str, Any]]:
    """Top-N 风险边。

    ``as_of_step`` 只使用不晚于该步的快照（回放评估用；None = 全部历史）。
    ``include_failed=False`` 只返回尚未失效的预测（命中率评估用）。
    """
    resolved_run = run_id or latest_run(con)
    if resolved_run is None:
        return []
    params = {
        "run_id": resolved_run,
        "k_samples": int(k_samples or get_param(con, "forecast_k_samples", 10)),
        "horizon_steps": int(horizon_steps or get_param(con, "forecast_horizon_steps", 1000)),
        "limit": int(limit),
        "as_of_step": int(as_of_step if as_of_step is not None else 2_147_483_647),
        "include_failed": 1 if include_failed else 0,
    }
    return _rows(con.execute(load_sql("forecast.sql"), params))


def scheduler_candidates(
    con: sqlite3.Connection,
    *,
    run_id: str | None = None,
    min_health_to_repair: float = 55.0,
    delay_value_per_pass: float = 0.05,
    selection: str = "expected_loss",
    limit: int = 20,
) -> list[dict[str, Any]]:
    """派工候选。排序口径由 :selection 决定（见 scheduler.sql）。

    selection='expected_loss'         健康缺口 × 流量 降序（priority_preventive，ADR-0014）
    selection='benefit_cost'          收益/成本比降序（仅作诊断，会回避大修）
    selection='lowest_health_first'   健康度升序（uniform）

    ``run_id`` 用来排除**已有未完工工单**的边。不排除的话，每个窗口都会把同一条
    边再派一次，预算被同一处工位反复吃掉——A1（reactive）会因此永远修不完，
    看起来像"反应式没用"，其实是调度器重复下单。
    """
    if selection not in ("expected_loss", "benefit_cost", "lowest_health_first"):
        raise ValueError(f"未知 selection={selection!r}")
    return _rows(
        con.execute(
            load_sql("scheduler.sql"),
            {
                "run_id": run_id or latest_run(con) or "",
                "min_health_to_repair": float(min_health_to_repair),
                "delay_value_per_pass": float(delay_value_per_pass),
                "selection": selection,
                "limit": int(limit),
            },
        )
    )


def kpi_snapshot(con: sqlite3.Connection, run_id: str | None = None) -> dict[str, Any]:
    """单步 KPI。``run_id`` 用于取最近一个交通量窗口（延误/均速）。"""
    resolved = run_id or latest_run(con) or ""
    row = con.execute(load_sql("kpi.sql"), {"run_id": resolved}).fetchone()
    return dict(row) if row else {}


def run_summary(con: sqlite3.Connection) -> list[dict[str, Any]]:
    return _rows(con.execute(load_sql("run_summary.sql")))


def renewal_backlog(con: sqlite3.Connection) -> dict[str, Any]:
    """期末续建负债与资产存量指标（ADR-0017）。

    ``rebuild_liability`` 是窗口结束时仍 health = 0 的边的重建成本——它在
    ``cost_ledger`` 里没有记录（工单未完工），必须单独加进 LCC，否则
    "不修"会因为局方成本为 0 而显得最省。
    """
    rows = _rows(con.execute(load_sql("backlog.sql")))
    return rows[0] if rows else {}


# ---------------------------------------------------------------------------
# 工单：下发 → 开工 → 完工（executor 的 DB 侧原语）
# ---------------------------------------------------------------------------
def insert_work_order(
    con: sqlite3.Connection,
    *,
    run_id: str,
    created_step: int,
    candidate: Mapping[str, Any],
    start_delay_steps: int = 0,
) -> int:
    """下发一张工单。``planned_start`` 预留动员时间（见 scheduler.order_start_delay_s）。"""
    cursor = con.execute(
        """
        INSERT INTO work_order
            (run_id, created_step, edge_id, treatment, priority_score,
             benefit_cost_ratio, cost, duration_s, planned_start, health_before)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            created_step,
            candidate["edge_id"],
            candidate["treatment"],
            float(candidate["priority_score"]),
            candidate.get("benefit_cost_ratio"),
            float(candidate["repair_cost"]),
            int(candidate["duration_s"]),
            int(created_step) + int(start_delay_steps),
            candidate.get("health"),
        ),
    )
    return int(cursor.lastrowid)


def open_order_edges(con: sqlite3.Connection, run_id: str) -> set[str]:
    """已下发但未完工的边（防御性去重：SQL 已排除，这里再兜一层）。"""
    return {
        row[0]
        for row in con.execute(
            """
            SELECT DISTINCT edge_id FROM work_order
             WHERE run_id = ? AND status IN ('planned', 'active')
            """,
            (run_id,),
        )
    }


def open_order_count(con: sqlite3.Connection, run_id: str) -> int:
    """已占用施工队的工单数（planned + active）。

    产能的正确口径是**同时在场**，不是"每窗口下单数"：rebuild 工期 4 h 而窗口只有
    1 h，按"每窗口 3 单"执行会同时开 12 个工作面，等于凭空多出 9 支施工队。
    实测（修复前）A1 下发 8 个 rebuild 只完工 3 个——不是产能不足，是模型错了。
    """
    return int(
        con.execute(
            """
            SELECT COUNT(*) FROM work_order
             WHERE run_id = ? AND status IN ('planned', 'active')
            """,
            (run_id,),
        ).fetchone()[0]
    )


def active_repairs(con: sqlite3.Connection, run_id: str) -> dict[str, int]:
    """在修边 → 施工占道数（执行器用它和健康度动作取并集）。"""
    return {
        row["edge_id"]: int(row["lanes_closed"])
        for row in con.execute(
            """
            SELECT o.edge_id, COALESCE(t.lanes_closed, 0) AS lanes_closed
              FROM work_order o
              JOIN treatment_catalog t ON t.treatment = o.treatment
             WHERE o.run_id = ? AND o.status = 'active'
            """,
            (run_id,),
        )
    }


def edge_health_rows(con: sqlite3.Connection) -> list[dict[str, Any]]:
    return _rows(
        con.execute(
            """
            SELECT edge_id, lanes, health, status, closed_lanes, effective_speed_ms
              FROM edge_health ORDER BY edge_id
            """
        )
    )


def start_due_orders(con: sqlite3.Connection, run_id: str, step: int) -> list[dict[str, Any]]:
    """到达 planned_start 的工单 → active，边进入 'repair'（调度 SQL 会跳过它）。"""
    due = _rows(
        con.execute(
            """
            SELECT order_id, edge_id, treatment
              FROM work_order
             WHERE run_id = ? AND status = 'planned'
               AND COALESCE(planned_start, created_step) <= ?
             ORDER BY order_id
            """,
            (run_id, step),
        )
    )
    for order in due:
        con.execute(
            "UPDATE work_order SET status = 'active', started_step = ? WHERE order_id = ?",
            (step, order["order_id"]),
        )
        con.execute(
            "UPDATE edge_health SET status = 'repair' WHERE edge_id = ?", (order["edge_id"],)
        )
    return due


def finish_due_orders(con: sqlite3.Connection, run_id: str, step: int) -> list[dict[str, Any]]:
    """到达工期的工单 → done；健康度按 treatment_catalog.health_gain 恢复。

    修复量在 **SQL 里**加（不传 Python 算好的 health_after）：处治增量只存在于
    treatment_catalog，两处各存一份必然漂移。状态分级同理，重新用 sim_param 阈值算。
    """
    due = _rows(
        con.execute(
            """
            SELECT order_id, edge_id, treatment, duration_s,
                   COALESCE(started_step, planned_start, created_step) AS begin_step,
                   health_before
              FROM work_order
             WHERE run_id = ? AND status = 'active'
               AND COALESCE(started_step, planned_start, created_step) + duration_s <= ?
             ORDER BY order_id
            """,
            (run_id, step),
        )
    )
    finished: list[dict[str, Any]] = []
    for order in due:
        con.execute(
            """
            UPDATE work_order SET status = 'done', finished_step = ?
             WHERE order_id = ? AND status = 'active'
            """,
            (step, order["order_id"]),
        )
        # 1) 加健康度（增量来自处治目录）
        con.execute(
            """
            UPDATE edge_health
               SET health = MIN(100.0,
                                health + COALESCE((SELECT health_gain
                                                     FROM treatment_catalog
                                                    WHERE treatment = ?), 0.0)),
                   last_repair_step = ?
             WHERE edge_id = ?
            """,
            (order["treatment"], step, order["edge_id"]),
        )
        # 2) 重新分级（阈值来自 sim_param，与扣血触发器同口径）
        con.execute(
            """
            UPDATE edge_health
               SET status = CASE
                 WHEN health <= COALESCE((SELECT CAST(value AS REAL) FROM sim_param
                                           WHERE key = 'health_failed_band'), 0.0)
                   THEN 'failed'
                 WHEN health <= COALESCE((SELECT CAST(value AS REAL) FROM sim_param
                                           WHERE key = 'health_restricted_band'), 25.0)
                   THEN 'restricted'
                 WHEN health <= COALESCE((SELECT CAST(value AS REAL) FROM sim_param
                                           WHERE key = 'health_degraded_band'), 50.0)
                   THEN 'degraded'
                 ELSE 'ok'
               END
             WHERE edge_id = ?
            """,
            (order["edge_id"],),
        )
        health_after = con.execute(
            "SELECT health FROM edge_health WHERE edge_id = ?", (order["edge_id"],)
        ).fetchone()[0]
        con.execute(
            "UPDATE work_order SET health_after = ? WHERE order_id = ?",
            (float(health_after), order["order_id"]),
        )
        finished.append(
            {
                "order_id": int(order["order_id"]),
                "edge_id": order["edge_id"],
                "treatment": order["treatment"],
                "health_before": order["health_before"],
                "health_after": float(health_after),
            }
        )
    return finished


def record_budget_window(
    con: sqlite3.Connection,
    run_id: str,
    *,
    window_start: int,
    window_end: int,
    budget_total: float,
    spent: float,
) -> None:
    con.execute(
        """
        INSERT INTO maintenance_budget (run_id, window_start, window_end, budget_total, spent)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(run_id, window_start) DO UPDATE SET
            window_end   = excluded.window_end,
            budget_total = excluded.budget_total,
            spent        = excluded.spent
        """,
        (run_id, window_start, window_end, float(budget_total), float(spent)),
    )


def insert_cost(
    con: sqlite3.Connection,
    run_id: str,
    *,
    step: int,
    edge_id: str | None,
    cost_type: str,
    amount: float,
) -> None:
    """用户侧成本（局方成本由完工触发器写，避免双写）。"""
    if amount <= 0:
        return
    con.execute(
        "INSERT INTO cost_ledger (run_id, step, edge_id, cost_type, amount) VALUES (?, ?, ?, ?, ?)",
        (run_id, step, edge_id, cost_type, float(amount)),
    )


def order_stats(con: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    """工单口径：下发 / 完工 / 未完工。

    为什么必须单独报：rebuild 工期 4 h，而窗口只有 12 h。最后几小时下发的工单
    在本窗口内完不成，预防性养护会被"修了没修完"冤枉（.agent/STATE.md 老问题 3）。
    """
    rows = _rows(
        con.execute(
            """
            SELECT status, COUNT(*) AS n, COALESCE(SUM(cost), 0) AS cost
              FROM work_order WHERE run_id = ? GROUP BY status
            """,
            (run_id,),
        )
    )
    counts = {str(row["status"]): int(row["n"]) for row in rows}
    issued = sum(counts.values())
    done = counts.get("done", 0)
    return {
        "issued": issued,
        "done": done,
        "planned": counts.get("planned", 0),
        "active": counts.get("active", 0),
        "cancelled": counts.get("cancelled", 0),
        "completion_rate": (done / issued) if issued else None,
        "committed_cost": sum(float(row["cost"]) for row in rows),
    }
