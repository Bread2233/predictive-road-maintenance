"""交通量窗口累加器的纯逻辑测试（不需要 SUMO）。"""

from __future__ import annotations

import pytest

from roadpms.simulation.collectors import TrafficAccumulator

FREE = 27.78  # 100 km/h


def make(dt: float = 1.0) -> TrafficAccumulator:
    return TrafficAccumulator(
        edge_ids=("I_0", "I_1"), free_flow_ms={"I_0": FREE, "I_1": FREE}, dt_s=dt
    )


def test_counts_passes_and_trucks() -> None:
    acc = make()
    acc.add_passage("I_0", "passenger")
    acc.add_passage("I_0", "truck")
    acc.add_passage("I_0", "delivery")
    rows = {row["edge_id"]: row for row in acc.flush(0, 3600)}
    assert rows["I_0"]["passes"] == 3
    assert rows["I_0"]["truck_passes"] == 1
    assert rows["I_1"]["passes"] == 0


def test_delay_is_vehicle_seconds_at_half_speed() -> None:
    acc = make()
    acc.observe({"I_0": FREE / 2}, {"I_0": 2})
    row = {r["edge_id"]: r for r in acc.flush(0, 60)}["I_0"]
    assert row["delay_s"] == pytest.approx(2 * 1.0 * 0.5)


def test_stopped_vehicles_accrue_full_delay() -> None:
    acc = make()
    acc.observe({"I_0": 0.0}, {"I_0": 3})
    row = {r["edge_id"]: r for r in acc.flush(0, 60)}["I_0"]
    assert row["delay_s"] == pytest.approx(3.0)
    assert row["avg_speed_ms"] is None  # 没有有效速度样本


def test_no_delay_when_faster_than_free_flow() -> None:
    acc = make()
    acc.observe({"I_0": FREE * 1.2}, {"I_0": 4})
    row = {r["edge_id"]: r for r in acc.flush(0, 60)}["I_0"]
    assert row["delay_s"] == 0.0


def test_empty_edges_are_still_emitted() -> None:
    """窗口行必须覆盖全部 25 条边：调度视图 LEFT JOIN 需要零流量边也在。"""
    rows = make().flush(0, 3600)
    assert {r["edge_id"] for r in rows} == {"I_0", "I_1"}
    assert all(r["passes"] == 0 for r in rows)


def test_flush_resets_window() -> None:
    acc = make()
    acc.add_passage("I_0", "truck")
    acc.observe({"I_0": FREE / 2}, {"I_0": 1})
    first = {r["edge_id"]: r for r in acc.flush(0, 3600)}["I_0"]
    second = {r["edge_id"]: r for r in acc.flush(3600, 7200)}["I_0"]
    assert first["passes"] == 1 and first["delay_s"] > 0
    assert second["passes"] == 0 and second["delay_s"] == 0


def test_missing_free_flow_speed_is_rejected() -> None:
    with pytest.raises(ValueError):
        TrafficAccumulator(edge_ids=("I_0",), free_flow_ms={})
