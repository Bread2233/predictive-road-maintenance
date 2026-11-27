"""失效执行器：把健康度翻译成 TraCI 动作（纯函数部分，便于单测）。

分级（阈值来自 config/maintenance.yaml#failure_actuator）：
    ok         → 原限速，不封道
    degraded   → 降速（如 70 km/h）
    restricted → 降速（如 40 km/h）
    failed     → 限速 10 km/h + 封 2 条车道（保留 1 条保通）
    长期未修复 → 全封（由 full_closure_after_steps 触发）

TraCI 侧调用（P3 接入）：
    traci.lane.setMaxSpeed / traci.edge.setMaxSpeed
    traci.lane.setAllowed(lane, ["authority"])   # 封道
    traci.edge.adaptTraveltime                    # 抑制车辆进入
    traci.vehicle.rerouteTraveltime               # 强制绕行（辅路）
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from roadpms.common.types import ActionPlan, HealthStatus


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
