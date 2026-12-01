"""sumocfg 生成：动态重路由是**默认关闭**的开关（ADR-0015）。

为什么值得一条测试：打开 rerouting 会让过边数从 10,000 掉到 6,452（无辅路容量
约束时绕行免费），而 `_assert_scale` 只在跑完后才炸——配错了要等几分钟才知道。
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from roadpms.common.config import load_config
from roadpms.scenario.sumocfg import render_sumocfg

CFG = load_config("config/scenario.yaml")


def _render(**kwargs) -> ET.Element:
    text = render_sumocfg(
        net_file="network.net.xml",
        route_file="../demand/demand.rou.xml",
        end=CFG.as_float("simulation.duration_s"),
        step_length=CFG.as_float("simulation.step_length_s"),
        **kwargs,
    )
    return ET.fromstring(text)


def test_routing_block_absent_by_default() -> None:
    assert _render().find("routing") is None


def test_routing_block_when_requested() -> None:
    root = _render(rerouting={"probability": 1.0, "period_s": 60})
    routing = root.find("routing")
    assert routing is not None
    assert routing.find("device.rerouting.probability").get("value") == "1.0"
    assert routing.find("device.rerouting.period").get("value") == "60"


def test_scenario_ships_with_routing_off() -> None:
    assert CFG.get("routing.enabled") is False
