"""采集器（P2）：把 TraCI 观测转成 KPI / 交通量窗口。

规则：
* 每 snapshot_interval_s 写一次 edge_health_history（预测的输入，别写太密）；
* 每 kpi_interval_s 写一次 kpi_timeseries（可用率/方差的时间序列）；
* 每个调度窗口写一次 edge_traffic_window（调度排序与用户成本输入）。

延误口径（与 ``edge_delay_seconds`` 一致）：
    某步某边有 n 辆车、均速 v，则这一步的延误 = n · dt · (1 − v / v_free)
按窗口累加即"车·秒"延误。v 取订阅到的 ``LAST_STEP_MEAN_SPEED``，
不用逐车旅行时间——后者需要额外的进出时刻配对，收益不抵复杂度。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

TRUCK_VCLASSES = ("truck", "trailer", "bus")


def edge_delay_seconds(*, travel_time_s: float, free_flow_s: float, passes: int) -> float:
    """单边单窗口的总延误（秒）。"""
    return max(0.0, travel_time_s - free_flow_s) * passes


def aggregate_window(
    *,
    window_start: int,
    window_end: int,
    per_edge: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """把 {edge_id: {passes, truck_passes, avg_speed_ms, delay_s}} 拍平成入库行。"""
    return [
        {
            "edge_id": edge_id,
            "window_start": window_start,
            "window_end": window_end,
            "passes": int(stats.get("passes", 0)),
            "truck_passes": int(stats.get("truck_passes", 0)),
            "avg_speed_ms": stats.get("avg_speed_ms"),
            "delay_s": float(stats.get("delay_s", 0.0)),
        }
        for edge_id, stats in per_edge.items()
    ]


@dataclass
class _EdgeWindow:
    passes: int = 0
    truck_passes: int = 0
    speed_sum: float = 0.0
    speed_samples: int = 0
    delay_s: float = 0.0


@dataclass
class TrafficAccumulator:
    """按调度窗口累积每条边的通过数 / 卡车数 / 均速 / 延误。

    与 ``EdgeOccupancy`` 解耦：前者只给"本步新进入"和"本步瞬时状态"，
    这里负责跨步求和，flush 后清零开始下一个窗口。
    """

    edge_ids: tuple[str, ...]
    free_flow_ms: Mapping[str, float]
    dt_s: float = 1.0
    _stats: dict[str, _EdgeWindow] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._stats = {edge_id: _EdgeWindow() for edge_id in self.edge_ids}
        missing = [e for e in self.edge_ids if e not in self.free_flow_ms]
        if missing:
            raise ValueError(f"缺少自由流速度：{missing[:3]}…")

    def add_passage(self, edge_id: str, vclass: str) -> None:
        stats = self._stats[edge_id]
        stats.passes += 1
        if vclass in TRUCK_VCLASSES:
            stats.truck_passes += 1

    def observe(self, mean_speeds: Mapping[str, float], vehicle_counts: Mapping[str, int]) -> None:
        """记录一步的瞬时状态（n 辆、均速 v）→ 累加车·秒延误。"""
        for edge_id, stats in self._stats.items():
            count = int(vehicle_counts.get(edge_id, 0))
            if count <= 0:
                continue
            speed = float(mean_speeds.get(edge_id, 0.0))
            free = float(self.free_flow_ms[edge_id])
            if speed > 0:
                stats.speed_sum += speed
                stats.speed_samples += 1
                ratio = min(speed / free, 1.0) if free > 0 else 1.0
            else:
                ratio = 0.0
            stats.delay_s += count * self.dt_s * (1.0 - ratio)

    def flush(self, window_start: int, window_end: int) -> list[dict[str, Any]]:
        per_edge = {
            edge_id: {
                "passes": stats.passes,
                "truck_passes": stats.truck_passes,
                "avg_speed_ms": (
                    round(stats.speed_sum / stats.speed_samples, 3)
                    if stats.speed_samples
                    else None
                ),
                "delay_s": round(stats.delay_s, 3),
            }
            for edge_id, stats in self._stats.items()
        }
        self._stats = {edge_id: _EdgeWindow() for edge_id in self.edge_ids}
        return aggregate_window(
            window_start=window_start, window_end=window_end, per_edge=per_edge
        )
