"""采集器（P2 实现）：把 TraCI 观测转成 KPI / 交通量窗口。

规则：
* 每 snapshot_interval_s 写一次 edge_health_history（预测的输入，别写太密）；
* 每 kpi_interval_s 写一次 kpi_timeseries（可用率/方差的时间序列）；
* 每个调度窗口写一次 edge_traffic_window（调度排序与用户成本输入）。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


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
