"""车公里加权可用率（ADR-0021）：把 ADR-0001 的车道等权口径推广到按需求加权。

两种口径（同一份 DB、同一时刻 t）：

    network_uptime(t) = 1 − Σ_e closed_e(t) / Σ_e lanes_e            ← 车道等权（ADR-0001，题目口径）
    uptime_vkt(t)     = 1 − Σ_e closed_e(t)·w_e / Σ_e lanes_e·w_e    ← 车公里加权（本模块）

`w_e` 取**计划过边数**（`scenario.demand.passes_per_edge`），不是实测过边数：
用实测值会把"越烂越少车"混进权重，失效边反而看起来没那么糟。计划值与策略无关，
四臂之间可比，这正是复议排序口径需要的性质。

为什么要重建封道车道数
----------------------
`kpi_timeseries` 只存全网的比值，`edge_health_history` 只存健康度与状态。
但封道车道数是"健康度分级 ∪ 施工占道"的纯函数
（`simulation/actuator.merge_operational`）：

    closed = max(failure_actuator[status].lanes_closed, treatment.lanes_closed)
    closed = min(closed, lanes)            # allow_full_closure=true 时
    closed = min(closed, lanes − 1)        # 否则至少留一条（ADR-0015）

所以可以从 `edge_health_history` + `work_order` + `treatment_catalog` 精确重放。
`lane_weighted_deviation()` 把重放结果与 `kpi_timeseries.network_uptime` 反查——
偏差必须为 0，否则说明重放逻辑与 runner 脱节，车公里口径不可信。
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from roadpms.analytics.kpi import time_weighted_mean
from roadpms.common.config import Config, load_config

DEFAULT_SCENARIO = "config/scenario.yaml"
DEFAULT_MAINTENANCE = "config/maintenance.yaml"


# ---------------------------------------------------------------------------
# 场景侧常量
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class AnalysisContext:
    """跑一次度量需要的场景侧常量；跨 run 复用，避免每条边都去读配置。"""

    weights: Mapping[str, float]
    lanes_closed_by_status: Mapping[str, int]
    allow_full_closure: bool

    @property
    def traffic_weighted(self) -> bool:
        return len(set(self.weights.values())) > 1


def planned_pass_weights(config: Config) -> dict[str, float]:
    """按需求规划取每条边的计划过边数（= 权重），与车重/策略无关。"""
    # 延迟导入：analytics 不该在 import 期拉起 SUMO 相关模块。
    from roadpms.scenario.demand import plan_demand
    from roadpms.scenario.network_builder import plan_network

    plan = plan_network(config)
    return {edge: float(count) for edge, count in plan_demand(config, plan).passes_per_edge().items()}


def closure_policy(config: Config) -> dict[str, int]:
    """`failure_actuator.<status>.lanes_closed`；非映射项（如步数阈值）跳过。"""
    raw = config.require("failure_actuator")
    return {
        str(status): int(spec.get("lanes_closed", 0))
        for status, spec in raw.items()
        if isinstance(spec, Mapping)
    }


@lru_cache(maxsize=8)
def default_context(
    scenario: str = DEFAULT_SCENARIO, maintenance: str = DEFAULT_MAINTENANCE
) -> AnalysisContext:
    """默认场景上下文（缓存：compare 会对 100+ 个 run 反复调用）。"""
    config = load_config(scenario, maintenance)
    return AnalysisContext(
        weights=planned_pass_weights(config),
        lanes_closed_by_status=closure_policy(config),
        allow_full_closure=bool(config.get("work_zone.allow_full_closure", False)),
    )


# ---------------------------------------------------------------------------
# 重放封道车道数
# ---------------------------------------------------------------------------
def _history(con: sqlite3.Connection) -> dict[int, dict[str, str]]:
    """step → {edge_id: status}。只读，不假设快照间隔。"""
    history: dict[int, dict[str, str]] = defaultdict(dict)
    for step, edge_id, status in con.execute(
        "SELECT step, edge_id, status FROM edge_health_history"
    ):
        history[int(step)][str(edge_id)] = str(status)
    return history


def _repairs(con: sqlite3.Connection) -> list[tuple[str, int, int | None, int]]:
    """(edge_id, started_step, finished_step, 施工占道车道数)。"""
    catalog = {
        str(treatment): int(lanes)
        for treatment, lanes in con.execute(
            "SELECT treatment, lanes_closed FROM treatment_catalog"
        )
    }
    rows = con.execute(
        "SELECT edge_id, treatment, started_step, finished_step FROM work_order "
        "WHERE started_step IS NOT NULL"
    ).fetchall()
    return [
        (str(edge_id), int(started), None if finished is None else int(finished),
         catalog.get(str(treatment), 0))
        for edge_id, treatment, started, finished in rows
    ]


def _closed_at(
    statuses: Mapping[str, str],
    repairs: list[tuple[str, int, int | None, int]],
    step: int,
    ctx: AnalysisContext,
    lanes: Mapping[str, int],
) -> dict[str, int]:
    """某一时刻每条边封了几条车道（与 merge_operational 同构）。"""
    closed: dict[str, int] = {}
    for edge_id, status in statuses.items():
        count = int(ctx.lanes_closed_by_status.get(status, 0))
        if count:
            closed[edge_id] = count
    for edge_id, started, finished, count in repairs:
        if started <= step and (finished is None or step < finished):
            if count > closed.get(edge_id, 0):
                closed[edge_id] = count
    # 与 runner 相同的两道闸：不超过车道数；不给全封时至少留一条（ADR-0015）。
    for edge_id, count in list(closed.items()):
        total = int(lanes.get(edge_id, 0))
        if total:
            limit = total if ctx.allow_full_closure else max(total - 1, 0)
            closed[edge_id] = min(count, limit)
    return closed


def _timeline(
    con: sqlite3.Connection, ctx: AnalysisContext
) -> tuple[list[int], list[float], list[float]]:
    """返回 (steps, 车道等权重放值, 车公里加权值)，0..1 小数。"""
    lanes = {str(edge): int(count) for edge, count in con.execute(
        "SELECT edge_id, lanes FROM edge_health"
    )}
    if not lanes:
        return [], [], []

    total_lanes = float(sum(lanes.values()))
    missing = set(lanes) - set(ctx.weights)
    if missing:
        raise ValueError(f"缺权重：{sorted(missing)[:3]}…（context 与场景不匹配）")
    total_vkt = float(sum(lanes[e] * ctx.weights[e] for e in lanes))

    history = _history(con)
    repairs = _repairs(con)
    kpis = con.execute(
        "SELECT step, network_uptime FROM kpi_timeseries ORDER BY step"
    ).fetchall()
    if not kpis:
        return [], [], []

    steps: list[int] = []
    lane_series: list[float] = []
    vkt_series: list[float] = []
    snapshot: dict[str, str] = {}
    previous_step = -1
    for raw_step, _recorded in kpis:
        step = int(raw_step)
        # 快照间隔可能粗于 KPI 间隔：向前取值（与 runner 当时的所见状态一致）。
        for at in sorted(s for s in history if previous_step < s <= step):
            snapshot = history[at]
            previous_step = at
        closed = _closed_at(snapshot, repairs, step, ctx, lanes)
        lane_lost = sum(min(count, lanes.get(edge, 0)) for edge, count in closed.items())
        vkt_lost = sum(
            min(count, lanes.get(edge, 0)) * ctx.weights.get(edge, 0.0)
            for edge, count in closed.items()
        )
        steps.append(step)
        lane_series.append(1.0 - lane_lost / total_lanes)
        vkt_series.append(1.0 - vkt_lost / total_vkt)
    return steps, lane_series, vkt_series


def uptime_pct(
    con: sqlite3.Connection, ctx: AnalysisContext, *, weighted: bool = True
) -> float | None:
    """时间加权后的可用率百分数；没有 KPI 数据时返回 None（不编造 0）。"""
    steps, lane_series, vkt_series = _timeline(con, ctx)
    if not steps:
        return None
    series = vkt_series if weighted else lane_series
    samples = [{"step": step, "value": value} for step, value in zip(steps, series)]
    return 100.0 * time_weighted_mean(samples, key="value")


def lane_weighted_deviation(con: sqlite3.Connection, ctx: AnalysisContext) -> float | None:
    """重放的车道等权可用率 vs `kpi_timeseries` 记录值的最大偏差（应为 0）。

    这是本模块的自检门：偏差不为 0 说明封道重放与 runner 脱节，
    那么车公里加权值也就不能用。
    """
    steps, lane_series, _ = _timeline(con, ctx)
    if not steps:
        return None
    recorded = {
        int(step): float(value)
        for step, value in con.execute("SELECT step, network_uptime FROM kpi_timeseries")
    }
    return max(
        (abs(value - recorded.get(step, value)) for step, value in zip(steps, lane_series)),
        default=0.0,
    )


def weight_spread(ctx: AnalysisContext) -> float:
    """最忙边 / 最闲边的权重比；=1 时车公里口径退化为车道等权。"""
    if not ctx.weights:
        return 1.0
    smallest = min(ctx.weights.values())
    return max(ctx.weights.values()) / smallest if smallest > 0 else float("inf")


__all__ = [
    "AnalysisContext",
    "available",
    "closure_policy",
    "default_context",
    "lane_weighted_deviation",
    "planned_pass_weights",
    "uptime_pct",
    "weight_spread",
]


def available(path: str | Path) -> bool:
    """这只 run.db 是否能算车公里口径（需要历史快照表）。"""
    try:
        con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    except sqlite3.DatabaseError:  # pragma: no cover - 路径不存在
        return False
    try:
        con.execute("SELECT 1 FROM edge_health_history LIMIT 1").fetchone()
    except sqlite3.OperationalError:
        return False
    finally:
        con.close()
    return True
