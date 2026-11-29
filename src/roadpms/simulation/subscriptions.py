"""边订阅差分（P2）。

为什么订阅边而不是逐车查询：TraCI 的调用粒度是"对象 + 变量"，每步逐车
``getRoadID`` 是 O(车) 次 TCP 往返；订阅 25 条边后每步只需一次
``getAllSubscriptionResults``，复杂度 O(边)。10,000 次过边的规模下差距不大，
但它决定了扩到 10⁵–10⁶ 时还能不能跑。

语义（容易写错的地方）：``LAST_STEP_*`` 是"上一步结束时的状态"，
所以相邻两次结果的差集 = 本步新进入该边的车辆。1 s 步长下主环线单段
2000 m（自由流约 72 s 通过），不可能一步内进出，因此每个
(veh, edge) 恰好被计一次 —— 这是 ``passage_event`` 计数等于过边总数的前提。
"""

from __future__ import annotations

from collections.abc import Iterable


class EdgeOccupancy:
    """维护"上一步每条边上有哪些车"，并给出本步新进入的 (veh, edge)。"""

    def __init__(self, traci_module, edge_ids: Iterable[str]) -> None:
        self._traci = traci_module
        self._tc = traci_module.constants
        self._edge_ids = tuple(edge_ids)
        if not self._edge_ids:
            raise ValueError("edge_ids 不能为空")
        self._previous: dict[str, frozenset[str]] = {e: frozenset() for e in self._edge_ids}
        self._mean_speed: dict[str, float] = {e: 0.0 for e in self._edge_ids}
        self._vehicle_count: dict[str, int] = {e: 0 for e in self._edge_ids}

    @property
    def edge_ids(self) -> tuple[str, ...]:
        return self._edge_ids

    def subscribe(self) -> None:
        variables = [
            self._tc.LAST_STEP_VEHICLE_ID_LIST,
            self._tc.LAST_STEP_MEAN_SPEED,
            self._tc.LAST_STEP_VEHICLE_NUMBER,
        ]
        for edge_id in self._edge_ids:
            self._traci.edge.subscribe(edge_id, variables)

    def update(self) -> list[tuple[str, str]]:
        """返回本步新进入的 ``(veh_id, edge_id)``，按边、再按车号排序（可复现）。"""
        results = self._traci.edge.getAllSubscriptionResults()
        entered: list[tuple[str, str]] = []
        for edge_id in self._edge_ids:
            row = results.get(edge_id) or {}
            current = frozenset(row.get(self._tc.LAST_STEP_VEHICLE_ID_LIST, ()))
            self._mean_speed[edge_id] = float(row.get(self._tc.LAST_STEP_MEAN_SPEED, 0.0))
            self._vehicle_count[edge_id] = int(row.get(self._tc.LAST_STEP_VEHICLE_NUMBER, 0))
            for veh_id in sorted(current - self._previous[edge_id]):
                entered.append((veh_id, edge_id))
            self._previous[edge_id] = current
        return entered

    def mean_speeds(self) -> dict[str, float]:
        return dict(self._mean_speed)

    def vehicle_counts(self) -> dict[str, int]:
        return dict(self._vehicle_count)
