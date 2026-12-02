"""调度器：把「哪种策略」翻译成「派不派工、派给谁」。

职责边界：
    SQL 排序（scheduler.sql，:selection 决定 expected_loss / lowest_health_first）
    Python 只做两件 SQL 不擅长的约束：预算与产能（贪心，见 ADR-0004）

四个实验臂的差异全部由 `trigger` + `selection` 两个参数表达：
    do_nothing           trigger=never      → 永不派工
    reactive             trigger=on_failure → 只修已失效（health <= 0）
    uniform              trigger=preventive selection=lowest_health_first
    priority_preventive  trigger=preventive selection=expected_loss

预算与产能为什么必须在 Python 而不是 SQL：
    "在预算内挑一组"是背包问题，SQL 只能做排序；排序是**价值判断**（属于 SQL），
    贪心可行性是**资源约束**（属于编排）。两者分开，改策略不用改 SQL。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from roadpms.common.config import Config

VALID_TRIGGERS = ("never", "on_failure", "preventive")
VALID_SELECTIONS = ("expected_loss", "benefit_cost", "lowest_health_first", "none")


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


# ---------------------------------------------------------------------------
# 策略 → 本窗口的资源上限（run_sim 的 dry-run 与 runner 共用，避免两处各算一遍）
# ---------------------------------------------------------------------------
def policy_window_budget(config: Config) -> float:
    """本窗口可用资金 = budget.per_window × policy.budget_multiplier。"""
    multiplier = config.get("policy.budget_multiplier")
    factor = 1.0 if multiplier is None else float(multiplier)
    return max(0.0, config.as_float("budget.per_window") * factor)


def policy_max_orders(config: Config) -> int:
    """施工队数量（= **同时在场**的工作面上限，不是"每窗口下单数"）。

    预算为 0 时产能也归零（A0 不该有"免费的施工队"）。
    """
    if policy_window_budget(config) <= 0:
        return 0
    return max(0, config.as_int("budget.max_orders_per_window"))


def scaled_limits(config: Config, scale: float) -> tuple[float, int]:
    """把预算与产能**同乘**一个系数（P7b 资源梯度，R-5）。

    为什么必须同缩放：单扫预算时曲线是平的——每窗口 4 M，实测最高只花 2.8 M，
    真正绑定的是施工队数（`max_orders_per_window`）。只把预算翻倍，什么都不会变；
    只把施工队翻倍，预算又会变成新的绑定。所以梯度扫的是"资源规模"，
    预算与产能按同一系数走，结论才能读成"资源多一倍会怎样"。

    产能下限保留 1 支：`scale < 1` 时不能把队伍数算成 0，否则该臂退化成
    `do_nothing`，梯度表里会出现两条完全相同的线（看起来像 bug）。
    """
    if scale <= 0:
        raise ValueError(f"资源缩放系数必须为正：{scale!r}")
    budget = config.as_float("budget.per_window") * float(scale)
    orders = max(1, round(config.as_int("budget.max_orders_per_window") * float(scale)))
    return budget, orders


@dataclass(frozen=True, slots=True)
class WindowPlan:
    """一个调度窗口的决策结果（可打印、可断言，不直接写库）。"""

    trigger: str
    selection: str
    budget: float
    max_orders: int
    candidates: int = 0
    eligible: int = 0
    selected: tuple[Mapping[str, Any], ...] = field(default_factory=tuple)

    @property
    def spent(self) -> float:
        return sum(float(item["repair_cost"]) for item in self.selected)

    @property
    def remaining(self) -> float:
        return self.budget - self.spent


def decide_window(
    candidates: Sequence[Mapping[str, Any]],
    *,
    trigger: str,
    selection: str,
    budget: float,
    max_orders: int,
) -> WindowPlan:
    """候选集 → 本窗口决策（纯函数；写库在 maintenance/executor.py）。"""
    eligible = filter_by_trigger(candidates, trigger)
    selected = greedy_budget_selection(eligible, budget=budget, max_orders=max_orders)
    return WindowPlan(
        trigger=trigger,
        selection=selection,
        budget=float(budget),
        max_orders=int(max_orders),
        candidates=len(candidates),
        eligible=len(eligible),
        selected=tuple(selected),
    )
