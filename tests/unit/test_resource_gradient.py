"""P7b 资源梯度：缩放规则与聚合口径。

守两件事：
1. **预算与产能必须同乘**——只扫预算曲线是平的（R-5），只扫产能会换一个绑定；
2. **聚合必须按 (strategy, scale) 分桶**——否则 3 个 scale 会被当成 3 个 seed 平均，
   表还在、数字全错。
"""

from __future__ import annotations

import pytest

from roadpms.analytics.compare import load_run
from roadpms.cli import load_bundle
from roadpms.experiments.resource_gradient import (
    aggregate_gradient,
    plan_runs,
    run_id_for,
    to_markdown,
)
from roadpms.maintenance.scheduler import scaled_limits


@pytest.fixture()
def config():
    return load_bundle(strategy="uniform")


def test_scale_one_is_identity(config) -> None:
    budget, orders = scaled_limits(config, 1.0)
    assert budget == pytest.approx(config.as_float("budget.per_window"))
    assert orders == config.as_int("budget.max_orders_per_window")


def test_scale_scales_budget_and_capacity_together(config) -> None:
    base_budget = config.as_float("budget.per_window")
    base_orders = config.as_int("budget.max_orders_per_window")

    budget, orders = scaled_limits(config, 2.0)
    assert budget == pytest.approx(base_budget * 2)
    assert orders == base_orders * 2

    budget, orders = scaled_limits(config, 0.5)
    assert budget == pytest.approx(base_budget * 0.5)
    assert orders == max(1, round(base_orders * 0.5))


def test_capacity_never_drops_to_zero(config) -> None:
    """scale 很小时队伍数不能算成 0：那会让该臂退化成 do_nothing，
    梯度表里出现两条完全重合的线（看起来像 bug）。"""
    _, orders = scaled_limits(config, 0.01)
    assert orders == 1


def test_scale_must_be_positive(config) -> None:
    with pytest.raises(ValueError):
        scaled_limits(config, 0.0)
    with pytest.raises(ValueError):
        scaled_limits(config, -1.0)


def test_run_id_encodes_scale() -> None:
    assert run_id_for("uniform", 42, 0.5) == "uniform_s42_x0.5"
    assert run_id_for("uniform", 42, 2.0) == "uniform_s42_x2"
    assert run_id_for("uniform", 42, 1.0) == "uniform_s42_x1"


def test_plan_runs_keeps_do_nothing_only_once() -> None:
    jobs = plan_runs(
        strategies=("do_nothing", "uniform"),
        seeds=[42],
        scales=[0.5, 1.0, 2.0],
    )
    do_nothing = [job for job in jobs if job[0] == "do_nothing"]
    assert len(do_nothing) == 1
    assert len(jobs) == 4  # 1 + 3


def test_aggregate_gradient_buckets_by_scale() -> None:
    """同一策略、不同 scale 不能混在一起平均。"""
    runs = [
        {"strategy": "uniform", "resource_scale": 0.5, "seed": 42, "uptime_pct": 70.0, "lcc": 50.0},
        {"strategy": "uniform", "resource_scale": 2.0, "seed": 42, "uptime_pct": 95.0, "lcc": 30.0},
        {"strategy": "uniform", "resource_scale": 2.0, "seed": 43, "uptime_pct": 91.0, "lcc": 34.0},
    ]
    rows = aggregate_gradient(runs, scales=[0.5, 1.0, 2.0])

    assert len(rows) == 2
    half = next(row for row in rows if row["scale"] == 0.5)
    double = next(row for row in rows if row["scale"] == 2.0)
    assert half["n_seeds"] == 1
    assert half["uptime_pct"] == pytest.approx(70.0)
    assert double["n_seeds"] == 2
    assert double["uptime_pct"] == pytest.approx(93.0)
    assert double["lcc"] == pytest.approx(32.0)


def test_aggregate_gradient_orders_arms_and_scales() -> None:
    runs = [
        {"strategy": "uniform", "resource_scale": 2.0, "uptime_pct": 1.0},
        {"strategy": "do_nothing", "resource_scale": 1.0, "uptime_pct": 1.0},
        {"strategy": "uniform", "resource_scale": 0.5, "uptime_pct": 1.0},
    ]
    rows = aggregate_gradient(runs, scales=[0.5, 1.0, 2.0])
    assert [row["strategy"] for row in rows] == ["do_nothing", "uniform", "uniform"]
    assert [row["scale"] for row in rows] == [1.0, 0.5, 2.0]


def test_markdown_has_one_row_per_bucket() -> None:
    rows = aggregate_gradient(
        [
            {"strategy": "uniform", "resource_scale": 0.5, "uptime_pct": 70.0, "lcc": 50.0},
            {"strategy": "uniform", "resource_scale": 2.0, "uptime_pct": 95.0, "lcc": 30.0},
        ],
        scales=[0.5, 1.0, 2.0],
    )
    text = to_markdown(rows)
    assert text.count("\n") == 3  # 表头 + 分隔 + 2 行
    assert "A2 均匀预防" in text
    assert "×0.5" in text and "×2" in text


def test_load_run_reports_resource_scale(tmp_path) -> None:
    """默认（未缩放）运行必须报 1.0，而不是缺键。"""
    from roadpms.database import repo
    from roadpms.database.connection import connect
    from roadpms.database.migrate import apply_migrations

    path = tmp_path / "run.db"
    apply_migrations(path)
    con = connect(path)
    try:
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
        repo.seed_edges(con, [{"edge_id": "I_0", "lanes": 3, "length_m": 2000}])
        con.commit()
    finally:
        con.close()

    row = load_run(path)
    assert row is not None
    assert row["resource_scale"] == pytest.approx(1.0)


def test_load_runs_skips_scaled_runs_when_auto_discovering(tmp_path) -> None:
    """自动发现（不给 run_ids）时必须跳过 ×0.5/×2 的运行，
    否则同一策略的 3 个 scale 会被当成 3 个 seed 平均。"""
    from roadpms.analytics.compare import load_runs
    from roadpms.database import repo
    from roadpms.database.connection import connect
    from roadpms.database.migrate import apply_migrations

    def make(name: str, scale: float) -> None:
        path = tmp_path / name / "run.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        apply_migrations(path)
        con = connect(path)
        try:
            repo.seed_params(con, {"discount_rate": 0.05, "analysis_years": 20.0,
                                   "resource_scale": scale})
            repo.start_run(con, run_id=name, scenario="unit", strategy="uniform",
                           seed=42, step_length_s=1.0, config_hash="x")
            repo.seed_edges(con, [{"edge_id": "I_0", "lanes": 3, "length_m": 2000}])
            con.commit()
        finally:
            con.close()

    make("uniform_s42", 1.0)
    make("uniform_s42_x0.5", 0.5)
    make("uniform_s42_x2", 2.0)

    auto = load_runs(tmp_path)
    assert [row["run_id"] for row in auto] == ["uniform_s42"]

    explicit = load_runs(tmp_path, run_ids=["uniform_s42_x2"])
    assert [row["run_id"] for row in explicit] == ["uniform_s42_x2"]
