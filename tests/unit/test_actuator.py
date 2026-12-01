"""执行器（TraCI 侧）与分级合并的纯逻辑测试（不需要 SUMO）。"""

from __future__ import annotations

import pytest

from roadpms.simulation.actuator import (
    EdgeActuator,
    OperationalState,
    merge_operational,
    plan_actions,
)

ACTUATOR = {
    "degraded": {"max_health": 50.0, "speed_kmh": 70, "lanes_closed": 0},
    "restricted": {"max_health": 25.0, "speed_kmh": 40, "lanes_closed": 0},
    "failed": {"max_health": 0.0, "speed_kmh": 10, "lanes_closed": 2},
}
WORK_ZONE = 60 / 3.6


def plan(health: float, *, lanes: int = 3):
    return plan_actions(edge_id="I_0", health=health, lanes=lanes, actuator_cfg=ACTUATOR)


def state(
    health: float,
    *,
    lanes: int = 3,
    repair_lanes: int = 0,
    allow_full_closure: bool = False,
) -> OperationalState:
    return merge_operational(
        plan=plan(health, lanes=lanes),
        lanes=lanes,
        repair_lanes=repair_lanes,
        work_zone_speed_ms=WORK_ZONE,
        allow_full_closure=allow_full_closure,
    )


# ---------------------------------------------------------------------------
# 分级
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("health", "status", "speed_kmh"),
    [
        (100.0, "ok", None),
        (50.0, "degraded", 70),
        (25.0, "restricted", 40),
        (0.0, "failed", 10),
    ],
)
def test_health_bands(health: float, status: str, speed_kmh: float | None) -> None:
    result = plan(health)
    assert result.status.value == status
    expected = None if speed_kmh is None else speed_kmh / 3.6
    if expected is None:
        assert result.speed_limit_ms is None
    else:
        assert result.speed_limit_ms == pytest.approx(expected)


def test_failed_edge_always_keeps_one_lane_open() -> None:
    assert plan(0.0, lanes=3).lanes_closed == 2
    assert plan(0.0, lanes=1).lanes_closed == 0


# ---------------------------------------------------------------------------
# 健康度动作 ∪ 施工占道
# ---------------------------------------------------------------------------
def test_repair_zone_does_not_override_safety_limit() -> None:
    """在修边若已失效，限速取更严的 10 km/h，而不是施工区的 60。"""
    merged = state(0.0, repair_lanes=1)
    assert merged.status == "repair"
    assert merged.health_status == "failed"
    assert merged.speed_ms == pytest.approx(10 / 3.6)
    assert merged.closed_lanes == 2  # 取并集，不是相加


def test_work_zone_applies_its_own_speed_when_healthy() -> None:
    merged = state(90.0, repair_lanes=1)
    assert merged.speed_ms == pytest.approx(WORK_ZONE)
    assert merged.closed_lanes == 1


def test_full_closure_is_capped_until_rerouting_exists() -> None:
    """3 条车道全封会让车无处可去（只会排队直到 SUMO 传送），P3 先封到剩 1 条。"""
    capped = state(0.0, repair_lanes=3)
    assert capped.closed_lanes == 2
    allowed = state(0.0, repair_lanes=3, allow_full_closure=True)
    assert allowed.closed_lanes == 3


def test_repair_status_is_reported_separately_from_health_band() -> None:
    merged = state(20.0, repair_lanes=2)
    assert merged.status == "repair"
    assert merged.health_status == "restricted"


# ---------------------------------------------------------------------------
# TraCI 侧：只发变化
# ---------------------------------------------------------------------------
class FakeEdge:
    def __init__(self) -> None:
        self.speeds: list[tuple[str, float]] = []

    def setMaxSpeed(self, edge_id: str, speed: float) -> None:
        self.speeds.append((edge_id, speed))


class FakeLane:
    def __init__(self) -> None:
        self.allowed: list[tuple[str, list[str]]] = []

    def setAllowed(self, lane_id: str, classes: list[str]) -> None:
        self.allowed.append((lane_id, list(classes)))


class FakeTraci:
    def __init__(self) -> None:
        self.edge = FakeEdge()
        self.lane = FakeLane()


def test_lane_ids_follow_sumo_convention() -> None:
    actuator = EdgeActuator(FakeTraci(), lanes={"I_0": 3}, default_speed_ms=27.78)
    assert actuator.lane_ids("I_0") == ["I_0_0", "I_0_1", "I_0_2"]


def test_sync_applies_speed_and_closes_leftmost_lanes() -> None:
    traci = FakeTraci()
    actuator = EdgeActuator(traci, lanes={"I_0": 3}, default_speed_ms=27.78)

    changes = actuator.sync({"I_0": state(0.0)}, step=1)

    assert [c.edge_id for c in changes] == ["I_0"]
    assert traci.edge.speeds == [("I_0", pytest.approx(10 / 3.6))]
    # 封最左两条（I_0_2 是左道），保留最右道给主车流
    assert traci.lane.allowed == [("I_0_2", ["authority"]), ("I_0_1", ["authority"])]


def test_sync_is_idempotent(  # 每步都发指令会拖慢仿真，也会掩盖"状态没变"
) -> None:
    traci = FakeTraci()
    actuator = EdgeActuator(traci, lanes={"I_0": 3}, default_speed_ms=27.78)
    actuator.sync({"I_0": state(0.0)}, step=1)
    traci.edge.speeds.clear()
    traci.lane.allowed.clear()

    assert actuator.sync({"I_0": state(0.0)}, step=2) == []
    assert traci.edge.speeds == [] and traci.lane.allowed == []


def test_reopen_restores_all_classes_and_default_speed() -> None:
    traci = FakeTraci()
    actuator = EdgeActuator(traci, lanes={"I_0": 3}, default_speed_ms=27.78)
    actuator.sync({"I_0": state(0.0)}, step=1)
    traci.edge.speeds.clear()
    traci.lane.allowed.clear()

    actuator.sync({"I_0": state(90.0)}, step=2)

    assert traci.edge.speeds == [("I_0", pytest.approx(27.78))]
    assert traci.lane.allowed == [("I_0_2", []), ("I_0_1", [])]
