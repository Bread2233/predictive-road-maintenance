"""TraCI 主循环（P2）。

每一步的顺序（顺序即语义，改动需写 ADR）：

    1. traci.simulationStep()
    2. 边订阅差分 → 本步新增的 (vehicle, edge) 对 → 造 Passage（含 damage_delta）
    3. 批量 INSERT passage_event（触发器扣血、归零记失效）
    4. 按间隔写 edge_health_history（预测输入）与 kpi_timeseries
    5. 每个调度窗口写 edge_traffic_window（调度排序与用户成本输入）

为什么 damage 在 Python 算、扣血在 SQL 做：
    损伤是"物理模型"（四次方法则、速度因子），属于计算；扣血/分级/记失效是
    "状态机"，属于数据库。于是 Python 只 INSERT 一条事实，health 只能由触发器改，
    避免两处各写一遍导致口径漂移。

P2 的边界（明确不做）：
    * 限速/封道执行器（P3）——因此 ``closed_lanes`` 恒为 0，uptime 恒为 100%；
    * 调度派工与工单完工（P3/P4）——因此四臂在 P2 还没有差异。
    P2 只验证数据面：10,000 次过边是否一行不多、一行不少地落进 DB。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from roadpms.common.config import Config
from roadpms.common.paths import ensure_sumo_tools_on_path, sumo_binary
from roadpms.common.types import Passage
from roadpms.database import repo
from roadpms.database.bootstrap import bootstrap_run, run_notes, sumocfg_path
from roadpms.database.connection import connect
from roadpms.database.migrate import apply_migrations
from roadpms.scenario.assets import plan_assets
from roadpms.scenario.network_builder import plan_network
from roadpms.simulation.collectors import TrafficAccumulator
from roadpms.simulation.damage import damage_from_config
from roadpms.simulation.subscriptions import EdgeOccupancy


@dataclass
class SimulationResult:
    run_id: str
    db_path: Path
    steps: int
    passages: int
    failures: int
    mean_health: float
    wall_clock_s: float


class SimulationRunner:
    """一次完整运行的编排器。"""

    def __init__(
        self,
        config: Config,
        *,
        run_id: str,
        db_path: str | Path,
        steps: int | None = None,
        strategy: str | None = None,
    ):
        self.config = config
        self.run_id = run_id
        # 策略名来自 CLI 的 --strategy（= config/strategies/<name>.yaml 的文件名），
        # 不写进 yaml，避免文件名与内容两处不一致。
        self.strategy = strategy or str(config.get("policy.name", "custom"))
        self.db_path = Path(db_path)
        self.step_length = config.as_float("simulation.step_length_s")
        self.total_steps = steps or int(config.as_float("simulation.duration_s") / self.step_length)
        self.expect_full_run = steps is None

        plan = plan_network(config)
        self.edge_ids = plan.edges
        self.asset_types = {
            str(a["edge_id"]): str(a["asset_type"]) for a in plan_assets(config, plan)
        }
        self.fleet = {str(name): spec for name, spec in config.require("fleet").items()}
        self.free_flow_ms = {
            edge_id: config.as_float("network.speed_limit_kmh") / 3.6 for edge_id in self.edge_ids
        }

        self.snapshot_every = self._interval("simulation.snapshot_interval_s")
        self.kpi_every = self._interval("simulation.kpi_interval_s")
        self.window_every = max(1, config.as_int("scheduler.interval_steps"))
        self._vtype_cache: dict[str, str] = {}

    def _interval(self, key: str) -> int:
        return max(1, int(round(self.config.as_float(key) / self.step_length)))

    # ------------------------------------------------------------------
    def run(self) -> SimulationResult:
        ensure_sumo_tools_on_path()
        import traci  # noqa: PLC0415  (需要 SUMO tools 在 sys.path 上)

        cfg = sumocfg_path(self.config)
        if not cfg.exists():
            raise FileNotFoundError(
                f"找不到 {cfg}。先运行 `roadpms-build` 生成路网与需求。"
            )

        apply_migrations(self.db_path)
        con = connect(self.db_path)
        started = time.perf_counter()
        try:
            occupancy = EdgeOccupancy(traci, self.edge_ids)
            traffic = TrafficAccumulator(
                edge_ids=self.edge_ids, free_flow_ms=self.free_flow_ms, dt_s=self.step_length
            )
            seed = self.config.as_int("simulation.seed")
            command = [
                str(sumo_binary()),
                "-c",
                str(cfg),
                "--seed",
                str(seed),
                "--no-step-log",
                "true",
            ]
            traci.start(command)
            try:
                bootstrap_run(
                    con,
                    self.config,
                    run_id=self.run_id,
                    scenario=str(self.config.get("scenario_name", "ring50")),
                    strategy=self.strategy,
                    seed=seed,
                    sumo_version=_sumo_version(traci),
                )
                occupancy.subscribe()
                window_start = 0
                for step in range(1, self.total_steps + 1):
                    traci.simulationStep()
                    entered = occupancy.update()
                    if entered:
                        batch = [self._passage(traci, step, veh, edge) for veh, edge in entered]
                        repo.insert_passages(con, self.run_id, batch)
                        for passage in batch:
                            traffic.add_passage(passage.edge_id, passage.vclass)
                    traffic.observe(occupancy.mean_speeds(), occupancy.vehicle_counts())

                    if step % self.snapshot_every == 0:
                        repo.snapshot_health(con, self.run_id, step)
                    if step % self.kpi_every == 0:
                        repo.insert_kpi(con, self.run_id, step, repo.kpi_snapshot(con))
                    if step % self.window_every == 0:
                        self._flush_window(con, traffic, window_start, step)
                        window_start = step
                        con.commit()
            finally:
                traci.close()

            if window_start < self.total_steps:
                self._flush_window(con, traffic, window_start, self.total_steps)
            con.commit()

            passages, failures, mean_health = self._summary(con)
            if self.expect_full_run:
                self._assert_scale(passages)
            repo.finish_run(
                con,
                self.run_id,
                notes=json.dumps(
                    run_notes(self.config, passages=passages, failures=failures),
                    ensure_ascii=False,
                ),
            )
        finally:
            con.close()

        return SimulationResult(
            run_id=self.run_id,
            db_path=self.db_path,
            steps=self.total_steps,
            passages=passages,
            failures=failures,
            mean_health=mean_health,
            wall_clock_s=time.perf_counter() - started,
        )

    # ------------------------------------------------------------------
    def _passage(self, traci, step: int, veh_id: str, edge_id: str) -> Passage:
        """一条过边事实。vType 每个车只查一次（全run 只有数百辆车）。"""
        vtype = self._vtype_cache.get(veh_id)
        if vtype is None:
            vtype = str(traci.vehicle.getTypeID(veh_id))
            self._vtype_cache[veh_id] = vtype
        spec = self.fleet.get(vtype)
        if spec is None:
            raise KeyError(f"未知 vType {vtype!r}（车辆 {veh_id}）——检查 demand.py 与 fleet 是否一致")
        weight = float(spec["weight_t"])
        speed = float(traci.vehicle.getSpeed(veh_id))
        return Passage(
            step=step,
            veh_id=veh_id,
            vclass=str(spec["sumo_vclass"]),
            weight_t=weight,
            edge_id=edge_id,
            speed_ms=speed,
            damage_delta=damage_from_config(
                weight_t=weight,
                speed_ms=speed,
                asset_type=self.asset_types.get(edge_id, "road"),
                cfg=self.config,
            ),
        )

    def _flush_window(self, con, traffic: TrafficAccumulator, start: int, end: int) -> None:
        rows = traffic.flush(start, end)
        repo.insert_traffic_window(
            con, self.run_id, window_start=start, window_end=end, rows=rows
        )

    def _summary(self, con) -> tuple[int, int, float]:
        passages = con.execute(
            "SELECT COUNT(*) FROM passage_event WHERE run_id = ?", (self.run_id,)
        ).fetchone()[0]
        failures = con.execute(
            "SELECT COUNT(*) FROM failure_event WHERE run_id = ? AND action = 'close'",
            (self.run_id,),
        ).fetchone()[0]
        mean_health = con.execute("SELECT COALESCE(AVG(health), 0) FROM edge_health").fetchone()[0]
        return int(passages), int(failures), float(mean_health)

    def _assert_scale(self, passages: int) -> None:
        """规模口径是结论的前提：偏了就不该出报告，直接炸。"""
        target = self.config.as_int("simulation.target_edge_passes")
        tolerance = self.config.as_float("simulation.passage_tolerance")
        drift = abs(passages - target) / target
        if drift > tolerance:
            raise RuntimeError(
                f"过边总数 {passages:,} 与目标 {target:,} 偏差 {drift * 100:.2f}%"
                f"（容差 {tolerance * 100:.0f}%）。"
                "常见原因：车辆被传送（time-to-teleport）、路线被改、或订阅漏计。"
            )


def _sumo_version(traci) -> str | None:
    try:
        version = traci.getVersion()
    except Exception:  # pragma: no cover - 版本接口因 SUMO 版本而异
        return None
    if isinstance(version, (tuple, list)):
        parts = [str(part) for part in version]
        named = [part for part in parts if not part.replace(".", "").isdigit()]
        return named[-1] if named else ".".join(parts)
    return str(version)
