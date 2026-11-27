"""M2 仿真内核：TraCI 主循环、边订阅、损伤、失效执行、采集。"""

from roadpms.simulation.damage import damage_delta, damage_from_config

__all__ = ["damage_delta", "damage_from_config"]
