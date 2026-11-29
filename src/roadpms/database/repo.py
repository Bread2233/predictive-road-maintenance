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
) -> list[dict[str, Any]]:
    resolved_run = run_id or latest_run(con)
    if resolved_run is None:
        return []
    params = {
        "run_id": resolved_run,
        "k_samples": int(k_samples or get_param(con, "forecast_k_samples", 10)),
        "horizon_steps": int(horizon_steps or get_param(con, "forecast_horizon_steps", 1000)),
        "limit": int(limit),
    }
    return _rows(con.execute(load_sql("forecast.sql"), params))


def scheduler_candidates(
    con: sqlite3.Connection,
    *,
    min_health_to_repair: float = 55.0,
    delay_value_per_pass: float = 0.05,
    selection: str = "benefit_cost",
    limit: int = 20,
) -> list[dict[str, Any]]:
    """派工候选。排序口径由 :selection 决定（见 scheduler.sql）。

    selection='benefit_cost'          收益/成本比降序（priority_preventive）
    selection='lowest_health_first'   健康度升序（uniform）
    """
    if selection not in ("benefit_cost", "lowest_health_first"):
        raise ValueError(f"未知 selection={selection!r}")
    return _rows(
        con.execute(
            load_sql("scheduler.sql"),
            {
                "min_health_to_repair": float(min_health_to_repair),
                "delay_value_per_pass": float(delay_value_per_pass),
                "selection": selection,
                "limit": int(limit),
            },
        )
    )


def kpi_snapshot(con: sqlite3.Connection) -> dict[str, Any]:
    row = con.execute(load_sql("kpi.sql")).fetchone()
    return dict(row) if row else {}


def run_summary(con: sqlite3.Connection) -> list[dict[str, Any]]:
    return _rows(con.execute(load_sql("run_summary.sql")))


# ---------------------------------------------------------------------------
# 工单
# ---------------------------------------------------------------------------
def insert_work_order(
    con: sqlite3.Connection,
    *,
    run_id: str,
    created_step: int,
    candidate: Mapping[str, Any],
) -> int:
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
            created_step,
            candidate.get("health"),
        ),
    )
    return int(cursor.lastrowid)


def complete_work_order(
    con: sqlite3.Connection, order_id: int, *, finished_step: int, health_after: float
) -> None:
    con.execute(
        """
        UPDATE work_order
           SET status = 'done', finished_step = ?, health_after = ?
         WHERE order_id = ?
        """,
        (finished_step, health_after, order_id),
    )
