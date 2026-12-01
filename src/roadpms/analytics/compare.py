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

from roadpms.analytics.kpi import time_weighted_mean
from roadpms.database import repo
from roadpms.database.connection import connect

ARMS = ("do_nothing", "reactive", "uniform", "priority_preventive")

_COLUMNS: list[tuple[str, str, str]] = [
    ("strategy", "策略", "s"),
    ("n_seeds", "seeds", "d"),
    ("uptime_pct", "可用率 %", "f2"),
    ("health_variance", "健康方差", "f1"),
    ("failures", "失效", "d"),
    ("repairs_done", "工单", "d"),
    ("lane_hours_lost", "封道车道·h", "f1"),
    ("agency_cost", "局方成本", "f0"),
    ("user_cost", "用户成本", "f0"),
    ("lcc", "LCC", "f0"),
    ("d_uptime_pp", "Δ可用率 pp", "sign2"),
    ("d_lcc", "ΔLCC", "sign0"),
    ("benefit_per_extra_agency_dollar", "每多花1元省", "f2"),
]


def load_run(db_path: str | Path) -> dict[str, Any] | None:
    """把一个 run.db 读成一行对比指标；结构不完整则返回 None。"""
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

    return {
        "run_id": summary.get("run_id"),
        "strategy": summary.get("strategy"),
        "seed": summary.get("seed"),
        "passages": int(summary.get("passages") or 0),
        "failures": int(summary.get("failures") or 0),
        "repairs_done": int(summary.get("repairs_done") or 0),
        "agency_cost": agency,
        "user_cost": user,
        "lcc": agency + user,
        "mean_health": float(summary.get("mean_health") or 0.0),
        "uptime_pct": uptime_pct,
        "health_variance": float(series[-1]["health_variance"]) if series else 0.0,
        "lane_hours_lost": lane_seconds_lost * total_lanes / 3600.0,
        "db_path": str(path),
    }


def load_runs(
    runs_dir: str | Path, run_ids: Sequence[str] | None = None
) -> list[dict[str, Any]]:
    """读目录下的 run.db；``run_ids`` 给出时只取这些 run。

    跑批必须过滤：同一个 outputs/runs 里还躺着别的实验（p2_*、单臂冒烟），
    不过滤会把它们当成同一策略的另一个 seed 平均进去，对比表直接失真。
    """
    base = Path(runs_dir)
    if not base.exists():
        return []
    wanted = set(run_ids) if run_ids is not None else None
    rows = [
        row
        for db_path in sorted(base.glob("*/run.db"))
        if (wanted is None or db_path.parent.name in wanted)
        and (row := load_run(db_path)) is not None
    ]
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
        "lcc",
        "mean_health",
        "uptime_pct",
        "health_variance",
        "lane_hours_lost",
    )
    for strategy, group in buckets.items():
        row: dict[str, Any] = {
            "strategy": strategy,
            "n_seeds": len(group),
            "seeds": sorted(str(item.get("seed")) for item in group),
        }
        for key in numeric:
            row[key] = sum(float(item.get(key) or 0.0) for item in group) / len(group)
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
                d_lcc=None,
                d_lcc_pct=None,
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
            d_lcc=d_lcc,
            d_lcc_pct=(d_lcc / float(ref["lcc"]) * 100.0) if ref["lcc"] else None,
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
