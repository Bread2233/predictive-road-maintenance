"""路网生成（P1 实现）。

设计：三车道主环线（50 km）+ 平行辅路 + 2 条横向联络线。
为什么必须有辅路：单点封路若没有替代路径，网络会直接死锁，
"可用率"与"全寿命成本"就失去意义（见 docs/adr/0005-network-topology.md）。

实现路线：
    1. 依 config/scenario.yaml#network 生成 hand-written plain XML
       （nodes / edges / connections），环线切 25 段 × 2000 m；
    2. 用 netconvert 编译成 .net.xml（-p 参数做投影校准）；
    3. 把主环线中 20 条边标记为 bridge / tunnel 资产（config#assets）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from roadpms.common.config import Config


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

    @property
    def main_edges(self) -> int:
        return len(self.edges) or self.segments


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
    )


def build_network(config: Config, out_dir: str | Path) -> Path:  # pragma: no cover - P1
    """生成 plain XML 并调用 netconvert，返回 .net.xml 路径。"""
    raise NotImplementedError("P1 实现：见模块 docstring 的三步路线")
