"""TraCI 主循环（P2 数据面 + P3 闭环）。

每一步的顺序（顺序即语义，改动需写 ADR）：

    1. traci.simulationStep()
    2. 边订阅差分 → 本步新增的 (vehicle, edge) 对 → 造 Passage（含 damage_delta）
    3. 批量 INSERT passage_event（触发器扣血、归零记失效）
    4. 工单到点开工 / 到期完工（executor.tick）
    5. 健康度 + 工单状态 → TraCI 动作（限速 / 占道），只发变化的部分
    6. 按间隔写 edge_health_history（预测输入）与 kpi_timeseries
    7. 每个调度窗口：flush 交通量 → 用户延误成本 → 派工 → 提交

为什么 damage 在 Python 算、扣血在 SQL 做：
    损伤是"物理模型"（四次方法则、速度因子），属于计算；扣血/分级/记失效是
    "状态机"，属于数据库。于是 Python 只 INSERT 一条事实，health 只能由触发器改，
    避免两处各写一遍导致口径漂移。修复量同理在 SQL 里加（增量来自处治目录）。

四臂差异的唯一来源：
    ``policy.trigger`` / ``policy.selection`` / ``policy.budget_multiplier``。
    执行器（限速/占道）是**安全底线**，四臂都执行——包括 do_nothing。
    否则 A0 就变成"桥塌了还让车 100 km/h 冲过去"，那不是基线而是造假。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from roadpms.common.config import Config
from roadpms.common.paths import ensure_sumo_tools_on_path, sumo_binary
from roadpms.simulation.manifest import build_manifest, write_manifest
from roadpms.common.types import HealthStatus, Passage
from roadpms.database import repo
from roadpms.database.bootstrap import bootstrap_run, run_notes, sumocfg_path
from roadpms.database.connection import connect
from roadpms.database.migrate import apply_migrations
from roadpms.maintenance import executor
from roadpms.maintenance.cost_model import user_delay_cost
from roadpms.maintenance.scheduler import (
    decide_window,
    policy_max_orders,
    policy_window_budget,
)
from roadpms.scenario.assets import plan_assets
from roadpms.scenario.network_builder import plan_network
from roadpms.simulation.actuator import EdgeActuator, merge_operational, plan_actions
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
    orders_issued: int = 0
    orders_done: int = 0
    completion_rate: float | None = None
    agency_cost: float = 0.0
    user_cost: float = 0.0
    uptime_pct: float = 100.0
    min_uptime_pct: float = 100.0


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
        self.db_path = Path(db_path)
        self.step_length = config.as_float("simulation.step_length_s")
        self.total_steps = steps or int(config.as_float("simulation.duration_s") / self.step_length)
        self.expect_full_run = steps is None
        # 策略名来自 CLI 的 --strategy（= config/strategies/<name>.yaml 的文件名），
        # 不写进 yaml，避免文件名与内容两处不一致。
        self.strategy = strategy or str(config.get("policy.name", "custom"))

        plan = plan_network(config)
        self.edge_ids = plan.edges
        self.lanes = {edge_id: plan.lanes for edge_id in self.edge_ids}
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

        # --- 策略（四臂唯一的差异来源） ------------------------------------
        self.trigger = str(config.get("policy.trigger", "preventive"))
        self.selection = str(config.get("policy.selection", "expected_loss"))
        self.window_budget = policy_window_budget(config)
        self.max_orders = policy_max_orders(config)

        # --- 调度参数 ------------------------------------------------------
        self.min_health_to_repair = config.as_float("scheduler.min_health_to_repair")
        self.delay_value_per_pass = config.as_float("scheduler.delay_value_per_pass")
        self.candidate_limit = config.as_int("scheduler.candidate_limit")
        self.start_delay_steps = self._interval("scheduler.order_start_delay_s")

        # --- 执行器（安全底线，与策略无关） --------------------------------
        self.actuator_cfg = config.require("failure_actuator")
        self.work_zone_speed_ms = config.as_float("work_zone.speed_kmh") / 3.6
        self.allow_full_closure = bool(config.get("work_zone.allow_full_closure", False))
        self.user_delay_rate = config.as_float("cost_model.user_delay_per_veh_hour")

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
            actuator = EdgeActuator(
                traci, lanes=self.lanes, default_speed_ms=self.free_flow_ms[self.edge_ids[0]]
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

                    events = executor.tick(con, self.run_id, step=step)
                    if entered or events.changed:
                        self._sync_actuator(con, actuator, step=step)

                    if step % self.snapshot_every == 0:
                        repo.snapshot_health(con, self.run_id, step)
                    if step % self.kpi_every == 0:
                        repo.insert_kpi(
                            con, self.run_id, step, repo.kpi_snapshot(con, self.run_id)
                        )
                    if step % self.window_every == 0:
                        self._flush_window(con, traffic, window_start, step)
                        self._dispatch(con, window_start=window_start, window_end=step)
                        window_start = step
                        con.commit()
            finally:
                traci.close()

            if window_start < self.total_steps:
                self._flush_window(con, traffic, window_start, self.total_steps)
            con.commit()

            result = self._summary(con, started)
            if self.expect_full_run:
                self._assert_scale(result.passages)
            repo.finish_run(
                con,
                self.run_id,
                notes=json.dumps(
                    run_notes(
                        self.config,
                        passages=result.passages,
                        failures=result.failures,
                        stats={
                            "steps": result.steps,
                            "orders_issued": result.orders_issued,
                            "orders_done": result.orders_done,
                            "completion_rate": result.completion_rate,
                            "uptime_pct": result.uptime_pct,
                        },
                    ),
                    ensure_ascii=False,
                ),
            )
            # manifest 放在 finish_run 之后：finished_at / notes / 成本台账都已落库，
            # 它是"这一跑到底做了什么"的自证文件（提交物要能脱离 sqlite 自查）。
            write_manifest(
                self.db_path.parent / "manifest.json",
                build_manifest(con, self.run_id),
            )
        finally:
            con.close()
        return result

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

    # ------------------------------------------------------------------
    def _sync_actuator(self, con, actuator: EdgeActuator, *, step: int) -> None:
        """健康度 + 在修占道 → 每条边的运行状态 → TraCI（只发变化）。"""
        repairs = repo.active_repairs(con, self.run_id)
        states = {}
        health_by_edge: dict[str, float] = {}
        for row in repo.edge_health_rows(con):
            edge_id = str(row["edge_id"])
            health = float(row["health"])
            health_by_edge[edge_id] = health
            lanes = int(row["lanes"])
            states[edge_id] = merge_operational(
                plan=plan_actions(
                    edge_id=edge_id,
                    health=health,
                    lanes=lanes,
                    actuator_cfg=self.actuator_cfg,
                ),
                lanes=lanes,
                repair_lanes=repairs.get(edge_id, 0),
                work_zone_speed_ms=self.work_zone_speed_ms,
                allow_full_closure=self.allow_full_closure,
            )

        for change in actuator.sync(states, step=step):
            state = change.current
            repo.set_edge_operational(
                con,
                change.edge_id,
                closed_lanes=state.closed_lanes,
                speed_ms=state.speed_ms,
            )
            self._log_band_change(
                con,
                step=step,
                edge_id=change.edge_id,
                previous=change.previous.health_status if change.previous else HealthStatus.OK.value,
                current=state.health_status,
                health=health_by_edge.get(change.edge_id, 0.0),
                speed_ms=state.speed_ms,
            )

    def _log_band_change(
        self,
        con,
        *,
        step: int,
        edge_id: str,
        previous: str,
        current: str,
        health: float,
        speed_ms: float | None,
    ) -> None:
        """分级变化 → failure_event（'close' 由触发器记，这里不重复）。"""
        if current != previous:
            action = {
                HealthStatus.DEGRADED.value: "warn",
                HealthStatus.RESTRICTED.value: "speed_limit",
            }.get(current)
            if action:
                repo.record_action(
                    con,
                    self.run_id,
                    step=step,
                    edge_id=edge_id,
                    action=action,
                    health_before=health,
                    effective_speed_ms=speed_ms,
                )
        if previous == HealthStatus.FAILED.value and current != HealthStatus.FAILED.value:
            repo.record_action(
                con,
                self.run_id,
                step=step,
                edge_id=edge_id,
                action="reopen",
                health_before=health,
                effective_speed_ms=speed_ms,
            )

    # ------------------------------------------------------------------
    def _flush_window(self, con, traffic: TrafficAccumulator, start: int, end: int) -> None:
        rows = traffic.flush(start, end)
        repo.insert_traffic_window(
            con, self.run_id, window_start=start, window_end=end, rows=rows
        )
        # 用户延误成本：窗口内"车·秒"延误 × 时间价值（ADR-0006 的用户侧口径）
        delay_s = sum(float(row["delay_s"]) for row in rows)
        amount = user_delay_cost(delay_s / 3600.0, rate_per_hour=self.user_delay_rate)
        repo.insert_cost(
            con,
            self.run_id,
            step=end,
            edge_id=None,
            cost_type="user_delay",
            amount=amount,
        )

    def _dispatch(self, con, *, window_start: int, window_end: int) -> None:
        """窗口末派工。预算/产能/触发条件全在 scheduler（纯函数）里判断。"""
        if self.trigger == "never" or self.window_budget <= 0 or self.max_orders <= 0:
            # A0 也要留痕：报告要能证明"不是忘了派工，是预算为 0"
            repo.record_budget_window(
                con,
                self.run_id,
                window_start=window_start,
                window_end=window_end,
                budget_total=self.window_budget,
                spent=0.0,
            )
            return

        selection = (
            self.selection
            if self.selection in ("expected_loss", "benefit_cost", "lowest_health_first")
            else "expected_loss"
        )
        candidates = repo.scheduler_candidates(
            con,
            run_id=self.run_id,
            min_health_to_repair=self.min_health_to_repair,
            delay_value_per_pass=self.delay_value_per_pass,
            selection=selection,
            limit=self.candidate_limit,
        )
        # 产能 = 施工队数 − 已占用（rebuild 4 h 会跨多个窗口占用同一支队伍）
        capacity = max(0, self.max_orders - repo.open_order_count(con, self.run_id))
        plan = decide_window(
            candidates,
            trigger=self.trigger,
            selection=selection,
            budget=self.window_budget,
            max_orders=capacity,
        )
        executor.issue_orders(
            con,
            self.run_id,
            step=window_end,
            window_start=window_start,
            window_end=window_end,
            plan=plan,
            start_delay_steps=self.start_delay_steps,
        )

    # ------------------------------------------------------------------
    def _summary(self, con, started: float) -> SimulationResult:
        passages = con.execute(
            "SELECT COUNT(*) FROM passage_event WHERE run_id = ?", (self.run_id,)
        ).fetchone()[0]
        failures = con.execute(
            "SELECT COUNT(*) FROM failure_event WHERE run_id = ? AND action = 'close'",
            (self.run_id,),
        ).fetchone()[0]
        mean_health = con.execute("SELECT COALESCE(AVG(health), 0) FROM edge_health").fetchone()[0]
        orders = repo.order_stats(con, self.run_id)
        costs = con.execute(
            """
            SELECT
              COALESCE(SUM(CASE WHEN cost_type LIKE 'agency%' THEN amount END), 0) AS agency,
              COALESCE(SUM(CASE WHEN cost_type LIKE 'user%'   THEN amount END), 0) AS user
              FROM cost_ledger WHERE run_id = ?
            """,
            (self.run_id,),
        ).fetchone()
        uptime = con.execute(
            """
            SELECT COALESCE(AVG(network_uptime), 1.0) * 100.0,
                   COALESCE(MIN(network_uptime), 1.0) * 100.0
              FROM kpi_timeseries WHERE run_id = ?
            """,
            (self.run_id,),
        ).fetchone()
        return SimulationResult(
            run_id=self.run_id,
            db_path=self.db_path,
            steps=self.total_steps,
            passages=int(passages),
            failures=int(failures),
            mean_health=float(mean_health),
            wall_clock_s=time.perf_counter() - started,
            orders_issued=int(orders["issued"]),
            orders_done=int(orders["done"]),
            completion_rate=orders["completion_rate"],
            agency_cost=float(costs["agency"]),
            user_cost=float(costs["user"]),
            uptime_pct=float(uptime[0]),
            min_uptime_pct=float(uptime[1]),
        )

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
