"""看板数据层：口径必须与 `roadpms-compare` / HTML 报告一致。

守三件事：
1. **只读**：`data.py` 的所有函数只接受只读连接，看板不改事实；
2. **不重算**：LCC 走 `cycle_lcc`、工单走 `order_stats`、负债走 `backlog.sql`；
3. **不依赖 streamlit**：`data.py` 必须能在只装 `.[dev]` 的环境里 import，
   否则 CI 为了跑一个看板测试就得装整套 streamlit。

夹具（`make_run_db`）在 `tests/conftest.py`，Streamlit 冒烟测试共用同一份。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from roadpms.dashboard import data
from roadpms.database.connection import connect

RUN_ID = "uniform_s42"


@pytest.fixture()
def run_path(tmp_path, make_run_db) -> Path:
    return make_run_db(tmp_path / "runs" / RUN_ID / "run.db")


@pytest.fixture()
def con(run_path):
    connection = connect(run_path, readonly=True)
    yield connection
    connection.close()


# ---------------------------------------------------------------------------
# 发现
# ---------------------------------------------------------------------------
def test_discover_runs_reads_metadata(run_path) -> None:
    refs = data.discover_runs(run_path.parent.parent)

    assert len(refs) == 1
    ref = refs[0]
    assert ref.run_id == RUN_ID
    assert ref.strategy == "uniform"
    assert ref.seed == 42
    assert ref.resource_scale == pytest.approx(1.0)
    assert ref.group == "main"
    assert ref.label == "A2 均匀预防 · s42"


def test_discover_runs_labels_gradient_scale(tmp_path, make_run_db) -> None:
    main = tmp_path / "runs"
    gradient = tmp_path / "gradient"
    make_run_db(main / "uniform_s42" / "run.db", run_id="uniform_s42")
    make_run_db(
        gradient / "priority_preventive_s42_x0.5" / "run.db",
        run_id="priority_preventive_s42_x0.5",
        strategy="priority_preventive",
        scale=0.5,
    )

    refs = data.discover_runs(main, gradient_dir=gradient)
    by_group = {ref.group: ref for ref in refs}

    assert set(by_group) == {"main", "gradient"}
    assert by_group["gradient"].resource_scale == pytest.approx(0.5)
    assert by_group["gradient"].label == "A3 优先级预防 · s42 ×0.5 [gradient]"


def test_discover_runs_skips_unfinished_when_asked(run_path) -> None:
    assert data.discover_runs(run_path.parent.parent, include_unfinished=False) == []


def test_discover_runs_tolerates_missing_dir(tmp_path) -> None:
    assert data.discover_runs(tmp_path / "nope") == []


# ---------------------------------------------------------------------------
# 概览
# ---------------------------------------------------------------------------
def test_overview_matches_ledger_and_backlog(con) -> None:
    overview = data.run_overview(con, RUN_ID)

    assert overview["agency_cost"] == pytest.approx(240_000)
    assert overview["user_cost"] == pytest.approx(100)
    # I_1 仍为 0：2000 m × 1800 = 3.6 M
    assert overview["rebuild_liability"] == pytest.approx(3_600_000)
    assert overview["failed_edges"] == 1
    assert overview["network_km"] == pytest.approx(4.0)
    assert overview["cycle_lcc"] == pytest.approx(3_840_100)
    assert overview["cost_per_km_year"] > 0


def test_overview_lcc_uses_cycle_lcc_formula(con) -> None:
    from roadpms.analytics.lcca import cycle_lcc

    overview = data.run_overview(con, RUN_ID)
    expected = cycle_lcc(
        agency_cost=240_000,
        user_cost=100,
        rebuild_liability=3_600_000,
        rate=0.05,
        years=20.0,
        network_km=4.0,
    )
    assert overview["cycle_lcc"] == pytest.approx(expected["cycle_lcc"])
    assert overview["cost_per_km_year"] == pytest.approx(expected["cost_per_km_year"])


def test_overview_uptime_falls_back_to_kpi_mean(con) -> None:
    """notes 里没有 uptime_pct 时用 KPI 均值（0..1 小数要换成百分数）。"""
    overview = data.run_overview(con, RUN_ID)
    assert overview["uptime_pct"] == pytest.approx(95.0)


def test_overview_prefers_notes_uptime(run_path) -> None:
    writable = connect(run_path)
    try:
        writable.execute(
            "UPDATE sim_run SET notes = ? WHERE run_id = ?",
            (json.dumps({"uptime_pct": 88.5}), RUN_ID),
        )
        writable.commit()
    finally:
        writable.close()

    con = connect(run_path, readonly=True)
    try:
        assert data.run_overview(con, RUN_ID)["uptime_pct"] == pytest.approx(88.5)
    finally:
        con.close()


def test_overview_counts_orders(con) -> None:
    overview = data.run_overview(con, RUN_ID)

    assert overview["orders_issued"] == 2
    assert overview["orders_done"] == 1
    assert overview["orders_open"] == 1
    assert overview["completion_rate"] == pytest.approx(0.5)


def test_overview_unknown_run_is_empty(con) -> None:
    assert data.run_overview(con, "nope") == {}


# ---------------------------------------------------------------------------
# 序列
# ---------------------------------------------------------------------------
def test_kpi_series_is_ordered(con) -> None:
    rows = data.kpi_series(con, RUN_ID)
    assert [row["step"] for row in rows] == [0, 300]
    # 数据层按库里的原值返回（0..1 小数），百分数换算在呈现层做
    assert rows[1]["network_uptime"] == pytest.approx(0.9)


def test_health_history_and_snapshot(con) -> None:
    history = data.health_history(con, RUN_ID)
    assert len(history) == 4  # 2 条边 × 2 个快照
    assert {row["step"] for row in history} == {0, 300}

    snapshot = data.edge_snapshot(con)
    assert snapshot[0]["edge_id"] == "I_1"  # 最差的排前面
    assert snapshot[0]["health"] == pytest.approx(0.0)
    assert snapshot[0]["status_label"] == "失效"


def test_budget_windows(con) -> None:
    windows = data.budget_windows(con, RUN_ID)
    assert len(windows) == 1
    assert windows[0]["budget_total"] == pytest.approx(4_000_000)
    assert windows[0]["spent"] == pytest.approx(240_000)


def test_work_orders_and_failures(con) -> None:
    orders = data.work_orders(con, RUN_ID)
    assert len(orders) == 2
    assert {row["status"] for row in orders} == {"done", "planned"}

    events = data.failures(con, RUN_ID)
    assert any(row["action"] == "close" for row in events)


# ---------------------------------------------------------------------------
# 成本
# ---------------------------------------------------------------------------
def test_cost_breakdown_includes_terminal_liability(con) -> None:
    rows = data.cost_breakdown(con, RUN_ID)
    by_type = {row["cost_type"]: row for row in rows}

    # 完工触发器写的，不是手工插的（双写会让 LCC 虚高）
    assert by_type["agency_rebuild"]["amount"] == pytest.approx(240_000)
    assert by_type["user_delay"]["amount"] == pytest.approx(100)
    assert by_type["terminal_liability"]["amount"] == pytest.approx(3_600_000)
    assert by_type["terminal_liability"]["label"].startswith("期末续建负债")


def test_cost_breakdown_omits_zero_liability(tmp_path, make_run_db) -> None:
    path = make_run_db(tmp_path / "runs" / "ok" / "run.db", run_id="ok")
    con = connect(path)
    try:
        con.execute("UPDATE edge_health SET health = 100, status = 'ok'")
        con.commit()
        rows = data.cost_breakdown(con, "ok")
    finally:
        con.close()
    assert all(row["cost_type"] != "terminal_liability" for row in rows)


# ---------------------------------------------------------------------------
# 对比与依赖边界
# ---------------------------------------------------------------------------
def test_comparison_rows_reads_runs_dir(tmp_path, make_run_db) -> None:
    runs = tmp_path / "runs"
    make_run_db(runs / "uniform_s42" / "run.db", run_id="uniform_s42")
    make_run_db(runs / "reactive_s42" / "run.db", run_id="reactive_s42", strategy="reactive")

    rows = data.comparison_rows(runs)
    labels = {row["label"] for row in rows}

    assert labels == {"A2 均匀预防", "A1 反应式"}
    assert all(row["cost_per_km_year"] > 0 for row in rows)


def test_data_layer_imports_without_streamlit() -> None:
    """`data.py` 不能在模块级 import streamlit：CI 的主测试 job 只装 .[dev]。

    在**干净子进程**里验证。早期版本在本进程 `sys.modules.pop("streamlit")`，
    会让后续 AppTest 重新执行 `streamlit/__init__.py`，而
    `DeltaGeneratorSingleton` 全局只能构造一次 → 三个渲染冒烟全红。
    """
    src = Path(__file__).resolve().parents[2] / "src"
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(src)] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])
    )
    code = (
        "import sys, roadpms.dashboard.data; "
        "loaded = sorted(k for k in sys.modules if k.split('.')[0] == 'streamlit'); "
        "assert not loaded, loaded"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env
    )
    assert result.returncode == 0, result.stderr
