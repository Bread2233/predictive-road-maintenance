"""TraCI 主循环（P2 实现）。

每一步的顺序（顺序即语义，改动需写 DECISIONS.md）：

    1. traci.simulationStep()
    2. 边订阅差分 → 本步新增的 (vehicle, edge) 对 → 造 Passage（含 damage_delta）
    3. 批量 INSERT passage_event（触发器扣血、归零记失效）
    4. 读回状态变化 → actuator 执行限速/封道/重路由
    5. 按间隔写 edge_health_history（预测输入）与 kpi_timeseries
    6. 按策略间隔调用 maintenance.scheduler（派工）

性能要点：**不要**逐车调用 traci.vehicle.getRoadID()。
改成 ``traci.edge.subscribe(edge_id, [LAST_STEP_VEHICLE_ID_LIST])``，
一步一次 ``traci.edge.getAllSubscriptionResults()``，复杂度从 O(车×边) 降到 O(边)。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from roadpms.common.config import Config


@dataclass
class SimulationResult:
    run_id: str
    db_path: Path
    steps: int
    passages: int
    wall_clock_s: float


class SimulationRunner:
    """一次完整运行的编排器。"""

    def __init__(self, config: Config, *, run_id: str, db_path: str | Path):
        self.config = config
        self.run_id = run_id
        self.db_path = Path(db_path)

    def run(self) -> SimulationResult:  # pragma: no cover - P2
        raise NotImplementedError(
            "P2 实现：TraCI 主循环 + 边订阅差分 + 批量落库（见模块 docstring 的 6 步顺序）"
        )
