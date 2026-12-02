"""LCCA 口径测试（ADR-0006 / ADR-0017）。

这些断言固定三件事：
1. CRF / 年化公式与闭式解一致；
2. 周期 LCC = 局方 + 用户 + 期末续建负债；
3. 只比窗口台账会让"不修"最省，加入负债后结论翻转——这是 P7 的核心。
"""

from __future__ import annotations

import pytest

from roadpms.analytics.lcca import (
    annualized_cost,
    capital_recovery_factor,
    cost_per_km_year,
    cycle_lcc,
    straight_line_cost_per_km_year,
)


def test_crf_matches_closed_form() -> None:
    # CRF(5%, 20) = 0.05·1.05^20 / (1.05^20 − 1)
    assert capital_recovery_factor(0.05, 20) == pytest.approx(0.0802426, rel=1e-6)
    # rate = 0 时退化为直线摊销
    assert capital_recovery_factor(0.0, 20) == pytest.approx(0.05)


def test_crf_rejects_non_positive_years() -> None:
    with pytest.raises(ValueError):
        capital_recovery_factor(0.05, 0)


def test_cost_per_km_year_rejects_zero_km() -> None:
    with pytest.raises(ValueError):
        cost_per_km_year(1.0, network_km=0.0)


def test_cycle_lcc_adds_liability_then_annualizes() -> None:
    costs = cycle_lcc(
        agency_cost=15_000_000,
        user_cost=4_000,
        rebuild_liability=21_600_000,
        rate=0.05,
        years=20,
        network_km=50,
    )
    assert costs["window_lcc"] == pytest.approx(15_004_000)
    assert costs["terminal_liability"] == pytest.approx(21_600_000)
    assert costs["cycle_lcc"] == pytest.approx(36_604_000)
    expected_annual = annualized_cost(36_604_000, rate=0.05, years=20)
    assert costs["annual_cost"] == pytest.approx(expected_annual)
    assert costs["cost_per_km_year"] == pytest.approx(expected_annual / 50)


def test_do_nothing_is_not_cheapest_once_liability_is_counted() -> None:
    """窗口台账：不修 = 7.8k，预防 = 16.2M → 不修"最省"。

    加入期末续建负债后必须翻转：不修欠 56.4M 重建，预防只欠 22.8M。
    """
    nothing = cycle_lcc(
        agency_cost=0,
        user_cost=7_800,
        rebuild_liability=56_400_000,
        rate=0.05,
        years=20,
        network_km=50,
    )
    preventive = cycle_lcc(
        agency_cost=16_200_000,
        user_cost=3_600,
        rebuild_liability=22_800_000,
        rate=0.05,
        years=20,
        network_km=50,
    )
    assert nothing["window_lcc"] < preventive["window_lcc"]  # 台账口径：不修更便宜
    assert nothing["cycle_lcc"] > preventive["cycle_lcc"]  # 计入负债后翻转
    assert preventive["cost_per_km_year"] < nothing["cost_per_km_year"]


def test_reactive_rebuild_is_capital_neutral() -> None:
    """失效后重建与期末重建同价：把负债挪进台账，净收益恰好为 0。"""
    nothing = cycle_lcc(
        agency_cost=0,
        user_cost=7_800,
        rebuild_liability=54_000_000,
        rate=0.05,
        years=20,
        network_km=50,
    )
    reactive = cycle_lcc(
        agency_cost=10_800_000,
        user_cost=7_700,
        rebuild_liability=43_200_000,
        rate=0.05,
        years=20,
        network_km=50,
    )
    assert reactive["cycle_lcc"] == pytest.approx(nothing["cycle_lcc"] - 100.0)


def test_straight_line_is_lower_but_keeps_ranking() -> None:
    total = 54_000_000
    crf_value = cost_per_km_year(
        annualized_cost(total, rate=0.05, years=20), network_km=50
    )
    line_value = straight_line_cost_per_km_year(total, years=20, network_km=50)
    assert line_value < crf_value
    assert line_value == pytest.approx(total / 20 / 50)
