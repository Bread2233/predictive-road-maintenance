"""共享测试夹具：造一个"最小但完整可读"的 run.db。

为什么放 conftest：看板数据层测试与 Streamlit 冒烟测试都要一份能跑通的库。
两处各写一遍，迟早漂移成"测试通过但真实库不满足"。
"""

from __future__ import annotations

import sys
from pathlib import Path

# 让 `pytest` 在未执行 `pip install -e .` 时也能导入 src/roadpms。
# 必须在 import roadpms 之前执行。
SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import pytest

from roadpms.database import repo
from roadpms.database.connection import connect
from roadpms.database.migrate import apply_migrations

TREATMENTS = {
    "patch": {
        "health_gain": 25.0,
        "cost_per_m": 240.0,
        "duration_s": 3600,
        "lanes_closed": 1,
        "max_health_before": 60.0,
    },
    "rehab": {
        "health_gain": 45.0,
        "cost_per_m": 900.0,
        "duration_s": 7200,
        "lanes_closed": 1,
        "max_health_before": 80.0,
    },
    "rebuild": {
        "health_gain": 100.0,
        "cost_per_m": 1800.0,
        "duration_s": 14400,
        "lanes_closed": 1,
        "max_health_before": 100.0,
    },
}


def build_run_db(
    db_path: str | Path,
    *,
    run_id: str = "uniform_s42",
    strategy: str = "uniform",
    seed: int = 42,
    scale: float = 1.0,
    notes: str | None = None,
) -> Path:
    """2 条边 / 2 个 KPI / 1 张完工工单 / 1 条失效 / I_1 归零。

    归零的 I_1 让 `backlog.sql` 产生 3.6 M 期末负债，LCC 才有"未付账单"这一项。
    """
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    apply_migrations(path)
    con = connect(path)
    try:
        repo.seed_params(
            con,
            {
                "discount_rate": 0.05,
                "analysis_years": 20.0,
                "resource_scale": scale,
            },
        )
        repo.seed_treatments(con, TREATMENTS)
        repo.start_run(
            con,
            run_id=run_id,
            scenario="unit",
            strategy=strategy,
            seed=seed,
            step_length_s=1.0,
            config_hash="unit-hash",
            notes=notes,
        )
        repo.seed_edges(
            con,
            [
                {"edge_id": "I_0", "lanes": 3, "length_m": 2000},
                {"edge_id": "I_1", "lanes": 3, "length_m": 2000},
            ],
        )
        # network_uptime 与生产库一致：0..1 的小数（不是百分数）
        repo.insert_kpi(
            con, run_id, 0,
            {"network_uptime": 1.0, "health_variance": 0.0, "closed_lane_ratio": 0.0},
        )
        repo.insert_kpi(
            con, run_id, 300,
            {"network_uptime": 0.9, "health_variance": 4.0, "closed_lane_ratio": 0.1},
        )
        # 局方成本由 trg_work_order_done_cost 在完工时写入（rebuild → agency_rebuild）。
        # 这里**不能**再手工插一条 agency 成本：那会双写，LCC 直接多 240k。
        repo.insert_cost(
            con, run_id, step=0, edge_id="I_0", cost_type="user_delay", amount=100
        )
        repo.record_budget_window(
            con, run_id, window_start=0, window_end=3600,
            budget_total=4_000_000, spent=240_000,
        )
        repo.insert_work_order(
            con,
            run_id=run_id,
            created_step=0,
            candidate={
                "edge_id": "I_0", "treatment": "rebuild", "priority_score": 1.0,
                "repair_cost": 240_000, "duration_s": 14_400, "health": 0.0,
            },
        )
        repo.insert_work_order(
            con,
            run_id=run_id,
            created_step=100,
            candidate={
                "edge_id": "I_1", "treatment": "patch", "priority_score": 0.5,
                "repair_cost": 10_000, "duration_s": 3_600, "health": 40.0,
            },
        )
        con.execute(
            "UPDATE work_order SET status = 'done', started_step = 10, "
            "finished_step = 200, health_after = 100 WHERE order_id = 1"
        )
        repo.record_action(
            con, run_id, step=300, edge_id="I_1", action="close", health_before=0.0
        )
        repo.snapshot_health(con, run_id, 0)
        con.execute(
            "UPDATE edge_health SET health = 0, status = 'failed' WHERE edge_id = 'I_1'"
        )
        repo.snapshot_health(con, run_id, 300)
        con.commit()
    finally:
        con.close()
    return path


def pytest_collection_modifyitems(config, items):
    """没有 SUMO 就跳过 `needs_sumo` 用例，而不是让整个 CI 红。

    这些用例标记了 `needs_sumo`，但标记本身不会 skip。装了 SUMO 的开发机照常跑，
    CI（ubuntu-latest）只有纯 Python 环境，跳过 2 个端到端用例。
    """
    from roadpms.common.paths import sumo_home

    try:
        sumo_home()
    except RuntimeError:
        skip = pytest.mark.skip(reason="本机没有 SUMO（未设 SUMO_HOME 且不在 PATH）")
        for item in items:
            if "needs_sumo" in item.keywords:
                item.add_marker(skip)


@pytest.fixture()
def make_run_db():
    """工厂夹具：``make_run_db(path, run_id=..., strategy=..., scale=...)``。"""
    return build_run_db
