"""工单执行器（P3）：下发 → 开工 → 完工。

三条边界（为什么这样切）：

1. **派工决策在 scheduler.py**（纯函数），本模块只把决策落库。于是"哪种策略"
   仍然只由 ``trigger``/``selection`` 两个参数决定，执行器不知道 A0/A3 的区别。
2. **健康度恢复在 SQL 里算**（``repo.finish_due_orders``）：处治增量只存在于
   ``treatment_catalog``，Python 再存一份必然漂移。
3. **局方成本由触发器记**（``trg_work_order_done_cost``），本模块不写
   ``cost_ledger`` 的 ``agency_*``，避免同一笔钱记两次。

工期是硬约束：``rebuild`` 的 ``duration_s`` 远大于一个调度窗口，
所以"下发 ≠ 完工"。``order_stats`` 必须同时报 issued / done / 未完工，
否则预防性养护会被"修了没修完"冤枉（.agent/STATE.md 老问题 3）。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from roadpms.database import repo
from roadpms.maintenance.scheduler import WindowPlan


@dataclass(frozen=True, slots=True)
class RepairOutcome:
    edge_id: str
    health_before: float
    health_after: float
    lanes_reopened: int


@dataclass(frozen=True, slots=True)
class ExecutorEvents:
    """一步之内发生的工单状态变化（runner 用它决定要不要重算执行器）。"""

    started: tuple[Mapping[str, Any], ...] = field(default_factory=tuple)
    finished: tuple[Mapping[str, Any], ...] = field(default_factory=tuple)

    @property
    def changed(self) -> bool:
        return bool(self.started or self.finished)

    @property
    def started_edges(self) -> list[str]:
        return [str(order["edge_id"]) for order in self.started]

    @property
    def finished_edges(self) -> list[str]:
        return [str(order["edge_id"]) for order in self.finished]


def apply_repair(health_before: float, health_gain: float) -> float:
    """修复后的健康度（上限 100，下限保持原值）。

    仅供单测与离线核算使用；在线路径由 SQL 完成同样的加法（见模块 docstring）。
    """
    return min(100.0, float(health_before) + float(health_gain))


def tick(con, run_id: str, *, step: int) -> ExecutorEvents:
    """每步调用：到点开工 / 到期完工。空表时只有两条索引查询，开销可忽略。"""
    started = repo.start_due_orders(con, run_id, step)
    finished = repo.finish_due_orders(con, run_id, step)
    return ExecutorEvents(started=tuple(started), finished=tuple(finished))


def issue_orders(
    con,
    run_id: str,
    *,
    step: int,
    window_start: int,
    window_end: int,
    plan: WindowPlan,
    start_delay_steps: int = 0,
) -> list[int]:
    """把本窗口的决策落成工单，并登记预算占用。

    预算记的是**承诺额**（下单即占用），不是完工时的实际支出：施工队一旦派出，
    这笔钱就锁死了，否则同一个窗口可以超发工单。
    """
    blocked = repo.open_order_edges(con, run_id)
    order_ids: list[int] = []
    spent = 0.0
    for candidate in plan.selected:
        edge_id = str(candidate["edge_id"])
        if edge_id in blocked:  # SQL 已排除，这里兜底（并发/重跑）
            continue
        order_ids.append(
            repo.insert_work_order(
                con,
                run_id=run_id,
                created_step=step,
                candidate=candidate,
                start_delay_steps=start_delay_steps,
            )
        )
        spent += float(candidate["repair_cost"])
        blocked.add(edge_id)

    repo.record_budget_window(
        con,
        run_id,
        window_start=window_start,
        window_end=window_end,
        budget_total=plan.budget,
        spent=spent,
    )
    return order_ids
