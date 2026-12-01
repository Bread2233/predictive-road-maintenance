"""执行器：策略 → 工单 → 开工/完工 → 健康度与成本（P3 闭环）。

这些测试用真 SQLite（跑迁移），因为它们要验证的正是"决策是否真的落到了库里"：
触发器有没有扣血、完工有没有加血、预算有没有记、`repair` 状态会不会被过车覆盖。
"""

from __future__ import annotations

import pytest

from roadpms.common.config import load_config, load_strategy
from roadpms.common.types import Passage
from roadpms.database import repo
from roadpms.database.connection import connect
from roadpms.database.migrate import apply_migrations
from roadpms.maintenance import executor
from roadpms.maintenance.scheduler import (
    decide_window,
    plan_orders,
    policy_max_orders,
    policy_window_budget,
)


@pytest.fixture()
def con(tmp_path):
    path = tmp_path / "run.db"
    apply_migrations(path)
    db = connect(path)
    repo.seed_params(
        db,
        {
            "health_degraded_band": 50,
            "health_restricted_band": 25,
            "health_failed_band": 0,
        },
    )
    repo.start_run(
        db,
        run_id="R1",
        scenario="unit",
        strategy="priority_preventive",
        seed=42,
        step_length_s=1.0,
        config_hash="deadbeef",
    )
    repo.seed_edges(
        db,
        [
            {"edge_id": "I_0", "lanes": 3, "length_m": 2000},
            {"edge_id": "I_1", "lanes": 3, "length_m": 2000},
        ],
    )
    yield db
    db.close()


def candidate(
    edge_id: str,
    *,
    health: float = 40.0,
    cost: float = 240_000.0,
    treatment: str = "patch",
    duration: int = 900,
) -> dict:
    return {
        "edge_id": edge_id,
        "health": health,
        "repair_cost": cost,
        "priority_score": 0.5,
        "benefit_cost_ratio": 1.0,
        "treatment": treatment,
        "duration_s": duration,
        "lanes_closed": 1,
    }


def damage(con, *, edge_id: str = "I_0", amount: float = 10.0, step: int = 1) -> None:
    repo.insert_passages(
        con,
        "R1",
        [
            Passage(
                step=step,
                veh_id=f"v{step}",
                vclass="truck",
                weight_t=26.0,
                edge_id=edge_id,
                speed_ms=20.0,
                damage_delta=amount,
            )
        ],
    )


def health_of(con, edge_id: str = "I_0") -> float:
    return float(
        con.execute("SELECT health FROM edge_health WHERE edge_id = ?", (edge_id,)).fetchone()[0]
    )


def status_of(con, edge_id: str = "I_0") -> str:
    return str(
        con.execute("SELECT status FROM edge_health WHERE edge_id = ?", (edge_id,)).fetchone()[0]
    )


# ---------------------------------------------------------------------------
# 策略 → 预算 / 产能
# ---------------------------------------------------------------------------
def bundle(strategy: str):
    base = load_config(
        "config/scenario.yaml", "config/damage_model.yaml", "config/maintenance.yaml"
    )
    return base.merge({"policy": load_strategy(strategy).to_dict()})


def test_do_nothing_has_zero_budget_and_zero_crew() -> None:
    cfg = bundle("do_nothing")
    assert policy_window_budget(cfg) == 0.0
    assert policy_max_orders(cfg) == 0


def test_budget_comes_from_config_for_every_arm() -> None:
    maintenance = load_config("config/maintenance.yaml")
    per_window = maintenance.as_float("budget.per_window")
    crew = maintenance.as_int("budget.max_orders_per_window")
    for arm in ("reactive", "uniform", "priority_preventive"):
        cfg = bundle(arm)
        assert policy_window_budget(cfg) == pytest.approx(per_window)
        assert policy_max_orders(cfg) == crew


# ---------------------------------------------------------------------------
# 派工落库
# ---------------------------------------------------------------------------
def test_issue_orders_writes_orders_and_budget(con) -> None:
    plan = decide_window(
        [candidate("I_0"), candidate("I_1")],
        trigger="preventive",
        selection="benefit_cost",
        budget=1_000_000.0,
        max_orders=3,
    )
    ids = executor.issue_orders(
        con, "R1", step=3600, window_start=0, window_end=3600, plan=plan, start_delay_steps=600
    )
    con.commit()

    assert len(ids) == 2
    row = con.execute("SELECT * FROM maintenance_budget WHERE run_id='R1'").fetchone()
    assert row["budget_total"] == pytest.approx(1_000_000.0)
    assert row["spent"] == pytest.approx(480_000.0)
    starts = {
        r["edge_id"]: r["planned_start"] for r in con.execute("SELECT * FROM work_order")
    }
    assert starts == {"I_0": 4200, "I_1": 4200}  # created 3600 + 动员 600


def test_open_order_blocks_a_second_order_for_the_same_edge(con) -> None:
    first = decide_window(
        [candidate("I_0")],
        trigger="preventive",
        selection="benefit_cost",
        budget=1_000_000.0,
        max_orders=3,
    )
    executor.issue_orders(
        con, "R1", step=3600, window_start=0, window_end=3600, plan=first
    )
    con.commit()

    second = decide_window(
        [candidate("I_0")],
        trigger="preventive",
        selection="benefit_cost",
        budget=1_000_000.0,
        max_orders=3,
    )
    ids = executor.issue_orders(
        con, "R1", step=7200, window_start=3600, window_end=7200, plan=second
    )
    con.commit()

    assert ids == []
    assert con.execute("SELECT COUNT(*) FROM work_order").fetchone()[0] == 1


def test_do_nothing_records_a_zero_budget_window(con) -> None:
    plan = decide_window([], trigger="never", selection="none", budget=0.0, max_orders=0)
    executor.issue_orders(
        con, "R1", step=3600, window_start=0, window_end=3600, plan=plan
    )
    con.commit()
    row = con.execute("SELECT * FROM maintenance_budget").fetchone()
    assert row["budget_total"] == 0.0 and row["spent"] == 0.0


# ---------------------------------------------------------------------------
# 开工 / 完工
# ---------------------------------------------------------------------------
def test_tick_starts_order_and_marks_edge_as_repair(con) -> None:
    con.execute(
        """
        INSERT INTO work_order
            (run_id, created_step, edge_id, treatment, priority_score, cost, duration_s,
             planned_start, health_before)
        VALUES ('R1', 0, 'I_0', 'patch', 0.5, 240000.0, 900, 100, 40.0)
        """
    )
    con.commit()

    assert executor.tick(con, "R1", step=99).started == ()
    events = executor.tick(con, "R1", step=100)
    con.commit()

    assert events.started_edges == ["I_0"]
    assert status_of(con) == "repair"
    row = con.execute("SELECT status, started_step FROM work_order").fetchone()
    assert (row["status"], row["started_step"]) == ("active", 100)


def test_passage_damage_does_not_override_repair_status(con) -> None:
    """在修边被过车扣血时，状态必须仍是 'repair'，否则会被重复派工。"""
    con.execute("UPDATE edge_health SET status = 'repair' WHERE edge_id = 'I_0'")
    con.commit()

    damage(con, amount=10.0)
    con.commit()

    assert status_of(con) == "repair"
    assert health_of(con) == pytest.approx(90.0)


def test_finish_order_applies_catalog_gain_and_records_cost(con) -> None:
    con.execute("UPDATE edge_health SET health = 40 WHERE edge_id = 'I_0'")
    con.execute(
        """
        INSERT INTO work_order
            (run_id, created_step, edge_id, treatment, priority_score, cost, duration_s,
             planned_start, started_step, status, health_before)
        VALUES ('R1', 0, 'I_0', 'patch', 0.5, 240000.0, 900, 0, 0, 'active', 40.0)
        """
    )
    con.commit()

    finished = executor.tick(con, "R1", step=900).finished
    con.commit()

    assert [f["edge_id"] for f in finished] == ["I_0"]
    assert health_of(con) == pytest.approx(65.0)  # 40 + patch.health_gain
    assert status_of(con) == "ok"
    row = con.execute("SELECT status, health_after FROM work_order").fetchone()
    assert row["status"] == "done"
    assert row["health_after"] == pytest.approx(65.0)
    cost = con.execute("SELECT cost_type, amount FROM cost_ledger").fetchone()
    assert cost["cost_type"] == "agency_repair"
    assert cost["amount"] == pytest.approx(240000.0)


def test_repair_caps_health_at_100(con) -> None:
    con.execute("UPDATE edge_health SET health = 90 WHERE edge_id = 'I_0'")
    con.execute(
        """
        INSERT INTO work_order
            (run_id, created_step, edge_id, treatment, priority_score, cost, duration_s,
             planned_start, started_step, status)
        VALUES ('R1', 0, 'I_0', 'rebuild', 0.5, 3600000.0, 14400, 0, 0, 'active')
        """
    )
    con.commit()
    executor.tick(con, "R1", step=14400)
    con.commit()
    assert health_of(con) == pytest.approx(100.0)


def test_unfinished_orders_are_reported_not_hidden(con) -> None:
    """rebuild 4 h 而窗口 12 h：最后几小时下的单必然完不成，必须单独报出来。"""
    con.execute(
        """
        INSERT INTO work_order
            (run_id, created_step, edge_id, treatment, priority_score, cost, duration_s,
             planned_start, status)
        VALUES ('R1', 36000, 'I_0', 'rebuild', 0.5, 3600000.0, 14400, 36600, 'planned')
        """
    )
    con.execute(
        """
        INSERT INTO work_order
            (run_id, created_step, edge_id, treatment, priority_score, cost, duration_s,
             planned_start, started_step, status, finished_step)
        VALUES ('R1', 0, 'I_1', 'patch', 0.5, 240000.0, 900, 600, 600, 'done', 1500)
        """
    )
    con.commit()

    stats = repo.order_stats(con, "R1")
    assert stats["issued"] == 2
    assert stats["done"] == 1
    assert stats["planned"] == 1
    assert stats["completion_rate"] == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# 失效 / 复开 的计数口径
# ---------------------------------------------------------------------------
def test_close_event_is_counted_once_per_failure_episode(con) -> None:
    damage(con, amount=200.0, step=1)  # 打穿
    con.commit()
    assert health_of(con) == pytest.approx(0.0)
    closes = con.execute(
        "SELECT COUNT(*) FROM failure_event WHERE action='close'"
    ).fetchone()[0]
    assert closes == 1

    damage(con, amount=5.0, step=2)  # 已经 0 了，不再记第二条
    con.commit()
    assert (
        con.execute("SELECT COUNT(*) FROM failure_event WHERE action='close'").fetchone()[0] == 1
    )


def test_second_failure_after_reopen_is_counted(con) -> None:
    damage(con, amount=200.0, step=1)
    con.commit()
    repo.record_action(con, "R1", step=10, edge_id="I_0", action="reopen", health_before=0.0)
    con.execute("UPDATE edge_health SET health = 30 WHERE edge_id = 'I_0'")
    con.commit()

    damage(con, amount=100.0, step=20)
    con.commit()

    closes = con.execute(
        "SELECT COUNT(*) FROM failure_event WHERE action='close'"
    ).fetchone()[0]
    assert closes == 2


# ---------------------------------------------------------------------------
# 策略语义：A1 只修已失效
# ---------------------------------------------------------------------------
def test_reactive_only_selects_failed_edges() -> None:
    selected = plan_orders(
        candidates=[candidate("I_0", health=0.0), candidate("I_1", health=40.0)],
        trigger="on_failure",
        budget=4_000_000.0,
        max_orders=3,
    )
    assert [item["edge_id"] for item in selected] == ["I_0"]
