"""调度器：把「哪种策略」翻译成「派不派工、派给谁」。

职责边界：
    SQL 排序（scheduler.sql，:selection 决定 benefit_cost / lowest_health_first）
    Python 只做两件 SQL 不擅长的约束：预算与产能（贪心，见 ADR-0004）

四个实验臂的差异全部由 `trigger` + `selection` 两个参数表达：
    do_nothing           trigger=never      → 永不派工
    reactive             trigger=on_failure → 只修已失效（health <= 0）
    uniform              trigger=preventive selection=lowest_health_first
    priority_preventive  trigger=preventive selection=benefit_cost
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

VALID_TRIGGERS = ("never", "on_failure", "preventive")
VALID_SELECTIONS = ("benefit_cost", "lowest_health_first", "none")


def filter_by_trigger(
    candidates: Sequence[Mapping[str, Any]], trigger: str
) -> list[Mapping[str, Any]]:
    """按策略语义裁剪候选集。"""
    if trigger not in VALID_TRIGGERS:
        raise ValueError(f"未知 trigger={trigger!r}，可用：{VALID_TRIGGERS}")
    if trigger == "never":
        return []
    if trigger == "on_failure":
        return [item for item in candidates if float(item["health"]) <= 0.0]
    return list(candidates)


def greedy_budget_selection(
    candidates: Sequence[Mapping[str, Any]],
    *,
    budget: float,
    max_orders: int,
) -> list[Mapping[str, Any]]:
    """在预算与产能内按顺序挑选；返回被选中的候选（保持原排序）。"""
    if budget <= 0 or max_orders <= 0:
        return []
    selected: list[Mapping[str, Any]] = []
    remaining = float(budget)
    for item in candidates:
        if len(selected) >= max_orders:
            break
        cost = float(item["repair_cost"])
        if cost <= remaining:
            selected.append(item)
            remaining -= cost
    return selected


def plan_orders(
    *,
    candidates: Sequence[Mapping[str, Any]],
    trigger: str,
    budget: float,
    max_orders: int,
) -> list[Mapping[str, Any]]:
    """策略 → 本窗口要下发的工单列表。"""
    return greedy_budget_selection(
        filter_by_trigger(candidates, trigger), budget=budget, max_orders=max_orders
    )
