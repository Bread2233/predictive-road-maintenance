"""M1 场景生成：50 km 路网、20 个桥隧资产、车队与需求、伤害系数校准。

产出（默认写到 data/network、data/demand、data/assets）：
    network.nod.xml / network.edg.xml / network.con.xml
    network.net.xml              （netconvert 产物）
    demand.rou.xml               （flows + vTypes）
    assets.csv                   （20 个桥/隧资产登记）
    scenario.sumocfg
"""

from roadpms.scenario.calibration import estimate_scale_k, mean_unit_damage
from roadpms.scenario.network_builder import NetworkPlan, plan_network

__all__ = ["NetworkPlan", "estimate_scale_k", "mean_unit_damage", "plan_network"]
