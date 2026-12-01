"""sumocfg 生成（P1b）。

注意：step-length 必须与 config/scenario.yaml#simulation.step_length_s 一致，
否则健康度扣减、快照间隔与预测视野三者会对不上（很多 SUMO 项目的隐性 bug）。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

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
    </processing>{routing}
    <report>
        <no-step-log value="true"/>
        <duration-log.statistics value="true"/>
    </report>
</configuration>
"""


def render_sumocfg(
    *,
    net_file: str,
    route_file: str,
    end: float,
    step_length: float,
    teleport: int = 300,
    rerouting: Mapping[str, Any] | None = None,
) -> str:
    """``rerouting`` 非空时打开 SUMO 的 rerouting device。

    这是**按实时行程时间**重路由，不是"只对封道重路由"。默认关闭（ADR-0015）：

    * 无失效时它完全无害（实测 10,000 过边 / 0 次传送）；
    * 一旦主环线出现降速段，车辆就整段绕到辅路，主环线因此少扣血、少失效，
      形成"越烂越不扣血"的自反馈——辅路无容量约束时绕行是免费的。
      实测 do_nothing 过边 6,452/10,000、失效 15 -> 1。

    要做真实路径选择，先给辅路加容量/拥挤模型（.agent/OPEN.md#O-10）。
    """
    routing = ""
    if rerouting:
        routing = (
            "\n    <routing>"
            f"\n        <device.rerouting.probability value=\"{rerouting['probability']}\"/>"
            f"\n        <device.rerouting.period value=\"{rerouting['period_s']}\"/>"
            "\n    </routing>"
        )
    return _TEMPLATE.format(
        net_file=net_file,
        route_file=route_file,
        end=end,
        step_length=step_length,
        teleport=teleport,
        routing=routing,
    )


def write_sumocfg(
    config: Config,
    out_path: str | Path,
    *,
    net_file: str = "network.net.xml",
    route_file: str = "../demand/demand.rou.xml",
) -> Path:
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    rerouting = None
    if bool(config.get("routing.enabled", False)):
        rerouting = {
            "probability": config.get("routing.probability", 1.0),
            "period_s": config.get("routing.period_s", 60),
        }
    target.write_text(
        render_sumocfg(
            net_file=net_file,
            route_file=route_file,
            end=config.as_float("simulation.duration_s"),
            step_length=config.as_float("simulation.step_length_s"),
            rerouting=rerouting,
        ),
        encoding="utf-8",
    )
    return target
