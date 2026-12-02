"""数据库契约测试：schema、触发器、视图、预测与调度 SQL。

这些测试是"决策的可执行形式"——如果谁改了 SQL 语义，这里会先炸。
"""

from __future__ import annotations

import pytest

from roadpms.common.types import Passage
from roadpms.database import repo
from roadpms.database.connection import connect
from roadpms.database.migrate import apply_migrations

EXPECTED_TABLES = {
    "schema_migrations",
    "sim_param",
    "sim_run",
    "network_asset",
    "edge_health",
    "passage_event",
    "edge_health_history",
    "failure_event",
    "treatment_catalog",
    "work_order",
    "maintenance_budget",
    "edge_traffic_window",
    "cost_ledger",
    "kpi_timeseries",
}
EXPECTED_VIEWS = {
    "v_edge_risk",
    "v_top5_at_risk",
    "v_maintenance_candidates",
    "v_network_uptime",
    "v_run_summary",
}


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "run.db"
    apply_migrations(path)
    con = connect(path)
    _bootstrap(con)
    yield con
    con.close()


def _bootstrap(con, run_id: str = "R1") -> None:
    repo.seed_params(
        con,
        {
            "health_degraded_band": 50,
            "health_restricted_band": 25,
            "health_failed_band": 0,
        },
    )
    repo.start_run(
        con,
        run_id=run_id,
        scenario="unit-test",
        strategy="priority_preventive",
        seed=42,
        step_length_s=1.0,
        config_hash="deadbeef",
    )
    repo.seed_edges(
        con,
        [
            {"edge_id": "I_0", "lanes": 3, "length_m": 2000},
            {"edge_id": "I_1", "lanes": 3, "length_m": 2000},
        ],
    )
    con.execute(
        """
        INSERT INTO network_asset
            (asset_id, edge_id, asset_type, road_name, length_m, lanes,
             speed_limit_ms, criticality, detour_km, replacement_cost)
        VALUES ('BR-01', 'I_0', 'bridge', 'Ring Bridge 01', 2000, 3, 27.8, 0.90, 5.0, 104000000)
        """
    )
    con.commit()


def _pass(con, *, step: int, edge_id: str, damage: float, vclass: str = "truck") -> None:
    repo.insert_passages(
        con,
        "R1",
        [
            Passage(
                step=step,
                veh_id=f"veh_{step}",
                vclass=vclass,
                weight_t=26.0,
                edge_id=edge_id,
                speed_ms=25.0,
                damage_delta=damage,
            )
        ],
    )
    con.commit()


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------
def test_migrations_create_expected_objects(db) -> None:
    tables = {
        row["name"]
        for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    views = {
        row["name"] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'view'")
    }
    triggers = {
        row["name"]
        for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    }
    assert EXPECTED_TABLES <= tables
    assert EXPECTED_VIEWS <= views
    assert {"trg_passage_damage", "trg_work_order_done_cost"} <= triggers


def test_migrations_are_idempotent(tmp_path) -> None:
    path = tmp_path / "idem.db"
    assert apply_migrations(path) != []
    assert apply_migrations(path) == []


# ---------------------------------------------------------------------------
# 触发器：过车 → 扣血 → 分级 → 失效（这就是"数据库驱动的累积损伤"）
# ---------------------------------------------------------------------------
def test_passage_reduces_health_via_trigger(db) -> None:
    _pass(db, step=10, edge_id="I_0", damage=60.0)
    row = db.execute("SELECT health, status, cumulative_passes FROM edge_health WHERE edge_id='I_0'").fetchone()
    assert row["health"] == pytest.approx(40.0)
    assert row["status"] == "degraded"
    assert row["cumulative_passes"] == 1


def test_health_is_clamped_at_zero_and_failure_is_logged_once(db) -> None:
    _pass(db, step=10, edge_id="I_0", damage=99.0)
    assert db.execute("SELECT health FROM edge_health WHERE edge_id='I_0'").fetchone()[0] == pytest.approx(1.0)

    _pass(db, step=11, edge_id="I_0", damage=50.0)  # 越过 0
    row = db.execute("SELECT health, status FROM edge_health WHERE edge_id='I_0'").fetchone()
    assert row["health"] == pytest.approx(0.0)
    assert row["status"] == "failed"
    assert db.execute(
        "SELECT COUNT(*) FROM failure_event WHERE edge_id='I_0' AND action='close'"
    ).fetchone()[0] == 1

    _pass(db, step=12, edge_id="I_0", damage=50.0)  # 继续过车，不应重复记失效
    assert db.execute(
        "SELECT COUNT(*) FROM failure_event WHERE edge_id='I_0' AND action='close'"
    ).fetchone()[0] == 1


def test_truck_counter_only_counts_heavy_classes(db) -> None:
    _pass(db, step=1, edge_id="I_1", damage=1.0, vclass="truck")
    _pass(db, step=2, edge_id="I_1", damage=0.01, vclass="passenger")
    row = db.execute(
        "SELECT cumulative_passes, cumulative_trucks FROM edge_health WHERE edge_id='I_1'"
    ).fetchone()
    assert row["cumulative_passes"] == 2
    assert row["cumulative_trucks"] == 1


def test_passage_requires_existing_edge(db) -> None:
    import sqlite3

    with pytest.raises(sqlite3.IntegrityError):
        _pass(db, step=1, edge_id="NOPE", damage=1.0)


# ---------------------------------------------------------------------------
# 预测：Top-N 风险边（纯 SQL 回归外推）
# ---------------------------------------------------------------------------
def _seed_declining_history(con) -> None:
    history = [
        ("I_0", [(0, 90.0), (60, 80.0), (120, 70.0)]),   # -1/6 点/步 → 420 步后归零
        ("I_1", [(0, 95.0), (60, 94.0), (120, 93.0)]),   # -1/60 点/步 → 5580 步后归零
    ]
    for edge_id, points in history:
        con.executemany(
            "INSERT INTO edge_health_history (run_id, step, edge_id, health, status) "
            "VALUES ('R1', ?, ?, ?, 'ok')",
            [(step, edge_id, health) for step, health in points],
        )
        con.execute(
            "UPDATE edge_health SET health = ? WHERE edge_id = ?", (points[-1][1], edge_id)
        )
    con.commit()


def test_forecast_ranks_by_time_to_failure(db) -> None:
    _seed_declining_history(db)
    rows = repo.forecast(db, run_id="R1", k_samples=3, horizon_steps=10000, limit=5)
    assert [row["edge_id"] for row in rows] == ["I_0", "I_1"]
    assert rows[0]["steps_to_failure"] == pytest.approx(420.0, rel=1e-3)
    assert rows[1]["steps_to_failure"] == pytest.approx(5580.0, rel=1e-3)


def test_forecast_respects_horizon(db) -> None:
    _seed_declining_history(db)
    rows = repo.forecast(db, run_id="R1", k_samples=3, horizon_steps=1000, limit=5)
    assert [row["edge_id"] for row in rows] == ["I_0"]


def test_forecast_skips_improving_or_flat_edges(db) -> None:
    db.executemany(
        "INSERT INTO edge_health_history (run_id, step, edge_id, health, status) "
        "VALUES ('R1', ?, 'I_0', ?, 'ok')",
        [(0, 50.0), (60, 60.0), (120, 70.0)],
    )
    db.commit()
    assert repo.forecast(db, run_id="R1", k_samples=3, horizon_steps=10000) == []


def test_top5_view_is_consistent_with_forecast(db) -> None:
    _seed_declining_history(db)
    view_rows = [dict(r) for r in db.execute("SELECT * FROM v_top5_at_risk")]
    assert len(view_rows) == 2
    assert view_rows[0]["edge_id"] == "I_0"


def test_renewal_backlog_prices_failed_edges(db) -> None:
    """期末续建负债：仍 health = 0 的边按 rebuild 单价计价（ADR-0017）。"""
    db.execute("UPDATE edge_health SET health = 0.0, status = 'failed' WHERE edge_id = 'I_0'")
    db.commit()

    row = repo.renewal_backlog(db)
    assert row["failed_edges"] == 1
    # 2,000 m × rebuild 1,800/m
    assert row["rebuild_liability"] == pytest.approx(2000 * 1800)
    assert row["network_km"] == pytest.approx(4.0)


def test_renewal_backlog_is_zero_when_nothing_failed(db) -> None:
    row = repo.renewal_backlog(db)
    assert row["failed_edges"] == 0
    assert row["rebuild_liability"] == pytest.approx(0.0)


def test_forecast_shows_already_failed_edges(db) -> None:
    """health = 0 的边必须出现在榜上（旧版用 health > 0 把它们藏了）。"""
    db.executemany(
        "INSERT INTO edge_health_history (run_id, step, edge_id, health, status) "
        "VALUES ('R1', ?, 'I_0', ?, 'failed')",
        [(0, 40.0), (60, 20.0), (120, 0.0)],
    )
    db.commit()
    rows = repo.forecast(db, run_id="R1", k_samples=3, horizon_steps=1000, limit=5)
    assert [row["edge_id"] for row in rows] == ["I_0"]
    assert rows[0]["risk_kind"] == "failed"
    assert rows[0]["steps_to_failure"] == 0.0


def test_forecast_uses_traffic_rate_when_slope_is_flat(db) -> None:
    """平台段（斜率恰好 0）不能推出"永不失效"——用长期车流损伤速率兜底（ADR-0016）。"""
    db.executemany(
        "INSERT INTO edge_health_history (run_id, step, edge_id, health, status) "
        "VALUES ('R1', ?, 'I_0', 5.0, 'ok')",
        [(0,), (60,), (120,)],
    )
    # 先以 0 损伤插入（避开扣血触发器），再改成累计 60 点 / 120 步 = 0.5 点/步
    db.execute(
        "INSERT INTO passage_event "
        "(run_id, step, veh_id, vclass, weight_t, edge_id, speed_ms, damage_delta) "
        "VALUES ('R1', 120, 'v1', 'truck', 26.0, 'I_0', 25.0, 0.0)"
    )
    db.execute("UPDATE passage_event SET damage_delta = 60.0 WHERE veh_id = 'v1'")
    db.commit()

    rows = repo.forecast(db, run_id="R1", k_samples=3, horizon_steps=1000)
    assert rows and rows[0]["rate_source"] == "traffic"
    assert rows[0]["steps_to_failure"] == pytest.approx(10.0, rel=1e-6)


def test_forecast_evaluation_scores_a_textbook_decline(db) -> None:
    """回放评估器本身要能算对：一条线性下滑的边，失效前必须被预警。"""
    db.executemany(
        "INSERT INTO edge_health_history (run_id, step, edge_id, health, status) "
        "VALUES ('R1', ?, 'I_0', ?, 'ok')",
        [(step, 100.0 - step / 6.0) for step in range(0, 601, 60)],
    )
    db.execute(
        "INSERT INTO failure_event (run_id, step, edge_id, action, health_before) "
        "VALUES ('R1', 600, 'I_0', 'close', 0.0)"
    )
    db.commit()

    from roadpms.analytics.forecast_eval import evaluate_forecast

    score = evaluate_forecast(
        db, "R1", horizon_steps=1000, k_samples=3, limit=5, stride_steps=60
    )
    assert score.actual_total > 0
    assert score.hits > 0
    assert score.recall >= 0.85
    assert score.median_lead_steps is not None and score.median_lead_steps > 0


# ---------------------------------------------------------------------------
# 调度：优先级 + 处治选择 + 收益成本比
# ---------------------------------------------------------------------------
def _seed_traffic(con, *, passes: int = 500, trucks: int = 100) -> None:
    repo.insert_traffic_window(
        con,
        "R1",
        window_start=0,
        window_end=3600,
        rows=[
            {"edge_id": "I_0", "passes": passes, "truck_passes": trucks, "avg_speed_ms": 24.0},
            {"edge_id": "I_1", "passes": passes // 5, "truck_passes": trucks // 5, "avg_speed_ms": 26.0},
        ],
    )
    con.commit()


def test_priority_weighs_traffic_and_health(db) -> None:
    _seed_traffic(db)
    db.execute("UPDATE edge_health SET health = 20 WHERE edge_id = 'I_0'")
    db.execute("UPDATE edge_health SET health = 45 WHERE edge_id = 'I_1'")
    db.commit()

    scores = {
        row["edge_id"]: row["priority_score"]
        for row in db.execute("SELECT edge_id, priority_score FROM v_maintenance_candidates")
    }
    # I_0 同时"更差（20 < 45）"且"流量更高（500 > 100）"，优先级必须胜出
    assert scores["I_0"] > scores["I_1"]


def test_scheduler_selects_heavy_treatment_for_failed_edge(db) -> None:
    _seed_traffic(db)
    db.execute("UPDATE edge_health SET health = 3 WHERE edge_id = 'I_0'")
    db.commit()

    rows = repo.scheduler_candidates(db, min_health_to_repair=55.0, delay_value_per_pass=1.0)
    by_edge = {row["edge_id"]: row for row in rows}
    assert by_edge["I_0"]["treatment"] == "rebuild"      # health <= 5
    assert by_edge["I_0"]["repair_cost"] == pytest.approx(1800.0 * 2000.0)
    assert by_edge["I_0"]["benefit_cost_ratio"] > 0


def test_expected_loss_does_not_skip_failed_edge_for_a_busier_healthy_one(db) -> None:
    """回归 A3 的"挑肥拣瘦"：收益/成本比会把 0 分的闲边排到 50 分的忙边之后。

    实测（seed 42）：A3 用 benefit_cost 时给 health≈53 的边反复打补丁，同时 10 条
    边一路烂到 0 —— 因为 rebuild 要 3.6M，比值永远输给 240k 的 patch。预算实际
    从不绑定（每窗口 2.8M < 4M），除以成本等于优化一个松弛约束。
    expected_loss 只看「健康缺口 × 流量」，失效边必须排在前面（ADR-0014）。
    """
    repo.insert_traffic_window(
        db,
        "R1",
        window_start=0,
        window_end=3600,
        rows=[
            {"edge_id": "I_0", "passes": 500, "truck_passes": 100, "avg_speed_ms": 24.0},
            {"edge_id": "I_1", "passes": 300, "truck_passes": 60, "avg_speed_ms": 24.0},
        ],
    )
    db.execute("UPDATE edge_health SET health = 0 WHERE edge_id = 'I_1'")   # 闲边已失效
    db.execute("UPDATE edge_health SET health = 50 WHERE edge_id = 'I_0'")  # 忙边还健康
    db.commit()

    by_ratio = repo.scheduler_candidates(
        db, run_id="R1", selection="benefit_cost", delay_value_per_pass=0.2
    )
    by_loss = repo.scheduler_candidates(
        db, run_id="R1", selection="expected_loss", delay_value_per_pass=0.2
    )

    assert by_ratio[0]["edge_id"] == "I_0", "旧口径应复现：便宜的补丁排在失效边前面"
    assert by_loss[0]["edge_id"] == "I_1", "新口径必须先把失效边排进来"


def test_scheduler_patch_for_midlife_edge(db) -> None:
    _seed_traffic(db)
    db.execute("UPDATE edge_health SET health = 40 WHERE edge_id = 'I_0'")
    db.commit()
    rows = repo.scheduler_candidates(db, min_health_to_repair=55.0, delay_value_per_pass=1.0)
    assert rows[0]["treatment"] == "patch"
    assert rows[0]["repair_cost"] == pytest.approx(120.0 * 2000.0)


# ---------------------------------------------------------------------------
# KPI 与成本台账
# ---------------------------------------------------------------------------
def test_kpi_snapshot_uses_capacity_weighting(db) -> None:
    db.execute("UPDATE edge_health SET health = 70 WHERE edge_id = 'I_0'")
    db.execute("UPDATE edge_health SET health = 93, closed_lanes = 3 WHERE edge_id = 'I_1'")
    db.commit()

    kpi = repo.kpi_snapshot(db)
    assert kpi["edges"] == 2
    assert kpi["network_uptime"] == pytest.approx(0.5)      # 3/6 车道被占
    assert kpi["mean_health"] == pytest.approx(81.5)
    assert kpi["health_variance"] == pytest.approx(132.25)


def test_finished_work_order_applies_gain_and_writes_cost(db) -> None:
    """完工 = 加血（增量来自处治目录）+ 记局方成本，两者都不由 Python 传值。"""
    db.execute("UPDATE edge_health SET health = 40 WHERE edge_id = 'I_0'")
    db.execute(
        """
        INSERT INTO work_order
            (run_id, created_step, edge_id, treatment, priority_score, cost, duration_s,
             planned_start, started_step, status)
        VALUES ('R1', 0, 'I_0', 'patch', 0.5, 1000.0, 900, 0, 0, 'active')
        """
    )
    db.commit()

    finished = repo.finish_due_orders(db, "R1", 900)
    db.commit()

    assert [row["edge_id"] for row in finished] == ["I_0"]
    assert finished[0]["health_after"] == pytest.approx(65.0)   # 40 + patch.health_gain
    row = db.execute(
        "SELECT cost_type, amount FROM cost_ledger WHERE edge_id = 'I_0'"
    ).fetchone()
    assert row["cost_type"] == "agency_repair"
    assert row["amount"] == pytest.approx(1000.0)
    assert repo.run_summary(db)[0]["repairs_done"] == 1


# ---------------------------------------------------------------------------
# DAO 便利函数
# ---------------------------------------------------------------------------
def test_snapshot_health_is_upsert(db) -> None:
    repo.snapshot_health(db, "R1", 0)
    db.execute("UPDATE edge_health SET health = 42 WHERE edge_id = 'I_0'")
    repo.snapshot_health(db, "R1", 0)  # 同一步重写不应报错
    db.commit()
    value = db.execute(
        "SELECT health FROM edge_health_history WHERE run_id='R1' AND step=0 AND edge_id='I_0'"
    ).fetchone()[0]
    assert value == pytest.approx(42.0)
    assert db.execute("SELECT COUNT(*) FROM edge_health_history").fetchone()[0] == 2
