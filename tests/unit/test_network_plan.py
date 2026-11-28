"""路网 plain XML 的纯函数测试（不需要 SUMO）+ 一次 netconvert 集成测试。

这些断言锁的是 ADR-0005/0009 的三条硬约束：
1. 主环线恰好 25 段 × 2000 m = 50 km；
2. 每个节点都有出主路 / 回主路的联络线；
3. 任一段主环线全封后，仍存在绕行路径。
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from roadpms.common.config import load_config
from roadpms.scenario.network_builder import (
    build_network,
    connection_rows,
    node_coordinates,
    plan_network,
    render_connections,
    render_edges,
    render_nodes,
)

CFG = load_config("config/scenario.yaml")


def test_plan_matches_required_scale() -> None:
    plan = plan_network(CFG)
    assert plan.segments == 25
    assert plan.total_length_km == pytest.approx(50.0)
    assert len(plan.edges) == 25
    assert plan.edges[0] == "I_0"


def test_two_rings_of_nodes() -> None:
    plan = plan_network(CFG)
    coords = node_coordinates(plan)
    assert len(coords) == 2 * plan.segments
    assert {name[0] for name in coords} == {"N", "M"}


def test_edge_lengths_are_exact() -> None:
    plan = plan_network(CFG)
    edges = {edge.get("id"): edge for edge in ET.fromstring(render_edges(plan))}
    assert len(edges) == 4 * plan.segments  # 25 I + 25 R + 50 C
    for i in range(plan.segments):
        assert float(edges[f"I_{i}"].get("length")) == pytest.approx(plan.segment_length_m)
        assert float(edges[f"R_{i}"].get("length")) == pytest.approx(plan.segment_length_m)
    assert float(edges["C_0"].get("length")) == pytest.approx(plan.relief_offset_m)
    assert edges["I_0"].get("numLanes") == str(plan.lanes)
    assert edges["R_0"].get("numLanes") == str(plan.relief_lanes)


def test_every_node_has_exit_and_reentry() -> None:
    plan = plan_network(CFG)
    rows = connection_rows(plan)
    assert len(rows) == plan.segments * 6
    for i in range(plan.segments):
        prev = (i - 1) % plan.segments
        assert (f"I_{prev}", f"I_{i}") in rows
        assert (f"I_{prev}", f"C_{i}") in rows      # 出主路
        assert (f"C_{i}_r", f"I_{i}") in rows      # 回主路
        assert (f"R_{prev}", f"R_{i}") in rows
        assert (f"R_{prev}", f"C_{i}_r") in rows
        assert (f"C_{i}", f"R_{i}") in rows


def test_plain_xml_is_well_formed() -> None:
    plan = plan_network(CFG)
    for text in (render_nodes(plan), render_edges(plan), render_connections(plan)):
        ET.fromstring(text)


@pytest.mark.needs_sumo
def test_netconvert_builds_connected_network(tmp_path) -> None:
    from roadpms.common.paths import ensure_sumo_tools_on_path

    net_file = build_network(CFG, tmp_path)
    assert net_file.exists() and net_file.stat().st_size > 10_000

    ensure_sumo_tools_on_path()
    import sumolib

    net = sumolib.net.readNet(str(net_file))
    edges = {edge.getID(): edge for edge in net.getEdges()}
    assert len(edges) == 100
    assert not [eid for eid, edge in edges.items() if not edge.getOutgoing()]

    # 任一段主环线全封，仍能从 N_i 绕到 N_{i+1}
    def successors(edge_id: str) -> list[str]:
        return [edge.getID() for edge in edges[edge_id].getOutgoing()]

    for i in range(25):
        closed, goal = f"I_{i}", f"N_{(i + 1) % 25}"
        start = [
            eid for eid, edge in edges.items()
            if edge.getFromNode().getID() == f"N_{i}" and eid != closed
        ]
        seen, stack, reachable = set(start), list(start), False
        while stack:
            current = stack.pop()
            if edges[current].getToNode().getID() == goal:
                reachable = True
                break
            for nxt in successors(current):
                if nxt != closed and nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        assert reachable, f"{closed} 封闭后无绕行路径"
