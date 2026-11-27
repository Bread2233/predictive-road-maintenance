"""边订阅差分（P2 实现）。

为什么不订阅车辆：订阅粒度是「对象」。10,000 次过边对应的车辆数虽有几百，
但每步逐个 getRoadID 是 O(车) 次 TCP 往返；而订阅 25 条边只需 O(边) 次。

接口草案：
    class EdgeOccupancy:
        def __init__(self, traci_module, edge_ids): ...
        def diff(self) -> list[tuple[str, str]]:   # (veh_id, edge_id) 新进入
        def speed(self, veh_id) -> float
"""

from __future__ import annotations

from collections.abc import Iterable


class EdgeOccupancy:  # pragma: no cover - P2
    def __init__(self, traci_module, edge_ids: Iterable[str]) -> None:
        self._traci = traci_module
        self._edge_ids = tuple(edge_ids)
        self._previous: dict[str, set[str]] = {edge_id: set() for edge_id in self._edge_ids}

    def diff(self) -> list[tuple[str, str]]:
        raise NotImplementedError("P2 实现：对比 getAllSubscriptionResults 与本步快照")
