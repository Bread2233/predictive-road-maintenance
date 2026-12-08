"""对比实验：读取多次运行、聚合成策略级指标、算配对差值（展示层）。

设计（ADR-0008）：
* 四个实验臂：do_nothing / reactive / uniform / priority_preventive
* 同 seed、同需求、同预算，只有 trigger + selection 不同
* 差值一律相对参考臂（默认 do_nothing），并给"每多花 1 元局方成本省下多少总成本"

本模块只做读取与算术；排序/处治选择仍在 SQL（不变量）。
"""

from __future__ import annotations

import csv
import sqlite3
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from roadpms.analytics.availability import AnalysisContext, default_context
from roadpms.analytics.availability import uptime_pct as traffic_weighted_uptime
from roadpms.analytics.kpi import time_weighted_mean
from roadpms.analytics.lcca import cycle_lcc
from roadpms.database import repo
from roadpms.database.connection import connect

ARMS = ("do_nothing", "reactive", "uniform", "priority_preventive")

_COLUMNS: list[tuple[str, str, str]] = [
    ("strategy", "策略", "s"),
    ("n_seeds", "seeds", "d"),
    ("uptime_pct", "可用率 %", "f2"),
    ("uptime_vkt_pct", "可用率(车公里) %", "f2"),
    ("health_variance", "健康方差", "f1"),
    ("failures", "失效", "d"),
    ("repairs_done", "工单", "d"),
    ("lane_hours_lost", "封道车道·h", "f1"),
    ("agency_cost", "局方成本", "f0"),
    ("user_cost", "用户成本", "f0"),
    ("rebuild_liability", "期末负债", "f0"),
    ("lcc", "周期LCC", "f0"),
    ("lcc_per_km_year", "$/(km·年)", "f0"),
    ("d_uptime_pp", "Δ可用率 pp", "sign2"),
    ("d_uptime_vkt_pp", "Δ车公里可用率 pp", "sign2"),
    ("d_lcc", "Δ周期LCC", "sign0"),
    ("benefit_per_extra_agency_dollar", "每多花1元省", "f2"),
]


def load_run(
    db_path: str | Path, context: AnalysisContext | None = None
) -> dict[str, Any] | None:
    """把一个 run.db 读成一行对比指标；结构不完整则返回 None。

    ``context`` 提供车公里加权的流量权重与封道分级（ADR-0021）；
    缺省按 ``config/scenario.yaml`` 现算。算不出来时该列为 None，不编造。
    """
    path = Path(db_path)
    try:
        con = connect(path, readonly=True)
    except (sqlite3.DatabaseError, FileNotFoundError):
        return None
    try:
        summary_rows = repo.run_summary(con)
        if not summary_rows:
            return None
        summary = dict(summary_rows[0])
        series = [
            dict(row)
            for row in con.execute(
                "SELECT step, network_uptime, health_variance, closed_lane_ratio "
                "FROM kpi_timeseries ORDER BY step"
            )
        ]
        lanes_row = con.execute(
            "SELECT COALESCE(SUM(lanes), 0) AS total_lanes FROM edge_health"
        ).fetchone()
        backlog = repo.renewal_backlog(con)
        rate = float(repo.get_param(con, "discount_rate", 0.05))
        years = float(repo.get_param(con, "analysis_years", 20.0))
        # P7b 资源梯度：同一个策略会在不同资源规模下各跑一遍，
        # 聚合时必须带上这个维度，否则 3 个 scale 会被当成 3 个 seed 平均掉。
        resource_scale = float(repo.get_param(con, "resource_scale", 1.0))
        try:
            ctx = context or default_context()
            uptime_vkt_pct = traffic_weighted_uptime(con, ctx)
        except (sqlite3.OperationalError, ValueError):
            # 老库没有历史快照 / 场景不匹配：保持 None，报告显示 "-"。
            uptime_vkt_pct = None
    except sqlite3.OperationalError:
        return None
    finally:
        con.close()

    total_lanes = float(lanes_row["total_lanes"]) if lanes_row else 0.0
    uptime_pct = 100.0 * time_weighted_mean(series) if series else 0.0

    lane_seconds_lost = 0.0
    for prev, cur in zip(series, series[1:]):
        dt = float(cur["step"]) - float(prev["step"])
        if dt > 0:
            lane_seconds_lost += float(prev["closed_lane_ratio"]) * dt

    agency = float(summary.get("agency_cost") or 0.0)
    user = float(summary.get("user_cost") or 0.0)
    network_km = float(backlog.get("network_km") or 0.0)
    liability = float(backlog.get("rebuild_liability") or 0.0)

    if network_km > 0:
        costs = cycle_lcc(
            agency_cost=agency,
            user_cost=user,
            rebuild_liability=liability,
            rate=rate,
            years=years,
            network_km=network_km,
        )
    else:
        # 没有登记里程时不做年化，也不编造 0：保持 None，报告显示 "-"。
        costs = {
            "window_lcc": agency + user,
            "terminal_liability": liability,
            "cycle_lcc": agency + user + liability,
            "annual_cost": None,
            "cost_per_km_year": None,
        }

    return {
        "run_id": summary.get("run_id"),
        "strategy": summary.get("strategy"),
        "seed": summary.get("seed"),
        "n_seeds": 1,
        "passages": int(summary.get("passages") or 0),
        "failures": int(summary.get("failures") or 0),
        "repairs_done": int(summary.get("repairs_done") or 0),
        "agency_cost": agency,
        "user_cost": user,
        "window_lcc": costs["window_lcc"],
        "rebuild_liability": costs["terminal_liability"],
        # lcc 的口径是**周期 LCC**（窗口台账 + 期末续建负债），不是台账合计。
        # 只加台账会让 do_nothing 的 LCC = 0 局方成本，从而"不修最省"（ADR-0017）。
        "lcc": costs["cycle_lcc"],
        "annual_cost": costs["annual_cost"],
        "lcc_per_km_year": costs["cost_per_km_year"],
        "network_km": network_km,
        "discount_rate": rate,
        "analysis_years": years,
        "resource_scale": resource_scale,
        "asset_value": float(backlog.get("asset_value") or 0.0),
        "remaining_asset_value": float(backlog.get("remaining_asset_value") or 0.0),
        "mean_health": float(summary.get("mean_health") or 0.0),
        "uptime_pct": uptime_pct,
        "uptime_vkt_pct": uptime_vkt_pct,
        "health_variance": float(series[-1]["health_variance"]) if series else 0.0,
        "lane_hours_lost": lane_seconds_lost * total_lanes / 3600.0,
        "db_path": str(path),
    }


def load_runs(
    runs_dir: str | Path,
    run_ids: Sequence[str] | None = None,
    context: AnalysisContext | None = None,
) -> list[dict[str, Any]]:
    """读目录下的 run.db；``run_ids`` 给出时只取这些 run。

    跑批必须过滤：同一个 outputs/runs 里还躺着别的实验（p2_*、单臂冒烟），
    不过滤会把它们当成同一策略的另一个 seed 平均进去，对比表直接失真。
    """
    base = Path(runs_dir)
    if not base.exists():
        return []
    wanted = set(run_ids) if run_ids is not None else None
    rows = []
    for db_path in sorted(base.glob("*/run.db")):
        if wanted is not None and db_path.parent.name not in wanted:
            continue
        row = load_run(db_path, context=context)
        if row is None:
            continue
        # 自动发现时跳过资源梯度运行（P7b）：同一策略在 ×0.5/×1/×2 下各有一条，
        # 混进来会被当成 3 个 seed 平均，表还是那张表但数字没有意义。
        # 显式给了 run_ids 就照办——调用方知道自己在挑什么。
        if wanted is None and float(row.get("resource_scale", 1.0)) != 1.0:
            continue
        rows.append(row)
    return rows


def aggregate_by_strategy(runs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """把同一策略的多个 seed 聚合成一行（均值 + seed 数）。"""
    buckets: dict[str, list[Mapping[str, Any]]] = {}
    for run in runs:
        buckets.setdefault(str(run["strategy"]), []).append(run)

    aggregated: list[dict[str, Any]] = []
    numeric = (
        "passages",
        "failures",
        "repairs_done",
        "agency_cost",
        "user_cost",
        "window_lcc",
        "rebuild_liability",
        "lcc",
        "lcc_per_km_year",
        "mean_health",
        "uptime_pct",
        "uptime_vkt_pct",
        "health_variance",
        "lane_hours_lost",
        "asset_value",
        "remaining_asset_value",
    )
    for strategy, group in buckets.items():
        row: dict[str, Any] = {
            "strategy": strategy,
            "n_seeds": len(group),
            "seeds": sorted(str(item.get("seed")) for item in group),
        }
        for key in numeric:
            values = [float(item[key]) for item in group if item.get(key) is not None]
            # 车公里口径可能对某些库不可算（老库无历史快照）：有值才算均值。
            row[key] = sum(values) / len(values) if values else None
        aggregated.append(row)

    aggregated.sort(key=lambda r: ARMS.index(r["strategy"]) if r["strategy"] in ARMS else 99)
    return aggregated


def compare_arms(
    rows: Sequence[Mapping[str, Any]], *, reference: str = "do_nothing"
) -> list[dict[str, Any]]:
    """给每行追加相对参考臂的差值。参考臂缺失时差值为 None（不编造）。"""
    ref = next((row for row in rows if row["strategy"] == reference), None)
    compared: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        if ref is None:
            item.update(
                d_uptime_pp=None,
                d_uptime_vkt_pp=None,
                d_lcc=None,
                d_lcc_pct=None,
                d_lcc_per_km_year=None,
                d_failures=None,
                avoided_failures=None,
                marginal_cost_per_avoided_failure=None,
                benefit_per_extra_agency_dollar=None,
            )
            compared.append(item)
            continue

        d_lcc = float(row["lcc"]) - float(ref["lcc"])
        d_agency = float(row["agency_cost"]) - float(ref["agency_cost"])
        avoided = float(ref["failures"]) - float(row["failures"])
        item.update(
            d_uptime_pp=float(row["uptime_pct"]) - float(ref["uptime_pct"]),
            d_uptime_vkt_pp=(
                float(row["uptime_vkt_pct"]) - float(ref["uptime_vkt_pct"])
                if row.get("uptime_vkt_pct") is not None
                and ref.get("uptime_vkt_pct") is not None
                else None
            ),
            d_lcc=d_lcc,
            d_lcc_pct=(d_lcc / float(ref["lcc"]) * 100.0) if ref["lcc"] else None,
            d_lcc_per_km_year=(
                float(row["lcc_per_km_year"]) - float(ref["lcc_per_km_year"])
                if row.get("lcc_per_km_year") is not None
                and ref.get("lcc_per_km_year") is not None
                else None
            ),
            d_failures=float(row["failures"]) - float(ref["failures"]),
            avoided_failures=avoided,
            # 局方成本没有变化时，"每次避免失效花多少钱"无定义（0/0 的伪装）
            marginal_cost_per_avoided_failure=(
                d_agency / avoided if avoided > 0 and d_agency != 0 else None
            ),
            # 每多花 1 元局方成本，总共省下多少 LCC（>1 才是划算的预防性养护）
            benefit_per_extra_agency_dollar=(-d_lcc / d_agency) if d_agency > 0 else None,
        )
        compared.append(item)
    return compared


def _fmt(value: Any, kind: str) -> str:
    if value is None:
        return "-"
    if kind == "s":
        return str(value)
    if kind == "d":
        return str(int(round(float(value))))
    if kind in {"f0", "sign0"}:
        text = f"{float(value):,.0f}"
        return f"+{text}" if kind == "sign0" and float(value) > 0 else text
    if kind in {"f1"}:
        return f"{float(value):,.1f}"
    if kind in {"f2", "sign2"}:
        text = f"{float(value):,.2f}"
        return f"+{text}" if kind == "sign2" and float(value) > 0 else text
    return str(value)


def to_markdown(rows: Sequence[Mapping[str, Any]]) -> str:
    header = "| " + " | ".join(title for _, title, _ in _COLUMNS) + " |"
    divider = "|" + "|".join("---" for _ in _COLUMNS) + "|"
    body = [
        "| " + " | ".join(_fmt(row.get(key), kind) for key, _, kind in _COLUMNS) + " |"
        for row in rows
    ]
    return "\n".join([header, divider, *body])


def to_csv(rows: Sequence[Mapping[str, Any]], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[key for key, _, _ in _COLUMNS])
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key, _, _ in _COLUMNS})
    return target
