"""跨模块共享的枚举与轻量数据结构（不含行为，便于测试）。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class AssetType(str, Enum):
    ROAD = "road"
    BRIDGE = "bridge"
    TUNNEL = "tunnel"


class HealthStatus(str, Enum):
    OK = "ok"
    DEGRADED = "degraded"
    RESTRICTED = "restricted"
    FAILED = "failed"
    REPAIR = "repair"


class Treatment(str, Enum):
    PATCH = "patch"
    REHAB = "rehab"
    REBUILD = "rebuild"


class CostType(str, Enum):
    AGENCY_ROUTINE = "agency_routine"
    AGENCY_REPAIR = "agency_repair"
    AGENCY_REBUILD = "agency_rebuild"
    USER_DELAY = "user_delay"
    USER_DETOUR = "user_detour"
    USER_VOC = "user_voc"


class Action(str, Enum):
    WARN = "warn"
    SPEED_LIMIT = "speed_limit"
    CLOSE = "close"
    REOPEN = "reopen"


@dataclass(frozen=True, slots=True)
class Passage:
    """一次「车辆通过某条边」——写入 passage_event 的唯一载荷。"""

    step: int
    veh_id: str
    vclass: str
    weight_t: float
    edge_id: str
    speed_ms: float
    damage_delta: float


@dataclass(frozen=True, slots=True)
class RiskRow:
    edge_id: str
    asset_type: str
    health: float
    status: str
    steps_to_failure: float | None


@dataclass(frozen=True, slots=True)
class ActionPlan:
    """健康度 → 需要在 TraCI 侧执行的动作。"""

    edge_id: str
    status: HealthStatus
    speed_limit_ms: float | None
    lanes_closed: int
