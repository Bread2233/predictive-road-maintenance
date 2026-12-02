"""全寿命周期成本（LCCA）。

口径（ADR-0006 / ADR-0017）：
    周期 LCC = 局方成本（日常 + 修复 + 重建）
             + 用户成本（延误 + 绕行 + 运营）
             + 期末续建负债（窗口结束时仍 health = 0 的资产必须重建）

    年化 = 周期 LCC × CRF(r, N),  CRF = r(1+r)^N / ((1+r)^N − 1)
    单位成本 = 年化 / 路网公里数  →  $/(km·年)

为什么必须有"期末续建负债"这一项：只累加 ``cost_ledger`` 时，不养护臂一分钱
不花（局方成本 = 0），看起来最省。但它把 15 条边跑到了 health = 0，这些资产
迟早要重建——这笔钱不是省掉了，只是记在窗口之外。把负债计入后，"不修最省"
的假象才消失（ADR-0017）。

一个 12 h 窗口 ≈ 一个完整养护周期：不养护臂在窗口内就让 15/25 条边归零，
即整张路网走完了"新建 → 失效"的一生。因此周期成本按 ``analysis_years``
摊成年金（ADR-0006 的 CRF），而不是按墙钟小时数外推——窗口是加速试验，
不是真实的 12 h 交通量。
"""

from __future__ import annotations


def discount_factor(rate: float, years: float) -> float:
    if rate < 0:
        raise ValueError("折现率不能为负")
    return 1.0 / (1.0 + rate) ** years


def present_value(amount: float, *, rate: float, years: float) -> float:
    return float(amount) * discount_factor(rate, years)


def capital_recovery_factor(rate: float, years: float) -> float:
    """把现值摊成等额年金的系数；rate=0 时退化为 1/years。"""
    if years <= 0:
        raise ValueError("分析期必须为正")
    if rate == 0:
        return 1.0 / years
    return rate * (1.0 + rate) ** years / ((1.0 + rate) ** years - 1.0)


def annualized_cost(present_value_total: float, *, rate: float, years: float) -> float:
    return float(present_value_total) * capital_recovery_factor(rate, years)


def cost_per_km_year(annual_cost: float, *, network_km: float) -> float:
    if network_km <= 0:
        raise ValueError("路网长度必须为正")
    return float(annual_cost) / float(network_km)


def cycle_lcc(
    *,
    agency_cost: float,
    user_cost: float,
    rebuild_liability: float,
    rate: float,
    years: float,
    network_km: float,
) -> dict[str, float]:
    """把一次运行的台账 + 期末负债折成周期 LCC 与 $/(km·年)。

    返回的键名直接用于报告与对比表，避免各处重复实现同一套公式。
    """
    window = float(agency_cost) + float(user_cost)
    liability = float(rebuild_liability)
    total = window + liability
    annual = annualized_cost(total, rate=rate, years=years)
    return {
        "window_lcc": window,
        "terminal_liability": liability,
        "cycle_lcc": total,
        "annual_cost": annual,
        "cost_per_km_year": cost_per_km_year(annual, network_km=network_km),
    }


def straight_line_cost_per_km_year(
    cycle_lcc_total: float, *, years: float, network_km: float
) -> float:
    """不折现的直线摊销，用作 CRF 口径的交叉校验（排序应一致）。"""
    if years <= 0:
        raise ValueError("分析期必须为正")
    return float(cycle_lcc_total) / float(years) / float(network_km)
