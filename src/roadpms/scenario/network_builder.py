"""路网生成（P1a）。

拓扑（ADR-0005 + ADR-0009）::

    主环线  I_0..I_{n-1}   3 车道, 100 km/h, 每段 2000 m  → 合计 50 km
    辅路    R_0..R_{n-1}   2 车道,  60 km/h, 每段 2000 m  （平行，径向偏移）
    联络线  C_i / C_i_r    每个节点一条（双向两条有向边）

为什么每个节点都要联络线：主环线是**单向**的，若只在两端设联络线，
中间任一 I_i 全封时，车辆在 N_i 无路可走 → 排队直到 SUMO 传送，指标失真。
每节点一条后，任一段封闭都能"下一出口绕行"，绕行代价 = 1 段辅路。

注意：`length` 显式写入 plain XML，几何弦长与逻辑长度解耦，
保证 25 × 2000 m 精确等于 50 km（不依赖圆周率取整）。
"""

from __future__ import annotations

import math
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from roadpms.common.config import Config
from roadpms.common.paths import sumo_tool


@dataclass(frozen=True, slots=True)
class NetworkPlan:
    """不依赖 SUMO 的纯计算结果，用于 --dry-run 与自检。"""

    segments: int
    segment_length_m: float
    lanes: int
    total_length_km: float
    relief_route: bool
    connectors: int
    edges: tuple[str, ...] = field(default_factory=tuple)
    main_speed_ms: float = 100 / 3.6
    relief_lanes: int = 2
    relief_offset_m: float = 80.0
    relief_speed_ms: float = 60 / 3.6
    connector_speed_ms: float = 40 / 3.6

    @property
    def main_edges(self) -> int:
        return len(self.edges) or self.segments

    @property
    def relief_edges(self) -> int:
        return self.segments if self.relief_route else 0


def plan_network(config: Config) -> NetworkPlan:
    segments = config.as_int("network.segments")
    length_m = config.as_float("network.segment_length_m")
    total_km = segments * length_m / 1000.0
    target_km = config.as_float("network.target_length_km")
    tolerance_km = config.get("network.length_tolerance_km", 0.5)

    if abs(total_km - target_km) > float(tolerance_km):
        raise ValueError(
            f"网络长度不满足目标：{segments} × {length_m} m = {total_km:.2f} km，"
            f"目标 {target_km:.2f} km（容差 ±{tolerance_km} km）。"
            "请调整 network.segments 或 segment_length_m。"
        )

    # 命名约定在 P1 固化：主环线 I_0..I_{n-1}，辅路 R_0..R_{n-1}
    edges = tuple(f"I_{i}" for i in range(segments))
    return NetworkPlan(
        segments=segments,
        segment_length_m=length_m,
        lanes=config.as_int("network.lanes"),
        total_length_km=total_km,
        relief_route=bool(config.get("network.relief_route", True)),
        connectors=config.as_int("network.connectors"),
        edges=edges,
        main_speed_ms=config.as_float("network.speed_limit_kmh") / 3.6,
        relief_lanes=config.as_int("network.relief_lanes"),
        relief_offset_m=config.as_float("network.relief_offset_m"),
        relief_speed_ms=config.as_float("network.relief_speed_limit_kmh") / 3.6,
        connector_speed_ms=config.as_float("network.connector_speed_limit_kmh") / 3.6,
    )


# ---------------------------------------------------------------------------
# plain XML 渲染（纯函数，可单测，不需要 SUMO）
# ---------------------------------------------------------------------------
def ring_radius(plan: NetworkPlan) -> float:
    """使相邻节点弦长恰为 segment_length_m 的圆半径。"""
    return plan.segment_length_m / (2.0 * math.sin(math.pi / plan.segments))


def node_coordinates(plan: NetworkPlan) -> dict[str, tuple[float, float]]:
    radius = ring_radius(plan)
    coords: dict[str, tuple[float, float]] = {}
    for i in range(plan.segments):
        angle = 2.0 * math.pi * i / plan.segments
        coords[f"N_{i}"] = (radius * math.cos(angle), radius * math.sin(angle))
        if plan.relief_route:
            outer = radius + plan.relief_offset_m
            coords[f"M_{i}"] = (outer * math.cos(angle), outer * math.sin(angle))
    return coords


def render_nodes(plan: NetworkPlan) -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<nodes>"]
    for node_id, (x, y) in node_coordinates(plan).items():
        lines.append(f'    <node id="{node_id}" x="{x:.2f}" y="{y:.2f}" type="priority"/>')
    lines.append("</nodes>")
    return "\n".join(lines) + "\n"


def render_edges(plan: NetworkPlan) -> str:
    speed_ms = plan.relief_speed_ms
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<edges>"]
    for i in range(plan.segments):
        nxt = (i + 1) % plan.segments
        lines.append(
            f'    <edge id="I_{i}" from="N_{i}" to="N_{nxt}" '
            f'numLanes="{plan.lanes}" speed="{plan.main_speed_ms:.2f}" '
            f'length="{plan.segment_length_m:.1f}" priority="2"/>'
        )
    if plan.relief_route:
        for i in range(plan.segments):
            nxt = (i + 1) % plan.segments
            lines.append(
                f'    <edge id="R_{i}" from="M_{i}" to="M_{nxt}" '
                f'numLanes="{plan.relief_lanes}" speed="{speed_ms:.2f}" '
                f'length="{plan.segment_length_m:.1f}" priority="1"/>'
            )
        for i in range(plan.segments):
            lines.append(
                f'    <edge id="C_{i}" from="N_{i}" to="M_{i}" '
                f'numLanes="1" speed="{plan.connector_speed_ms:.2f}" '
                f'length="{plan.relief_offset_m:.1f}" priority="0"/>'
            )
            lines.append(
                f'    <edge id="C_{i}_r" from="M_{i}" to="N_{i}" '
                f'numLanes="1" speed="{plan.connector_speed_ms:.2f}" '
                f'length="{plan.relief_offset_m:.1f}" priority="0"/>'
            )
    lines.append("</edges>")
    return "\n".join(lines) + "\n"


def connection_rows(plan: NetworkPlan) -> list[tuple[str, str]]:
    """每节点 3 条：直行、出主路、回主路。"""
    rows: list[tuple[str, str]] = []
    for i in range(plan.segments):
        prev = (i - 1) % plan.segments
        rows.append((f"I_{prev}", f"I_{i}"))
        if plan.relief_route:
            rows.append((f"I_{prev}", f"C_{i}"))
            rows.append((f"C_{i}_r", f"I_{i}"))
            rows.append((f"R_{prev}", f"R_{i}"))
            rows.append((f"R_{prev}", f"C_{i}_r"))
            rows.append((f"C_{i}", f"R_{i}"))
    return rows


def render_connections(plan: NetworkPlan) -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<connections>"]
    for src, dst in connection_rows(plan):
        lines.append(f'    <connection from="{src}" to="{dst}"/>')
    lines.append("</connections>")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 落盘 + netconvert
# ---------------------------------------------------------------------------
def write_plain_files(plan: NetworkPlan, out_dir: str | Path) -> dict[str, Path]:
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    files = {
        "nodes": target / "network.nod.xml",
        "edges": target / "network.edg.xml",
        "connections": target / "network.con.xml",
    }
    files["nodes"].write_text(render_nodes(plan), encoding="utf-8")
    files["edges"].write_text(render_edges(plan), encoding="utf-8")
    files["connections"].write_text(render_connections(plan), encoding="utf-8")
    return files


def build_network(config: Config, out_dir: str | Path) -> Path:
    """生成 plain XML，调用 netconvert，返回 .net.xml 路径。"""
    plan = plan_network(config)
    target = Path(out_dir)
    files = write_plain_files(plan, target)
    net_file = target / "network.net.xml"

    netconvert = sumo_tool("netconvert")
    command = [
        str(netconvert),
        "--node-files", str(files["nodes"]),
        "--edge-files", str(files["edges"]),
        "--connection-files", str(files["connections"]),
        "--output-file", str(net_file),
        "--no-turnarounds", "true",
        "--junctions.corner-detail", "0",
        "--offset.disable-normalization", "true",
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            "netconvert 失败：\n" + (result.stderr or result.stdout or "（无输出）")
        )
    if not net_file.exists():
        raise RuntimeError(f"netconvert 未生成 {net_file}")

    validate_network(plan, net_file)
    return net_file


def validate_network(plan: NetworkPlan, net_file: str | Path) -> None:
    """用 sumolib 回读，校验边数与总长（防止 netconvert 静默合并/裁剪）。"""
    from roadpms.common.paths import ensure_sumo_tools_on_path

    ensure_sumo_tools_on_path()
    import sumolib  # noqa: PLC0415  (可选依赖，仅在构建时导入)

    net = sumolib.net.readNet(str(net_file))
    main = [edge for edge in net.getEdges() if edge.getID().startswith("I_")]
    if len(main) != plan.segments:
        raise RuntimeError(f"主环线边数不符：期望 {plan.segments}，实际 {len(main)}")
    total_m = sum(edge.getLength() for edge in main)
    if abs(total_m - plan.total_length_km * 1000.0) > 1.0:
        raise RuntimeError(
            f"主环线总长不符：期望 {plan.total_length_km * 1000:.0f} m，实际 {total_m:.1f} m"
        )
