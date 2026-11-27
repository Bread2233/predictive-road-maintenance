"""工单执行器（P3/P4 实现）。

* planned  → 到达 planned_start：置 edge_health.status='repair'、封道
* active   → 到达 planned_start + duration_s：恢复健康度、重开、记 reopen 事件
* 修复量   → treatment_catalog.health_gain（上限 100）
* 成本     → 由 002_triggers.sql 的 trg_work_order_done_cost 自动写入 cost_ledger
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RepairOutcome:
    edge_id: str
    health_before: float
    health_after: float
    lanes_reopened: int


def apply_repair(health_before: float, health_gain: float) -> float:
    """修复后的健康度（上限 100，下限保持原值）。"""
    return min(100.0, float(health_before) + float(health_gain))
