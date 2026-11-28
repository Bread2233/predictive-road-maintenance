"""需求生成（P1b）：短环 + 全环，让边流量出现 2 倍差异。

为什么必须异质：`v_maintenance_candidates.priority_score` 里 traffic 占 0.25。
若 25 条边流量相同，这一项退化成常数，A3（按流量排序）≈ A2（只看健康度），
"DB 驱动的优先级"就没有可测的贡献（见 ADR-0008 与 .agent/STATE.md）。

规模口径：题目要的是 **10,000 次过边**，不是 10,000 辆车。
    passes = Σ 车辆数 × 该车路线边数
本模块先解出整数车辆数，再断言 passes 恰好等于 target，不做"差不多"。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from roadpms.common.config import Config
from roadpms.scenario.network_builder import NetworkPlan

# SUMO vType 的动力学参数（经验值，只影响通行时间，不影响损伤）
_VTYPE_PARAMS = {
    "passenger": {"length": 4.5, "maxSpeed": 40.0, "accel": 2.6, "decel": 4.5, "sigma": 0.5},
    "delivery": {"length": 6.5, "maxSpeed": 30.0, "accel": 2.0, "decel": 4.0, "sigma": 0.5},
    "truck": {"length": 12.0, "maxSpeed": 25.0, "accel": 1.2, "decel": 3.5, "sigma": 0.5},
    "trailer": {"length": 16.5, "maxSpeed": 22.0, "accel": 0.8, "decel": 3.0, "sigma": 0.5},
}


@dataclass(frozen=True, slots=True)
class RouteSpec:
    route_id: str
    edges: tuple[str, ...]
    vehicles: int

    @property
    def passes(self) -> int:
        return len(self.edges) * self.vehicles


@dataclass(frozen=True, slots=True)
class DemandPlan:
    routes: tuple[RouteSpec, ...]
    total_vehicles: int
    total_passes: int
    window_s: tuple[float, float]

    def passes_per_edge(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for route in self.routes:
            for edge in route.edges:
                counts[edge] = counts.get(edge, 0) + route.vehicles
        return counts


def split_by_share(total: int, shares: Mapping[str, float]) -> dict[str, int]:
    """按份额分配整数，用最大余数法保证和恰好等于 total。"""
    if abs(sum(shares.values()) - 1.0) > 1e-9:
        raise ValueError(f"份额之和必须为 1，实际 {sum(shares.values()):.6f}")
    raw = {name: total * share for name, share in shares.items()}
    base = {name: int(math.floor(value)) for name, value in raw.items()}
    remainder = total - sum(base.values())
    order = sorted(raw, key=lambda name: raw[name] - base[name], reverse=True)
    for name in order[:remainder]:
        base[name] += 1
    return base


def plan_demand(config: Config, plan: NetworkPlan) -> DemandPlan:
    target = config.as_int("simulation.target_edge_passes")
    short_edges = config.as_int("demand.short_loop.edges")
    starts: Sequence[int] = config.require("demand.short_loop.starts")
    share = config.as_float("demand.short_loop.share")

    ideal = int(round(target * share / len(starts) / short_edges))
    per_loop = 0
    for candidate in range(ideal, 0, -1):
        remaining = target - candidate * len(starts) * short_edges
        if remaining > 0 and remaining % plan.segments == 0:
            per_loop = candidate
            break
    if per_loop == 0:
        raise ValueError(
            f"无法用 {len(starts)} 条短环（各 {short_edges} 边）凑出恰好 {target} 次过边；"
            "请调整 demand.short_loop 或 simulation.target_edge_passes"
        )

    routes: list[RouteSpec] = []
    for index, start in enumerate(starts):
        edges = tuple(plan.edges[(start + k) % plan.segments] for k in range(short_edges))
        routes.append(RouteSpec(f"short_{index}", edges, per_loop))
    n_long = (target - per_loop * len(starts) * short_edges) // plan.segments
    routes.append(RouteSpec("long", plan.edges, n_long))

    window = tuple(config.require("demand.departure_window_s"))
    total_vehicles = sum(route.vehicles for route in routes)
    total_passes = sum(route.passes for route in routes)
    if total_passes != target:  # 双重保险：整数解算错时立即炸，不要静默偏 3%
        raise ValueError(f"过边总数 {total_passes} != 目标 {target}")
    return DemandPlan(tuple(routes), total_vehicles, total_passes, (float(window[0]), float(window[1])))


def render_routes(config: Config, demand: DemandPlan) -> str:
    fleet: Mapping[str, Mapping[str, object]] = config.require("fleet")
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<routes>"]
    for name, spec in fleet.items():
        vclass = str(spec["sumo_vclass"])
        params = _VTYPE_PARAMS.get(vclass, _VTYPE_PARAMS["passenger"])
        attr = " ".join(f'{key}="{value}"' for key, value in params.items())
        lines.append(f'    <vType id="{name}" vClass="{vclass}" {attr}/>')

    for route in demand.routes:
        lines.append(f'    <route id="{route.route_id}" edges="{" ".join(route.edges)}"/>')

    begin, end = demand.window_s
    shares = {name: float(spec["share"]) for name, spec in fleet.items()}
    for route in demand.routes:
        counts = split_by_share(route.vehicles, shares)
        for name, number in counts.items():
            if number <= 0:
                continue
            lines.append(
                f'    <flow id="{route.route_id}_{name}" type="{name}" '
                f'route="{route.route_id}" begin="{begin:.0f}" end="{end:.0f}" '
                f'number="{number}" departLane="best" departSpeed="max"/>'
            )
    lines.append("</routes>")
    return "\n".join(lines) + "\n"


def build_demand(config: Config, out_dir: str | Path, plan: NetworkPlan) -> Path:
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    demand = plan_demand(config, plan)
    path = target / "demand.rou.xml"
    path.write_text(render_routes(config, demand), encoding="utf-8")
    return path
