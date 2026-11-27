"""调度器（P4 实现）。

职责边界：
    SQL 排序（scheduler.sql）→ 候选按 benefit_cost_ratio 降序
    Python 只做两件 SQL 不擅长的约束：预算与产能（贪心，见 ADR-0004）

流程：
    1. repo.scheduler_candidates() 取排序结果
    2. 逐个尝试放入当前窗口：预算 + max_orders_per_window 双约束
    3. 插入 work_order（status='planned'）
    4. 执行器在 planned_start 把边置为 repair 并封道，完工后恢复健康度

注意：预算约束不用纯 SQL 递归 CTE 实现——贪心的可解释性更好，
且在报告中能逐条列出"为什么选它、为什么跳过它"。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def greedy_budget_selection(
    candidates: Sequence[Mapping[str, Any]],
    *,
    budget: float,
    max_orders: int,
) -> list[Mapping[str, Any]]:
    """在预算与产能内按顺序挑选；返回被选中的候选（保持原排序）。"""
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
