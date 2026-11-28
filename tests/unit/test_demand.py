"""需求生成的纯函数测试（P1b）。

锁三件事：
1. 过边总数**恰好**等于 target（不是"差不多"）；
2. 边流量有显著差异（否则 A3 与 A2 无法区分）；
3. 份额分配与 SUMO 路线文件结构正确。
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from roadpms.common.config import load_config
from roadpms.scenario.demand import plan_demand, render_routes, split_by_share
from roadpms.scenario.network_builder import plan_network

CFG = load_config("config/scenario.yaml", "config/damage_model.yaml")
PLAN = plan_network(CFG)


def test_total_passes_is_exact() -> None:
    demand = plan_demand(CFG, PLAN)
    assert demand.total_passes == CFG.as_int("simulation.target_edge_passes")
    assert demand.total_vehicles == sum(route.vehicles for route in demand.routes)


def test_traffic_is_heterogeneous() -> None:
    counts = plan_demand(CFG, PLAN).passes_per_edge()
    busiest, quietest = max(counts.values()), min(counts.values())
    assert busiest / quietest >= 1.8, (
        "边流量差异不足 1.8× → priority_score 的 traffic 项近似常数，"
        "A3 会退化成 A2（见 ADR-0010）"
    )


def test_routes_only_use_existing_edges() -> None:
    demand = plan_demand(CFG, PLAN)
    known = set(PLAN.edges)
    for route in demand.routes:
        assert set(route.edges) <= known
        assert len(route.edges) == len(set(route.edges))


def test_short_loop_starts_are_wrapped() -> None:
    demand = plan_demand(CFG, PLAN)
    short = next(route for route in demand.routes if route.route_id == "short_1")
    assert short.edges[0] == "I_12"


def test_split_by_share_is_exact() -> None:
    counts = split_by_share(101, {"a": 0.5, "b": 0.3, "c": 0.2})
    assert sum(counts.values()) == 101
    assert counts["a"] == 51


def test_split_rejects_bad_shares() -> None:
    with pytest.raises(ValueError):
        split_by_share(10, {"a": 0.5, "b": 0.4})


def test_rendered_xml_is_well_formed() -> None:
    demand = plan_demand(CFG, PLAN)
    root = ET.fromstring(render_routes(CFG, demand))
    types = {node.get("id") for node in root if node.tag == "vType"}
    assert types == set(CFG.require("fleet"))
    flows = [node for node in root if node.tag == "flow"]
    assert flows
    assert sum(int(flow.get("number")) for flow in flows) == demand.total_vehicles
    for flow in flows:
        assert int(flow.get("begin")) >= 0
        assert int(flow.get("end")) <= CFG.as_float("simulation.duration_s")
