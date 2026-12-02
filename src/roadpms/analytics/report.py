"""HTML 报告（P0 已可用：读取 v_run_summary + 预测 + KPI 出静态页面）。

设计：不引入模板引擎，纯 f-string + 内联 CSS。图表在 P5 由 plots.py 生成后以 <img> 嵌入。
"""

from __future__ import annotations

import html
import sqlite3
from pathlib import Path

from roadpms.analytics.lcca import cycle_lcc, straight_line_cost_per_km_year
from roadpms.database import repo

_CSS = """
body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;margin:2rem auto;max-width:960px;
     color:#1a1a1a;line-height:1.55}
h1{font-size:1.5rem;border-bottom:2px solid #ddd;padding-bottom:.4rem}
h2{font-size:1.1rem;margin-top:2rem;color:#333}
table{border-collapse:collapse;width:100%;font-size:.85rem;margin:.6rem 0}
th,td{border:1px solid #e2e2e2;padding:.35rem .55rem;text-align:right}
th{background:#f6f7f9;text-align:left}
td:first-child,th:first-child{text-align:left}
.muted{color:#777;font-size:.8rem}
.bad{color:#b42318}.good{color:#067647}
"""


def _table(rows: list[dict], columns: list[tuple[str, str]]) -> str:
    if not rows:
        return '<p class="muted">（无数据）</p>'
    head = "".join(f"<th>{html.escape(title)}</th>" for _, title in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(row.get(key, '-'))) if row.get(key) is not None else '-'}</td>"
                         for key, _ in columns) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _money(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:,.0f}"


def _lcc_rows(con: sqlite3.Connection, summary: dict) -> list[dict[str, str]]:
    """把 LCC 拆成可审计的几行；缺里程时只报台账，不编造年化值。"""
    backlog = repo.renewal_backlog(con)
    agency = float(summary.get("agency_cost") or 0.0)
    user = float(summary.get("user_cost") or 0.0)
    liability = float(backlog.get("rebuild_liability") or 0.0)
    network_km = float(backlog.get("network_km") or 0.0)
    rate = float(repo.get_param(con, "discount_rate", 0.05))
    years = float(repo.get_param(con, "analysis_years", 20.0))

    rows = [
        {"item": "局方成本（台账）", "amount": _money(agency), "note": "日常 + 修复 + 重建，已完工"},
        {"item": "用户成本（台账）", "amount": _money(user), "note": "延误 + 绕行 + 运营"},
        {
            "item": "期末续建负债",
            "amount": _money(liability),
            "note": f"{int(backlog.get('failed_edges') or 0)} 条边仍 health = 0，必须重建",
        },
    ]
    if network_km <= 0:
        rows.append({"item": "周期 LCC", "amount": _money(agency + user + liability), "note": "无里程，未年化"})
        return rows

    costs = cycle_lcc(
        agency_cost=agency,
        user_cost=user,
        rebuild_liability=liability,
        rate=rate,
        years=years,
        network_km=network_km,
    )
    rows.extend(
        [
            {"item": "周期 LCC", "amount": _money(costs["cycle_lcc"]), "note": "三项之和"},
            {
                "item": "年化成本",
                "amount": _money(costs["annual_cost"]),
                "note": f"CRF({rate:.0%}, {years:.0f} 年) = "
                f"{costs['annual_cost'] / costs['cycle_lcc']:.5f}"
                if costs["cycle_lcc"]
                else f"CRF({rate:.0%}, {years:.0f} 年)",
            },
            {
                "item": "$/(km·年)",
                "amount": _money(costs["cost_per_km_year"]),
                "note": f"路网 {network_km:.1f} km；直线摊销 "
                f"{_money(straight_line_cost_per_km_year(costs['cycle_lcc'], years=years, network_km=network_km))}"
                " 作为交叉校验",
            },
            {
                "item": "剩余资产价值",
                "amount": _money(float(backlog.get("remaining_asset_value") or 0.0)),
                "note": "按 health 折算的存量指标，不计入 LCC",
            },
        ]
    )
    return rows


def render_run_report(con: sqlite3.Connection, out_path: str | Path) -> Path:
    summary_rows = repo.run_summary(con)
    summary = summary_rows[0] if summary_rows else {}
    risk_rows = repo.forecast(con, limit=5)
    kpi = repo.kpi_snapshot(con)
    cost_rows = _lcc_rows(con, summary)

    uptime = kpi.get("network_uptime")
    uptime_cls = "good" if isinstance(uptime, (int, float)) and uptime >= 0.95 else "bad"

    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        "<title>Road PMS run report</title>",
        f"<style>{_CSS}</style></head><body>",
        "<h1>Road Predictive Maintenance — 运行报告</h1>",
        f"<p class='muted'>run_id: {html.escape(str(summary.get('run_id', '-')))} · "
        f"strategy: {html.escape(str(summary.get('strategy', '-')))} · "
        f"seed: {html.escape(str(summary.get('seed', '-')))}</p>",
        "<h2>规模与成本</h2>",
        _table(
            [summary] if summary else [],
            [
                ("passages", "过边次数"),
                ("failures", "失效次数"),
                ("repairs_done", "完工工单"),
                ("agency_cost", "局方成本"),
                ("user_cost", "用户成本"),
                ("mean_health", "平均健康度"),
            ],
        ),
        "<h2>全寿命周期成本（LCCA，ADR-0006 / ADR-0017）</h2>",
        _table(
            cost_rows,
            [
                ("item", "科目"),
                ("amount", "金额"),
                ("note", "说明"),
            ],
        ),
        "<p class='muted'>周期 LCC = 局方成本 + 用户成本 + 期末续建负债（窗口结束时仍 "
        "health = 0 的边必须重建，但这笔钱没进 cost_ledger）。"
        "年化用 CRF，除以路网里程得到 $/(km·年)。"
        "只比窗口台账会让\"不修\"看起来最省——它只是把账单推到了窗口之外。</p>",
        "<h2>网络可用率</h2>",
        f"<p>瞬时容量可用率：<span class='{uptime_cls}'>"
        f"{'-' if uptime is None else f'{float(uptime) * 100:.2f}%'}</span>"
        f" · 健康方差：{kpi.get('health_variance', '-')}"
        f" · 封道比例：{kpi.get('closed_lane_ratio', '-')}</p>",
        "<h2>Top 5 风险边（回归外推）</h2>",
        _table(
            risk_rows,
            [
                ("edge_id", "edge"),
                ("asset_type", "type"),
                ("risk_kind", "类型"),
                ("health", "health"),
                ("health_per_step", "dh/step"),
                ("assumed_loss_per_min", "dh/min"),
                ("steps_to_failure", "剩余步数"),
                ("passes", "累计过边"),
            ],
        ),
        "<p class='muted'>方法见 docs/adr/0003-forecast-method.md；"
        "图表在 P5 由 analytics/plots.py 生成后嵌入。</p>",
        "</body></html>",
    ]

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("".join(parts), encoding="utf-8")
    return target
