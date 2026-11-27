"""成本模型：处治选择 + 局方/用户成本（LCCA 的输入，定义见 ADR-0006）。

所有单价来自 config/maintenance.yaml#treatments 与 #cost_model，
本模块只负责组合，不持有数字。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def select_treatment(health: float, catalog: Mapping[str, Mapping[str, Any]]) -> str | None:
    """按健康度选择处治：越差越用重的处治。

    ``max_health_before`` 是每种处治的适用上限；在全部适用项里取上限最小者，
    即"能治好的最轻处治"。
    """
    eligible = [
        (float(cfg["max_health_before"]), name)
        for name, cfg in catalog.items()
        if health <= float(cfg["max_health_before"])
    ]
    if not eligible:
        return None
    return min(eligible)[1]


def repair_cost(
    treatment: str, length_m: float, catalog: Mapping[str, Mapping[str, Any]]
) -> float:
    unit = float(catalog[treatment]["cost_per_m"])
    return unit * float(length_m)


def user_delay_cost(vehicle_hours: float, *, rate_per_hour: float) -> float:
    return max(0.0, float(vehicle_hours)) * rate_per_hour


def user_detour_cost(vehicle_km: float, *, rate_per_km: float) -> float:
    return max(0.0, float(vehicle_km)) * rate_per_km


def total_life_cycle_cost(*, agency_cost: float, user_cost: float) -> float:
    """未折现的总量；折现与年化在 analytics.lcca 里做。"""
    return float(agency_cost) + float(user_cost)
