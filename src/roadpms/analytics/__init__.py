"""M5 评估：KPI、LCCA、绘图、报告。"""

from roadpms.analytics.kpi import health_variance, time_weighted_mean, uptime_percent
from roadpms.analytics.lcca import (
    annualized_cost,
    capital_recovery_factor,
    cost_per_km_year,
    cycle_lcc,
    present_value,
    straight_line_cost_per_km_year,
)

__all__ = [
    "annualized_cost",
    "capital_recovery_factor",
    "cost_per_km_year",
    "cycle_lcc",
    "health_variance",
    "present_value",
    "straight_line_cost_per_km_year",
    "time_weighted_mean",
    "uptime_percent",
]
