"""四个实验臂的语义测试（ADR-0008）。

这里不跑 SUMO：只锁死"策略定义 → 派工行为 → 对比算术"这条链路，
保证 `do_nothing` 在实现层面真的是零工单，而不是"配置里写了 0 但代码没读"。
"""

from __future__ import annotations

import pytest

from roadpms.analytics.compare import ARMS, aggregate_by_strategy, compare_arms, to_markdown
from roadpms.common.config import load_config, load_strategy
from roadpms.maintenance.scheduler import (
    filter_by_trigger,
    greedy_budget_selection,
    plan_orders,
)

CANDIDATES = [
    {"edge_id": "I_0", "health": 0.0, "repair_cost": 100.0, "priority_score": 0.9},
    {"edge_id": "I_1", "health": 35.0, "repair_cost": 100.0, "priority_score": 0.6},
    {"edge_id": "I_2", "health": 70.0, "repair_cost": 100.0, "priority_score": 0.2},
]


# ---------------------------------------------------------------------------
# 策略定义
# ---------------------------------------------------------------------------
def test_four_arms_are_declared() -> None:
    assert ARMS == ("do_nothing", "reactive", "uniform", "priority_preventive")
    for arm in ARMS:
        load_strategy(arm)  # 文件缺失会抛 ConfigError


def test_do_nothing_has_zero_budget_and_never_triggers() -> None:
    cfg = load_strategy("do_nothing")
    assert cfg.get("trigger") == "never"
    assert cfg.as_float("budget_multiplier") == 0.0
    assert cfg.get("selection") == "none"


def test_arm_semantics_table() -> None:
    expected = {
        "reactive": ("on_failure", "lowest_health_first"),
        "uniform": ("preventive", "lowest_health_first"),
        "priority_preventive": ("preventive", "expected_loss"),
    }
    for arm, (trigger, selection) in expected.items():
        cfg = load_strategy(arm)
        assert (cfg.get("trigger"), cfg.get("selection")) == (trigger, selection)


# ---------------------------------------------------------------------------
# 派工语义
# ---------------------------------------------------------------------------
def test_never_returns_no_candidates() -> None:
    assert filter_by_trigger(CANDIDATES, "never") == []


def test_on_failure_only_takes_failed_edges() -> None:
    picked = filter_by_trigger(CANDIDATES, "on_failure")
    assert [item["edge_id"] for item in picked] == ["I_0"]


def test_preventive_takes_everything() -> None:
    assert len(filter_by_trigger(CANDIDATES, "preventive")) == len(CANDIDATES)


def test_unknown_trigger_is_rejected() -> None:
    with pytest.raises(ValueError):
        filter_by_trigger(CANDIDATES, "sometimes")


def test_zero_budget_yields_no_orders_for_any_arm() -> None:
    for trigger in ("never", "on_failure", "preventive"):
        assert plan_orders(
            candidates=CANDIDATES, trigger=trigger, budget=0.0, max_orders=6
        ) == []


def test_budget_and_capacity_are_both_enforced() -> None:
    selected = greedy_budget_selection(CANDIDATES, budget=250.0, max_orders=6)
    assert [item["edge_id"] for item in selected] == ["I_0", "I_1"]
    capped = greedy_budget_selection(CANDIDATES, budget=1000.0, max_orders=2)
    assert len(capped) == 2


def test_reactive_arm_only_fixes_after_failure() -> None:
    orders = plan_orders(
        candidates=CANDIDATES, trigger="on_failure", budget=1000.0, max_orders=6
    )
    assert [item["edge_id"] for item in orders] == ["I_0"]


# ---------------------------------------------------------------------------
# 对比算术
# ---------------------------------------------------------------------------
def _row(strategy: str, **overrides) -> dict:
    base = {
        "strategy": strategy,
        "n_seeds": 1,
        "uptime_pct": 90.0,
        "health_variance": 100.0,
        "failures": 10.0,
        "repairs_done": 0.0,
        "agency_cost": 0.0,
        "user_cost": 1000.0,
        "lcc": 1000.0,
    }
    base.update(overrides)
    return base


def test_compare_reports_uptime_gain_and_lcc_saving() -> None:
    rows = [
        _row("do_nothing", uptime_pct=80.0, failures=12.0, lcc=1400.0, agency_cost=0.0),
        _row("priority_preventive", uptime_pct=95.0, failures=2.0, lcc=1000.0,
             agency_cost=200.0, user_cost=800.0),
    ]
    compared = {row["strategy"]: row for row in compare_arms(rows)}
    arm = compared["priority_preventive"]
    assert arm["d_uptime_pp"] == pytest.approx(15.0)
    assert arm["d_lcc"] == pytest.approx(-400.0)
    assert arm["avoided_failures"] == pytest.approx(10.0)
    assert arm["marginal_cost_per_avoided_failure"] == pytest.approx(20.0)
    # 每多花 1 元局方成本，总成本省 2 元
    assert arm["benefit_per_extra_agency_dollar"] == pytest.approx(2.0)


def test_zero_agency_cost_arm_does_not_divide_by_zero() -> None:
    rows = [
        _row("do_nothing", lcc=1000.0, agency_cost=0.0, failures=10.0),
        _row("reactive", lcc=900.0, agency_cost=0.0, failures=9.0),
    ]
    compared = {row["strategy"]: row for row in compare_arms(rows)}
    assert compared["reactive"]["benefit_per_extra_agency_dollar"] is None
    assert compared["reactive"]["marginal_cost_per_avoided_failure"] is None


def test_missing_reference_leaves_deltas_empty() -> None:
    rows = [_row("uniform"), _row("priority_preventive")]
    compared = compare_arms(rows, reference="do_nothing")
    assert all(row["d_lcc"] is None for row in compared)


def test_aggregate_averages_seeds_and_keeps_arm_order() -> None:
    runs = [
        _row("priority_preventive", lcc=100.0),
        _row("priority_preventive", lcc=300.0),
        _row("do_nothing", lcc=500.0),
    ]
    aggregated = aggregate_by_strategy(runs)
    assert [row["strategy"] for row in aggregated] == ["do_nothing", "priority_preventive"]
    pp = next(row for row in aggregated if row["strategy"] == "priority_preventive")
    assert pp["n_seeds"] == 2
    assert pp["lcc"] == pytest.approx(200.0)


def test_markdown_renders_missing_values_as_dash() -> None:
    text = to_markdown(compare_arms([_row("uniform")], reference="do_nothing"))
    assert "| 策略 |" in text
    assert " - " in text


# ---------------------------------------------------------------------------
# 预算可行性（P0.1 发现的设计缺陷，防止回归）
# ---------------------------------------------------------------------------
def _money_config():
    maintenance = load_config("config/maintenance.yaml")
    scenario = load_config("config/scenario.yaml")
    return (
        maintenance,
        maintenance.as_float("budget.per_window"),
        scenario.as_float("network.segment_length_m"),
        scenario.as_int("network.segments"),
    )


def test_every_treatment_is_fundable_in_one_window() -> None:
    """每种处治都必须能在单个窗口内被预算覆盖。

    否则 health<=5 的边会被打上 rebuild（3.6M）、却永远排不进 250k 的预算，
    reactive 实际等于 do_nothing —— 这是最容易让对比实验静默失效的坑。
    """
    maintenance, budget, length_m, _ = _money_config()
    for name, spec in maintenance.require("treatments").items():
        cost = float(spec["cost_per_m"]) * length_m
        assert cost <= budget, f"{name} 单次 {cost:,.0f} > 窗口预算 {budget:,.0f}"


def test_budget_binds_so_priority_still_matters() -> None:
    """一个窗口不能把所有边都补一遍，否则 A2 与 A3 的排序没有差别。"""
    maintenance, budget, length_m, edges = _money_config()
    patch_cost = float(maintenance.require("treatments")["patch"]["cost_per_m"]) * length_m
    assert edges * patch_cost > budget


def test_failed_edge_rebuild_is_selectable() -> None:
    maintenance, budget, length_m, _ = _money_config()
    rebuild = float(maintenance.require("treatments")["rebuild"]["cost_per_m"]) * length_m
    selected = greedy_budget_selection(
        [{"edge_id": "I_0", "health": 0.0, "repair_cost": rebuild}],
        budget=budget,
        max_orders=3,
    )
    assert selected, "rebuild 超出窗口预算 → 失效边永远修不起，A1 退化成 A0"
