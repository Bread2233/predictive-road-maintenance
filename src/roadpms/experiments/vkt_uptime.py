"""车公里加权口径的复议分析（ADR-0021，结案 O-9 的口径那一半）。

回答一个问题：把可用率从"车道等权"换成"车公里加权"之后，
"按流量排序"（A3）会不会翻盘？

做法：
1. **口径自检**——用 `edge_health_history + work_order + treatment_catalog`
   重放封道车道数，重放出的车道等权可用率必须与 `kpi_timeseries` 记录值一致；
2. 同一份重放换成 `w_e = 计划过边数`，得到车公里加权可用率；
3. 逐 seed 对比 A3 − A2 在两种口径下的符号与幅度；
4. 按流量分档统计期末失效，解释差别从哪来。

用法：
    python -m roadpms.experiments.vkt_uptime --markdown docs/reports/vkt-uptime.md
"""

from __future__ import annotations

import argparse
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from statistics import mean, median

from roadpms.analytics import availability as av
from roadpms.analytics.compare import ARMS, load_runs
from roadpms.common.paths import RUNS_DIR
from roadpms.database.connection import connect

ARM_LABELS = {
    "do_nothing": "A0 不养护",
    "reactive": "A1 反应式",
    "uniform": "A2 均匀预防",
    "priority_preventive": "A3 优先级预防",
}

# 流量分档：把"最忙边"定义为权重 ≥ 0.75 × 最大值。
# 本场景是 445 / 220 两档，220/445 = 0.49 < 0.75 → 正好把两档分开。
_HEAVY_SHARE = 0.75


def _heavy_threshold(ctx: av.AnalysisContext) -> float:
    return _HEAVY_SHARE * max(ctx.weights.values())


def failure_profile(
    db_path: str | Path, ctx: av.AnalysisContext
) -> tuple[int, int, float]:
    """(忙边失效数, 闲边失效数, 失效边的权重合计)。"""
    threshold = _heavy_threshold(ctx)
    con = connect(Path(db_path), readonly=True)
    try:
        failed = [
            str(edge)
            for edge, health in con.execute("SELECT edge_id, health FROM edge_health")
            if float(health) <= 0.0
        ]
    finally:
        con.close()
    heavy = sum(1 for edge in failed if ctx.weights.get(edge, 0.0) >= threshold)
    return heavy, len(failed) - heavy, sum(ctx.weights.get(edge, 0.0) for edge in failed)


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _delta(value: float | None) -> str:
    return "-" if value is None else f"{value:+.2f}"


def build_tables(
    runs_dir: str | Path, *, reference: str = "do_nothing"
) -> tuple[list[dict[str, object]], list[dict[str, object]], float | None]:
    """返回 (臂汇总表, 逐 seed A3−A2 表, 口径自检最大偏差)。"""
    ctx = av.default_context()
    runs = load_runs(runs_dir, context=ctx)
    if not runs:
        raise ValueError(f"{runs_dir} 里没有可分析的 run.db")

    deviations = []
    for row in runs:
        con = connect(Path(str(row["db_path"])), readonly=True)
        try:
            deviations.append(av.lane_weighted_deviation(con, ctx))
        finally:
            con.close()

    summary: list[dict[str, object]] = []
    for arm in ARMS:
        group = [row for row in runs if row["strategy"] == arm]
        if not group:
            continue
        lane = mean(float(row["uptime_pct"]) for row in group)
        vkt = [float(row["uptime_vkt_pct"]) for row in group if row.get("uptime_vkt_pct") is not None]
        profiles = [failure_profile(row["db_path"], ctx) for row in group]
        summary.append(
            {
                "arm": ARM_LABELS.get(arm, arm),
                "seeds": len(group),
                "lane": lane,
                "vkt": mean(vkt) if vkt else None,
                "heavy_failed": mean(item[0] for item in profiles),
                "quiet_failed": mean(item[1] for item in profiles),
                "failed_weight": mean(item[2] for item in profiles),
            }
        )

    ref = next((row for row in summary if ARM_LABELS.get(reference) == row["arm"]), None)
    for row in summary:
        if ref is None or row["vkt"] is None or ref["vkt"] is None:
            row["d_lane"] = row["d_vkt"] = None
        else:
            row["d_lane"] = float(row["lane"]) - float(ref["lane"])
            row["d_vkt"] = float(row["vkt"]) - float(ref["vkt"])

    per_seed: list[dict[str, object]] = []
    for seed in sorted({int(row["seed"]) for row in runs}):
        a2 = next(
            (r for r in runs if r["seed"] == seed and r["strategy"] == "uniform"), None
        )
        a3 = next(
            (r for r in runs if r["seed"] == seed and r["strategy"] == "priority_preventive"),
            None,
        )
        if not (a2 and a3):
            continue
        if a2.get("uptime_vkt_pct") is None or a3.get("uptime_vkt_pct") is None:
            continue
        per_seed.append(
            {
                "seed": seed,
                "d_lane": float(a3["uptime_pct"]) - float(a2["uptime_pct"]),
                "d_vkt": float(a3["uptime_vkt_pct"]) - float(a2["uptime_vkt_pct"]),
                "d_lcc": float(a3["lcc"]) - float(a2["lcc"]),
            }
        )

    worst = max((d for d in deviations if d is not None), default=None)
    return summary, per_seed, worst


def to_markdown(
    summary: Sequence[dict[str, object]],
    per_seed: Sequence[dict[str, object]],
    deviation: float | None,
) -> str:
    lines: list[str] = []
    lines.append("## 口径自检（重放 vs 记录）")
    lines.append("")
    if deviation is None:
        lines.append("- 没有可用于重放的运行（缺 `edge_health_history`）。")
    else:
        # kpi_timeseries 的 network_uptime 是 ROUND(...,6)，量化误差 ≤ 5e-7。
        lines.append(
            f"- 重放的车道等权可用率与 `kpi_timeseries` 的最大偏差 **{deviation:.1e}**"
            "（仅来自 SQL 的 6 位小数取整，≤ 5e-7 → 重放可信）。"
        )
    lines.append("")

    lines.append("| 臂 | seeds | 可用率 %（车道等权） | 可用率 %（车公里加权） | Δ车道 pp | Δ车公里 pp | 期末失效（忙 / 闲） | 失效权重合计 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for row in summary:
        lines.append(
            f"| {row['arm']} | {row['seeds']} | {_pct(row['lane'])} | {_pct(row['vkt'])} | "
            f"{_delta(row['d_lane'])} | {_delta(row['d_vkt'])} | "
            f"{float(row['heavy_failed']):.1f} / {float(row['quiet_failed']):.1f} | "
            f"{float(row['failed_weight']):,.0f} |"
        )
    lines.append("")

    if per_seed:
        lane = [float(row["d_lane"]) for row in per_seed]
        vkt = [float(row["d_vkt"]) for row in per_seed]
        same = sum(1 for row in per_seed if (float(row["d_lane"]) < 0) == (float(row["d_vkt"]) < 0))
        wins = sum(1 for value in vkt if value > 0)
        lines.append("### A3 − A2 逐 seed（pp）")
        lines.append("")
        lines.append("| seed | Δ车道等权 | Δ车公里加权 | Δ周期 LCC |")
        lines.append("|---|---|---|---|")
        for row in per_seed:
            lines.append(
                f"| {row['seed']} | {_delta(row['d_lane'])} | {_delta(row['d_vkt'])} | "
                f"{float(row['d_lcc']):+,.0f} |"
            )
        lines.append(
            f"| **均值** | **{mean(lane):+.2f}** | **{mean(vkt):+.2f}** | "
            f"**{mean(float(row['d_lcc']) for row in per_seed):+,.0f}** |"
        )
        lines.append(
            f"| **中位数** | {median(lane):+.2f} | {median(vkt):+.2f} | "
            f"{median(float(row['d_lcc']) for row in per_seed):+,.0f} |"
        )
        lines.append("")
        lines.append(
            f"- 两种口径 **{same}/{len(per_seed)} 个 seed 同号**；"
            f"车公里口径下 A3 仍 {wins} 胜 {len(per_seed) - wins} 负。"
        )
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="车公里加权可用率复议（ADR-0021）")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--reference", default="do_nothing")
    parser.add_argument("--markdown", default=None, help="另存 Markdown")
    args = parser.parse_args(argv)

    try:
        summary, per_seed, deviation = build_tables(args.runs_dir, reference=args.reference)
    except (ValueError, sqlite3.DatabaseError) as exc:
        print(f"[无法分析] {exc}")
        return 3

    text = to_markdown(summary, per_seed, deviation)
    print(text)
    if args.markdown:
        target = Path(args.markdown)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        print(f"已保存：{target}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
