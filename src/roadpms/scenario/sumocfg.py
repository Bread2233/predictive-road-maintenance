"""sumocfg 生成（P1 实现）。

注意：step-length 必须与 config/scenario.yaml#simulation.step_length_s 一致，
否则健康度扣减、快照间隔与预测视野三者会对不上（这正是很多 SUMO 项目的隐性 bug）。
"""

from __future__ import annotations

from pathlib import Path

from roadpms.common.config import Config

_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<configuration>
    <input>
        <net-file value="{net_file}"/>
        <route-files value="{route_file}"/>
    </input>
    <time>
        <begin value="0"/>
        <end value="{end}"/>
        <step-length value="{step_length}"/>
    </time>
    <processing>
        <time-to-teleport value="{teleport}"/>
    </processing>
    <report>
        <no-step-log value="true"/>
        <duration-log.disable value="true"/>
    </report>
</configuration>
"""


def render_sumocfg(
    *, net_file: str, route_file: str, end: float, step_length: float, teleport: int = 300
) -> str:
    return _TEMPLATE.format(
        net_file=net_file,
        route_file=route_file,
        end=end,
        step_length=step_length,
        teleport=teleport,
    )


def write_sumocfg(config: Config, out_path: str | Path) -> Path:  # pragma: no cover - P1
    raise NotImplementedError("P1 实现：用 render_sumocfg 落盘 .sumocfg")
