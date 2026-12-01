"""失效执行器：把健康度 + 工单状态翻译成 TraCI 动作。

分两半，界线是"能不能脱离 SUMO 测试"：

* **纯函数**（``plan_actions`` / ``merge_operational``）—— 输入健康度与占道数，
  输出该边应该处于什么运行状态。单测直接调，不需要 SUMO。
* **``EdgeActuator``** —— 只负责把"应该"变成 TraCI 调用，并记住上次应用了什么，
  因此每步只发**变化**的指令（一条边 12 h 内可能只变 3 次，而不是每步都发）。

分级（阈值来自 ``config/maintenance.yaml#failure_actuator``）::

    ok         → 原限速，不封道
    degraded   → 降速（如 70 km/h）
    restricted → 降速（如 40 km/h）
    failed     → 限速 10 km/h + 封 2 条车道（保留 1 条保通）

在修边（``work_order.status='active'``）再叠加施工占道（``work_zone``），
取两者中更严的那个 —— 施工占道与健康度限速是**两个独立原因**，不能相互覆盖。

为什么"全封"要单开关（``work_zone.allow_full_closure``）：
    把 3 条车道全 ``setAllowed`` 后，环线上的车无处可去，只会排队直到 SUMO
    传送（time-to-teleport），过边计数会静默变少。全封必须与"动态绕行"同时上线，
    否则指标失真。P3 只封到剩 1 条车道；全封在接入绕行后开启。

占道方向也必须从**最左**开始：封最右道会让车辆卡成 "wrong lane" 被传送（实测丢 5%）。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from roadpms.common.types import ActionPlan, HealthStatus


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------
def plan_actions(
    *,
    edge_id: str,
    health: float,
    lanes: int,
    actuator_cfg: Mapping[str, Any],
) -> ActionPlan:
    degraded = actuator_cfg["degraded"]
    restricted = actuator_cfg["restricted"]
    failed = actuator_cfg["failed"]

    if health <= float(failed["max_health"]):
        return ActionPlan(
            edge_id=edge_id,
            status=HealthStatus.FAILED,
            speed_limit_ms=float(failed["speed_kmh"]) / 3.6,
            lanes_closed=min(int(failed["lanes_closed"]), max(lanes - 1, 0)),
        )
    if health <= float(restricted["max_health"]):
        return ActionPlan(
            edge_id=edge_id,
            status=HealthStatus.RESTRICTED,
            speed_limit_ms=float(restricted["speed_kmh"]) / 3.6,
            lanes_closed=min(int(restricted.get("lanes_closed", 0)), lanes),
        )
    if health <= float(degraded["max_health"]):
        return ActionPlan(
            edge_id=edge_id,
            status=HealthStatus.DEGRADED,
            speed_limit_ms=float(degraded["speed_kmh"]) / 3.6,
            lanes_closed=min(int(degraded.get("lanes_closed", 0)), lanes),
        )
    return ActionPlan(
        edge_id=edge_id, status=HealthStatus.OK, speed_limit_ms=None, lanes_closed=0
    )


@dataclass(frozen=True, slots=True)
class OperationalState:
    """一条边此刻应有的运行状态（= 要写回 edge_health 的三个字段）。"""

    edge_id: str
    status: str                    # ok / degraded / restricted / failed / repair
    health_status: str             # 只看健康度的分级（事件记录用，不含 repair）
    speed_ms: float | None         # None = 恢复默认限速
    closed_lanes: int

    @property
    def under_repair(self) -> bool:
        return self.status == HealthStatus.REPAIR.value


def merge_operational(
    *,
    plan: ActionPlan,
    lanes: int,
    repair_lanes: int,
    work_zone_speed_ms: float | None,
    allow_full_closure: bool,
) -> OperationalState:
    """健康度动作 ∪ 施工占道 → 最终运行状态。"""
    under_repair = repair_lanes > 0
    closed = max(int(plan.lanes_closed), int(repair_lanes))
    if not allow_full_closure:
        closed = min(closed, max(lanes - 1, 0))
    closed = min(closed, lanes)

    speeds = [s for s in (plan.speed_limit_ms, work_zone_speed_ms if under_repair else None) if s]
    speed = min(speeds) if speeds else None

    return OperationalState(
        edge_id=plan.edge_id,
        status=HealthStatus.REPAIR.value if under_repair else plan.status.value,
        health_status=plan.status.value,
        speed_ms=speed,
        closed_lanes=closed,
    )


# ---------------------------------------------------------------------------
# TraCI 侧
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class ActuatorChange:
    edge_id: str
    previous: OperationalState | None
    current: OperationalState


class EdgeActuator:
    """把 ``OperationalState`` 应用到 SUMO，只发变化的部分。"""

    def __init__(
        self,
        traci_module,
        *,
        lanes: Mapping[str, int],
        default_speed_ms: float,
    ) -> None:
        self._traci = traci_module
        self._lanes = {edge: int(count) for edge, count in lanes.items()}
        self._default_speed = float(default_speed_ms)
        self._applied: dict[str, OperationalState] = {}

    # -- 查询 ---------------------------------------------------------------
    @property
    def applied(self) -> Mapping[str, OperationalState]:
        return dict(self._applied)

    def lane_ids(self, edge_id: str) -> list[str]:
        return [f"{edge_id}_{i}" for i in range(self._lanes.get(edge_id, 0))]

    # -- 应用 ---------------------------------------------------------------
    def sync(
        self, states: Mapping[str, OperationalState], *, step: int
    ) -> list[ActuatorChange]:
        changes: list[ActuatorChange] = []
        for edge_id, state in states.items():
            previous = self._applied.get(edge_id)
            if previous == state:
                continue
            self._apply_speed(edge_id, state)
            self._apply_lanes(edge_id, previous, state)
            self._applied[edge_id] = state
            changes.append(ActuatorChange(edge_id=edge_id, previous=previous, current=state))
        return changes

    def _apply_speed(self, edge_id: str, state: OperationalState) -> None:
        speed = state.speed_ms if state.speed_ms is not None else self._default_speed
        self._traci.edge.setMaxSpeed(edge_id, float(speed))

    def _apply_lanes(
        self,
        edge_id: str,
        previous: OperationalState | None,
        state: OperationalState,
    ) -> None:
        """从**最左侧**车道开始封。

        必须封左道，不能封右道：SUMO 靠右行驶，最右道是进出匝道与 "best lane"
        的共同选择。封右道会让已在道上的车卡成 "wrong lane"，300 s 后被传送——
        实测 do_nothing 因此丢掉 5% 的过边（9,507/10,000），规模口径直接失真。
        """
        lanes = self._lanes.get(edge_id, 0)
        before = previous.closed_lanes if previous else 0
        if before == state.closed_lanes:
            return
        for index in reversed(range(lanes)):
            lane_id = f"{edge_id}_{index}"
            was_closed = index >= lanes - before
            now_closed = index >= lanes - state.closed_lanes
            if was_closed == now_closed:
                continue
            # 空列表 = 恢复全部车辆类别（SUMO 语义：allowed 为空即不限）
            self._traci.lane.setAllowed(lane_id, ["authority"] if now_closed else [])
