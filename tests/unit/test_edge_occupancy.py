"""边订阅差分的纯逻辑测试（用假 traci，不需要 SUMO）。

锁三件事：
1. 第一次 update 把当前所有车都算"新进入"（不能漏计开局那批）；
2. 之后只返回**新增**的车，停在边上的车不重复计数；
3. 顺序确定（先边、后车号），否则 DB 里的 event_id 顺序不可复现。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from roadpms.simulation.subscriptions import EdgeOccupancy

IDS = SimpleNamespace(
    LAST_STEP_VEHICLE_ID_LIST=0x12,
    LAST_STEP_MEAN_SPEED=0x11,
    LAST_STEP_VEHICLE_NUMBER=0x10,
)


class FakeEdgeAPI:
    def __init__(self, frames: list[dict]) -> None:
        self.frames = frames
        self.index = 0
        self.subscribed: list[tuple[str, tuple[int, ...]]] = []

    def subscribe(self, edge_id: str, variables: list[int]) -> None:
        self.subscribed.append((edge_id, tuple(variables)))

    def getAllSubscriptionResults(self) -> dict:
        result = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return result


def fake_traci(frames: list[dict]) -> SimpleNamespace:
    return SimpleNamespace(constants=IDS, edge=FakeEdgeAPI(frames))


def frame(**per_edge: tuple[list[str], float]) -> dict:
    """``I_0=(["veh"], 13.9)`` → 一条订阅结果。"""
    return {
        edge_id: {
            IDS.LAST_STEP_VEHICLE_ID_LIST: vehicles,
            IDS.LAST_STEP_MEAN_SPEED: speed,
            IDS.LAST_STEP_VEHICLE_NUMBER: len(vehicles),
        }
        for edge_id, (vehicles, speed) in per_edge.items()
    }


def test_first_update_counts_everything_on_the_edge() -> None:
    traci = fake_traci([frame(I_0=(["v1", "v2"], 20.0))])
    occupancy = EdgeOccupancy(traci, ["I_0"])
    assert occupancy.update() == [("v1", "I_0"), ("v2", "I_0")]


def test_only_new_vehicles_are_reported() -> None:
    traci = fake_traci(
        [
            frame(I_0=(["v1", "v2"], 20.0)),
            frame(I_0=(["v1", "v2", "v3"], 18.0)),
            frame(I_0=(["v2", "v3"], 18.0)),
        ]
    )
    occupancy = EdgeOccupancy(traci, ["I_0"])
    assert occupancy.update() == [("v1", "I_0"), ("v2", "I_0")]
    assert occupancy.update() == [("v3", "I_0")]
    assert occupancy.update() == []  # v1 离开不产生"进入"


def test_order_is_deterministic_across_edges() -> None:
    traci = fake_traci([frame(I_1=(["b", "a"], 20.0), I_0=(["z"], 20.0))])
    occupancy = EdgeOccupancy(traci, ["I_0", "I_1"])
    assert occupancy.update() == [("z", "I_0"), ("a", "I_1"), ("b", "I_1")]


def test_subscribes_three_variables_per_edge() -> None:
    traci = fake_traci([frame(I_0=([], 0.0), I_1=([], 0.0))])
    occupancy = EdgeOccupancy(traci, ["I_0", "I_1"])
    occupancy.subscribe()
    assert len(traci.edge.subscribed) == 2
    for _, variables in traci.edge.subscribed:
        assert variables == (
            IDS.LAST_STEP_VEHICLE_ID_LIST,
            IDS.LAST_STEP_MEAN_SPEED,
            IDS.LAST_STEP_VEHICLE_NUMBER,
        )


def test_exposes_speed_and_count_for_delay_accounting() -> None:
    traci = fake_traci([frame(I_0=(["v1"], 13.9))])
    occupancy = EdgeOccupancy(traci, ["I_0"])
    occupancy.update()
    assert occupancy.mean_speeds() == {"I_0": 13.9}
    assert occupancy.vehicle_counts() == {"I_0": 1}


def test_rejects_empty_edge_list() -> None:
    with pytest.raises(ValueError):
        EdgeOccupancy(fake_traci([]), [])
