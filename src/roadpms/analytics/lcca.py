"""全寿命周期成本（LCCA）。

口径（ADR-0006）：
    LCC = 局方成本（日常 + 修复 + 重建）+ 用户成本（延误 + 绕行 + 运营）
    全部折算到期初现值 → 再年化 → 最后除以路网公里数，得到 $/(km·年)
这样三种策略（反应式 / 优先级预防式 / 均匀式）才有可比口径。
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
