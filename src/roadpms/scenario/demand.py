"""需求生成（P1 实现）。

★ 关键换算（早期最容易搞错的地方）：
    题目说的 10,000 是「过边次数」，不是车辆数。
    一辆车跑满一圈 = 25 次过边，所以 10,000 次过边 ≈ 400 车次 × 25 边。
    需求必须按 target_edge_passes 反推，否则场景规模会被放大 25 倍。
"""

from __future__ import annotations

from collections.abc import Mapping

from roadpms.common.config import Config


def estimate_vehicles_per_hour(
    *, target_edge_passes: int, duration_s: float, edges_per_trip: int
) -> float:
    if duration_s <= 0 or edges_per_trip <= 0:
        raise ValueError("duration_s 与 edges_per_trip 必须为正")
    trips = target_edge_passes / edges_per_trip
    return trips / (duration_s / 3600.0)


def fleet_rows(config: Config) -> list[dict]:
    fleet = config.require("fleet")
    return [
        {"name": name, **dict(spec)} for name, spec in fleet.items()
    ]


def build_demand(config: Config, out_dir: str):  # pragma: no cover - P1
    """生成 .rou.xml（vType + flow），并返回文件路径。"""
    raise NotImplementedError(
        "P1 实现：按 estimate_vehicles_per_hour 生成 flow；"
        "vType 从 damage_model.yaml#fleet 映射到 SUMO vClass"
    )
