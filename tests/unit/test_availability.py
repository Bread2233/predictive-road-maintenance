"""车公里加权可用率（ADR-0021）：重放必须与 runner 记录的可用率一致。"""

from __future__ import annotations

import sqlite3

import pytest

from roadpms.analytics import availability as av
from roadpms.database import repo
from roadpms.database.connection import connect
from roadpms.database.migrate import apply_migrations


def _make_db(tmp_path, edges: dict[str, int]) -> sqlite3.Connection:
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "run.db"
    apply_migrations(path)
    con = connect(path)
    repo.seed_params(con, {"discount_rate": 0.05, "analysis_years": 20.0})
    repo.start_run(
        con,
        run_id="r1",
        scenario="unit-test",
        strategy="uniform",
        seed=42,
        step_length_s=1.0,
        config_hash="x",
    )
    repo.seed_edges(
        con, [{"edge_id": edge, "lanes": lanes, "length_m": 2000} for edge, lanes in edges.items()]
    )
    con.commit()
    return con


def _context(weights: dict[str, float]) -> av.AnalysisContext:
    return av.AnalysisContext(
        weights=weights,
        lanes_closed_by_status={"degraded": 0, "restricted": 0, "failed": 2},
        allow_full_closure=False,
    )


def _snapshot(con: sqlite3.Connection, step: int) -> None:
    repo.snapshot_health(con, "r1", step)


def _kpi(con: sqlite3.Connection, step: int, uptime: float) -> None:
    repo.insert_kpi(
        con,
        "r1",
        step,
        {"network_uptime": uptime, "health_variance": 0.0, "closed_lane_ratio": 1.0 - uptime},
    )


def test_lane_weighted_replay_matches_recorded_uptime(tmp_path) -> None:
    """重放出的车道等权可用率必须等于 kpi_timeseries 记录值（偏差 0）。"""
    con = _make_db(tmp_path, {"I_0": 3, "I_1": 3})
    con.execute("UPDATE edge_health SET health = 0, status = 'failed' WHERE edge_id = 'I_0'")
    for step in (300, 600):
        _snapshot(con, step)
        _kpi(con, step, 1.0 - 2 / 6)
    ctx = _context({"I_0": 445.0, "I_1": 445.0})

    assert av.uptime_pct(con, ctx, weighted=False) == pytest.approx(100.0 * (1 - 2 / 6))
    assert av.lane_weighted_deviation(con, ctx) == pytest.approx(0.0, abs=1e-9)


def test_traffic_weighted_uptime_punishes_busy_edge_more(tmp_path) -> None:
    """封的是忙边时，车公里口径比车道等权更低；封闲边则相反。"""
    ctx = _context({"I_0": 445.0, "I_1": 220.0})

    busy = _make_db(tmp_path / "busy", {"I_0": 3, "I_1": 3})
    busy.execute("UPDATE edge_health SET health = 0, status = 'failed' WHERE edge_id = 'I_0'")
    for step in (300, 600):
        _snapshot(busy, step)
        _kpi(busy, step, 1 - 2 / 6)

    quiet = _make_db(tmp_path / "quiet", {"I_0": 3, "I_1": 3})
    quiet.execute("UPDATE edge_health SET health = 0, status = 'failed' WHERE edge_id = 'I_1'")
    for step in (300, 600):
        _snapshot(quiet, step)
        _kpi(quiet, step, 1 - 2 / 6)

    lane = 100.0 * (1 - 2 / 6)
    busy_vkt = 100.0 * (1 - 2 * 445.0 / (3 * 445.0 + 3 * 220.0))
    quiet_vkt = 100.0 * (1 - 2 * 220.0 / (3 * 445.0 + 3 * 220.0))

    assert av.uptime_pct(busy, ctx, weighted=False) == pytest.approx(lane)
    assert av.uptime_pct(quiet, ctx, weighted=False) == pytest.approx(lane)
    assert av.uptime_pct(busy, ctx) == pytest.approx(busy_vkt)
    assert av.uptime_pct(quiet, ctx) == pytest.approx(quiet_vkt)
    assert busy_vkt < lane < quiet_vkt


def test_repair_work_zone_counts_as_closed_lanes(tmp_path) -> None:
    """施工占道也要算进封道数，且最多封到 lanes−1（ADR-0015）。"""
    con = _make_db(tmp_path, {"I_0": 3})
    con.execute(
        "INSERT INTO work_order (run_id, created_step, edge_id, treatment, priority_score, "
        "cost, duration_s, planned_start, started_step, finished_step, status) "
        "VALUES ('r1', 60, 'I_0', 'rebuild', 1.0, 1.0, 14400, 60, 60, 14460, 'done')"
    )
    for step in (300, 600):
        _snapshot(con, step)
        # rebuild 目录里是 3 条，但 allow_full_closure=false → 只封 2 条。
        _kpi(con, step, 1 - 2 / 3)
    ctx = _context({"I_0": 445.0})

    assert av.uptime_pct(con, ctx, weighted=False) == pytest.approx(100.0 * (1 - 2 / 3))
    assert av.lane_weighted_deviation(con, ctx) == pytest.approx(0.0, abs=1e-9)


def test_missing_weights_raises(tmp_path) -> None:
    """权重缺边时宁可报错，也不要静默按 0 加权。"""
    con = _make_db(tmp_path, {"I_0": 3, "I_1": 3})
    _snapshot(con, 300)
    _kpi(con, 300, 1.0)
    with pytest.raises(ValueError):
        av.uptime_pct(con, _context({"I_0": 445.0}))


def test_no_kpi_returns_none(tmp_path) -> None:
    con = _make_db(tmp_path, {"I_0": 3})
    assert av.uptime_pct(con, _context({"I_0": 445.0})) is None


def test_default_context_matches_scenario() -> None:
    """默认上下文取计划过边数（2.02×）与 failed=2 车道。"""
    ctx = av.default_context()
    assert ctx.lanes_closed_by_status["failed"] == 2
    assert av.weight_spread(ctx) == pytest.approx(2.02, abs=0.01)
    assert sum(ctx.weights.values()) == pytest.approx(10_000.0)
