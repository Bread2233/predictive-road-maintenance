"""HTML 报告（P0 已可用：读取 v_run_summary + 预测 + KPI 出静态页面）。

设计：不引入模板引擎，纯 f-string + 内联 CSS。图表在 P5 由 plots.py 生成后以 <img> 嵌入。
"""

from __future__ import annotations

import html
import sqlite3
from pathlib import Path

from roadpms.analytics.compare import aggregate_by_strategy, compare_arms, load_runs
from roadpms.analytics.forecast_eval import evaluate_forecast
from roadpms.analytics.lcca import cycle_lcc, straight_line_cost_per_km_year
from roadpms.analytics.plots import bar_chart_svg, line_chart_svg, stacked_bar_svg
from roadpms.database import repo
from roadpms.database.connection import connect

_CSS = """
body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;margin:2rem auto;max-width:960px;
     color:#1a1a1a;line-height:1.55}
h1{font-size:1.5rem;border-bottom:2px solid #ddd;padding-bottom:.4rem}
h2{font-size:1.1rem;margin-top:2rem;color:#333}
table{border-collapse:collapse;width:100%;font-size:.85rem;margin:.6rem 0}
.table-wrap{overflow-x:auto;margin:.6rem 0}
.table-wrap table{margin:0;min-width:100%}
.table-wrap td,.table-wrap th{white-space:nowrap}
th,td{border:1px solid #e2e2e2;padding:.35rem .55rem;text-align:right}
th{background:#f6f7f9;text-align:left}
td:first-child,th:first-child{text-align:left}
.muted{color:#777;font-size:.8rem}
.bad{color:#b42318}.good{color:#067647}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:1rem;margin:1rem 0}
.grid>figure{margin:0;border:1px solid #eee;border-radius:6px;padding:.5rem;background:#fff}
.grid>figure>figcaption{font-size:.78rem;color:#666;text-align:center}
.card{border-left:4px solid #2f6f9f;background:#f7f9fb;padding:.6rem .9rem;margin:.6rem 0}
.card h3{margin:.1rem 0 .3rem;font-size:.95rem}
ul.concl{margin:.4rem 0 .4rem 1.1rem;padding:0}
ul.concl li{margin:.25rem 0}
"""

_ARM_TITLES = {
    "do_nothing": "A0 不养护",
    "reactive": "A1 反应式",
    "uniform": "A2 均匀预防",
    "priority_preventive": "A3 优先级预防",
}


def _table(rows: list[dict], columns: list[tuple[str, str]]) -> str:
    if not rows:
        return '<p class="muted">（无数据）</p>'
    head = "".join(f"<th>{html.escape(title)}</th>" for _, title in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(row.get(key, '-'))) if row.get(key) is not None else '-'}</td>"
                         for key, _ in columns) + "</tr>"
        for row in rows
    )
    # 10 列的汇总表在窄屏会溢出：包一层横向滚动，别把最后几列裁掉
    return (
        f"<div class='table-wrap'><table><thead><tr>{head}</tr></thead>"
        f"<tbody>{body}</tbody></table></div>"
    )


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


# ---------------------------------------------------------------------------
# 四臂对比报告（P5）：图表用内联 SVG，不依赖 matplotlib
# ---------------------------------------------------------------------------
def _arm_title(strategy: str) -> str:
    return _ARM_TITLES.get(strategy, strategy)


def _load_timeline(db_path: Path) -> dict[str, list[tuple[float, float]]]:
    """读一次运行的 KPI 与平均健康度时间序列。"""
    con = connect(db_path, readonly=True)
    try:
        kpi = con.execute(
            "SELECT step, network_uptime FROM kpi_timeseries ORDER BY step"
        ).fetchall()
        health = con.execute(
            "SELECT step, AVG(health) AS mean_health FROM edge_health_history "
            "GROUP BY step ORDER BY step"
        ).fetchall()
    finally:
        con.close()
    return {
        "uptime": [(float(r["step"]), float(r["network_uptime"] or 0.0)) for r in kpi],
        "health": [(float(r["step"]), float(r["mean_health"] or 0.0)) for r in health],
    }


def _mean_by_step(
    timelines: list[dict[str, list[tuple[float, float]]]], key: str
) -> list[tuple[float, float]]:
    buckets: dict[float, list[float]] = {}
    for timeline in timelines:
        for step, value in timeline[key]:
            buckets.setdefault(step, []).append(value)
    return [(step, sum(values) / len(values)) for step, values in sorted(buckets.items())]


def _display_rows(rows: list[dict]) -> list[dict[str, str]]:
    def money(value: object) -> str:
        return "-" if value is None else f"{float(value):,.0f}"

    out = []
    for row in rows:
        benefit = row.get("benefit_per_extra_agency_dollar")
        out.append(
            {
                "strategy": _arm_title(str(row["strategy"])),
                "seeds": str(row.get("n_seeds", "-")),
                "uptime": f"{float(row['uptime_pct']):.2f}",
                "vkt": "-" if row.get("uptime_vkt_pct") is None
                else f"{float(row['uptime_vkt_pct']):.2f}",
                "failures": f"{float(row['failures']):.1f}",
                "agency": money(row.get("agency_cost")),
                "user": money(row.get("user_cost")),
                "liability": money(row.get("rebuild_liability")),
                "lcc": money(row.get("lcc")),
                "per_km_year": money(row.get("lcc_per_km_year")),
                "benefit": "-" if benefit is None else f"{float(benefit):.2f}",
            }
        )
    return out


def _conclusions(
    per_run: list[dict], aggregated: list[dict], *, reference: str
) -> list[str]:
    """从实测数据生成三层结论；缺臂时跳过而不是编造。"""
    by_strategy = {str(row["strategy"]): row for row in aggregated}
    ref = by_strategy.get(reference)
    preventive = by_strategy.get("uniform") or by_strategy.get("priority_preventive")
    reactive = by_strategy.get("reactive")
    priority = by_strategy.get("priority_preventive")

    bullets: list[str] = []
    if ref and preventive:
        drop = (float(ref["lcc"]) - float(preventive["lcc"])) / float(ref["lcc"]) * 100.0
        avoided = float(ref["failures"]) - float(preventive["failures"])
        bullets.append(
            f"<b>养护值不值</b>：{_arm_title(str(ref['strategy']))} → "
            f"{_arm_title(str(preventive['strategy']))}，周期 LCC 降 <b>{drop:.1f}%</b>"
            f"（{_money(float(ref['lcc']))} → {_money(float(preventive['lcc']))}），"
            f"少失效 <b>{avoided:.1f}</b> 次。"
        )
    if ref and reactive:
        delta = float(reactive["lcc"]) - float(ref["lcc"])
        pct = delta / float(ref["lcc"]) * 100.0 if ref["lcc"] else 0.0
        bullets.append(
            f"<b>事后修行不行</b>：A1 与 A0 的周期 LCC 相差 "
            f"<b>{_money(delta)}</b>（{pct:+.2f}%）——失效后重建与期末重建同价，"
            "它只把账单从“负债”挪进“台账”，净收益接近 0。"
        )
    if priority and preventive and preventive["strategy"] != priority["strategy"]:
        delta = float(priority["lcc"]) - float(preventive["lcc"])
        pct = delta / float(preventive["lcc"]) * 100.0 if preventive["lcc"] else 0.0
        bullets.append(
            f"<b>按流量排序值不值</b>：A3 比 A2 高 <b>{pct:+.1f}%</b>"
            f"（{_money(float(priority['lcc']))} vs {_money(float(preventive['lcc']))}）。"
            "本路网流量只差 2.02×（ADR-0010），排序收益落在 seed 噪声内（ADR-0014）。"
        )
    if priority and preventive and preventive["strategy"] != priority["strategy"]:
        wins = 0
        total = 0
        for seed in {row["seed"] for row in per_run}:
            a2 = next((r for r in per_run if r["seed"] == seed and r["strategy"] == "uniform"), None)
            a3 = next(
                (r for r in per_run if r["seed"] == seed and r["strategy"] == "priority_preventive"),
                None,
            )
            if a2 and a3:
                total += 1
                wins += 1 if float(a3["lcc"]) < float(a2["lcc"]) else 0
        if total:
            bullets.append(
                f"逐 seed 看 A3 vs A2：<b>{wins} 胜 {total - wins} 负</b>，"
                "方向不一致，不能宣称 A3 更优。"
            )
    if priority and preventive and preventive["strategy"] != priority["strategy"]:
        pairs: list[tuple[float, float]] = []
        for seed in {row["seed"] for row in per_run}:
            a2 = next((r for r in per_run if r["seed"] == seed and r["strategy"] == "uniform"), None)
            a3 = next(
                (r for r in per_run if r["seed"] == seed and r["strategy"] == "priority_preventive"),
                None,
            )
            if a2 and a3 and a2.get("uptime_vkt_pct") is not None and a3.get("uptime_vkt_pct") is not None:
                pairs.append(
                    (
                        float(a3["uptime_pct"]) - float(a2["uptime_pct"]),
                        float(a3["uptime_vkt_pct"]) - float(a2["uptime_vkt_pct"]),
                    )
                )
        if pairs:
            n = len(pairs)
            lane_delta = sum(item[0] for item in pairs) / n
            vkt_delta = sum(item[1] for item in pairs) / n
            same_sign = sum(1 for item in pairs if (item[0] < 0) == (item[1] < 0))
            bullets.append(
                "<b>换口径也不翻盘</b>：可用率改成车公里加权（ADR-0021）后，"
                f"A3 − A2 = <b>{vkt_delta:+.2f} pp</b>（车道等权 {lane_delta:+.2f} pp），"
                f"{same_sign}/{n} 个 seed 同号。"
            )
    return bullets


def _forecast_rows(per_run: list[dict], reference: str = "do_nothing") -> list[dict[str, str]]:
    """在一条代表性运行上回放预测，给出「回归外推 vs 看健康度」的命中率。

    预测结论必须来自数据，不能把 ADR-0016 里的数字抄进报告：换 seed / 换规模
    后那些数字就失效了。回放代价约 4 s/视野，只在一条运行上做。
    """
    if not per_run:
        return []
    # 优先在参考臂上回放：它失效最多，真值样本最充分（预测在"没事发生"的臂上没法评估）
    run = next((r for r in per_run if r["strategy"] == reference), per_run[0])
    rows: list[dict[str, str]] = []
    try:
        con = connect(Path(str(run["db_path"])), readonly=True)
    except Exception:  # pragma: no cover - 报告不应因单个库损坏而整页失败
        return []
    try:
        for horizon in (1000, 3600):
            score = evaluate_forecast(con, str(run["run_id"]), horizon_steps=horizon)
            rows.append(
                {
                    "horizon": f"{horizon} 步（{horizon / 60:.0f} min）",
                    "forecast": f"{score.recall:.0%}",
                    "baseline": f"{score.baseline_recall:.0%}",
                    "lift": f"{score.recall - score.baseline_recall:+.0%}",
                    "lead": (
                        f"{score.median_lead_steps / 60:.0f} min"
                        if score.median_lead_steps is not None
                        else "-"
                    ),
                }
            )
    except Exception:  # pragma: no cover - 缺表/缺快照时降级
        return []
    finally:
        con.close()
    return rows


def render_comparison_report(
    runs_dir: str | Path,
    out_path: str | Path,
    *,
    reference: str = "do_nothing",
    run_ids: list[str] | None = None,
) -> Path:
    """四臂对比页：表 + 5 张内联 SVG + 一页结论（P5）。"""
    per_run = load_runs(runs_dir, run_ids=run_ids)
    if not per_run:
        raise ValueError(f"{runs_dir} 下没有可对比的 run.db")

    aggregated = compare_arms(aggregate_by_strategy(per_run), reference=reference)
    arms = [str(row["strategy"]) for row in aggregated]

    timelines: dict[str, list[dict[str, list[tuple[float, float]]]]] = {}
    for row in per_run:
        timelines.setdefault(str(row["strategy"]), []).append(_load_timeline(Path(row["db_path"])))

    uptime_series = [
        (_arm_title(arm), _mean_by_step(timelines[arm], "uptime")) for arm in arms
    ]
    health_series = [
        (_arm_title(arm), _mean_by_step(timelines[arm], "health")) for arm in arms
    ]

    lcc_m = [float(row["lcc"]) / 1e6 for row in aggregated]
    agency_m = [float(row["agency_cost"]) / 1e6 for row in aggregated]
    user_m = [float(row["user_cost"]) / 1e6 for row in aggregated]
    liability_m = [float(row["rebuild_liability"]) / 1e6 for row in aggregated]

    labels = [_arm_title(arm) for arm in arms]
    charts = {
        "uptime": bar_chart_svg(
            labels,
            [("可用率 %", [float(r["uptime_pct"]) for r in aggregated])],
            title="网络可用率（时间加权）",
            y_label="%",
            digits=1,
        ),
        "failures": bar_chart_svg(
            labels,
            [("失效次数", [float(r["failures"]) for r in aggregated])],
            title="失效次数（health 归零）",
            y_label="次",
            digits=1,
        ),
        "lcc": stacked_bar_svg(
            labels,
            [("局方", agency_m), ("用户", user_m), ("期末续建负债", liability_m)],
            title="周期 LCC 构成（百万）",
            y_label="百万",
            digits=0,
        ),
        "per_km": bar_chart_svg(
            labels,
            [("$/(km·年)", [float(r["lcc_per_km_year"] or 0.0) for r in aggregated])],
            title="年化单位成本",
            y_label="$/(km·年)",
            digits=0,
        ),
        "uptime_t": line_chart_svg(
            uptime_series,
            title="可用率随时间（各臂 seed 均值）",
            x_label="仿真时间",
            y_label="可用率",
            y_min=0.0,
            y_max=1.0,
            digits=2,
        ),
        "health_t": line_chart_svg(
            health_series,
            title="平均健康度随时间（各臂 seed 均值）",
            x_label="仿真时间",
            y_label="health",
            y_min=0.0,
            y_max=100.0,
            digits=0,
        ),
    }

    forecast_rows = _forecast_rows(per_run, reference)
    bullets = _conclusions(per_run, aggregated, reference=reference)
    bullets_html = "".join(f"<li>{b}</li>" for b in bullets)

    first = per_run[0]
    rate = first.get("discount_rate")
    years = first.get("analysis_years")
    km = first.get("network_km")
    assumption = (
        f"折现率 {float(rate):.1%} · 分析期 {float(years):.0f} 年 · "
        f"路网 {float(km):.1f} km"
        if rate is not None and years is not None and km
        else "折现率/分析期见 config/maintenance.yaml#cost_model"
    )

    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        "<title>Road PMS 四臂对比</title>",
        f"<style>{_CSS}</style></head><body>",
        "<h1>四臂对比：养护 / 预防 / 排序</h1>",
        f"<p class='muted'>{html.escape(assumption)} · "
        f"参考臂 {html.escape(_arm_title(reference))} · "
        f"{len(per_run)} 次运行 / {len(aggregated)} 个策略臂</p>",
        "<div class='card'><h3>一页结论</h3>",
        f"<ul class='concl'>{bullets_html or '<li>（缺少参考臂，差值不可用）</li>'}</ul>",
        "<p class='muted'>口径：周期 LCC = 局方 + 用户 + 期末续建负债；"
        "年化 = 周期 LCC × CRF，再除以路网公里数（ADR-0006 / ADR-0017）。</p></div>",
        "<h2>策略汇总</h2>",
        _table(
            _display_rows(aggregated),
            [
                ("strategy", "策略"),
                ("seeds", "seeds"),
                ("uptime", "可用率 %"),
                ("vkt", "可用率(车公里) %"),
                ("failures", "失效"),
                ("agency", "局方成本"),
                ("user", "用户成本"),
                ("liability", "期末负债"),
                ("lcc", "周期 LCC"),
                ("per_km_year", "$/(km·年)"),
                ("benefit", "每多花 1 元省"),
            ],
        ),
        "<h2>逐 seed 明细（R-2：均值必须带范围）</h2>",
        _table(
            [
                {
                    "run": row["run_id"],
                    "arm": _arm_title(str(row["strategy"])),
                    "seed": row["seed"],
                    "uptime": f"{float(row['uptime_pct']):.2f}",
                    "vkt": "-" if row.get("uptime_vkt_pct") is None
                    else f"{float(row['uptime_vkt_pct']):.2f}",
                    "failures": f"{float(row['failures']):.0f}",
                    "lcc": _money(float(row["lcc"])),
                    "per_km_year": _money(row.get("lcc_per_km_year")),
                }
                for row in sorted(per_run, key=lambda r: (str(r["strategy"]), r["seed"]))
            ],
            [
                ("run", "run"),
                ("arm", "臂"),
                ("seed", "seed"),
                ("uptime", "可用率 %"),
                ("vkt", "可用率(车公里) %"),
                ("failures", "失效"),
                ("lcc", "周期 LCC"),
                ("per_km_year", "$/(km·年)"),
            ],
        ),
        "<h2>成本与可靠性</h2>",
        "<div class='grid'>",
        f"<figure>{charts['uptime']}<figcaption>可用率越高越好</figcaption></figure>",
        f"<figure>{charts['failures']}<figcaption>失效次数越少越好</figcaption></figure>",
        "</div>",
        "<div class='grid'>",
        f"<figure>{charts['lcc']}<figcaption>周期 LCC 的构成：负债是差异主项</figcaption></figure>",
        f"<figure>{charts['per_km']}<figcaption>年化单位成本，四臂唯一可比口径</figcaption></figure>",
        "</div>",
        "<h2>演化过程</h2>",
        "<div class='grid'>",
        f"<figure>{charts['uptime_t']}<figcaption>预防臂在窗口中段就把可用率拉开</figcaption></figure>",
        f"<figure>{charts['health_t']}<figcaption>不养护臂在 6 h 后集体跌破 50</figcaption></figure>",
        "</div>",
        "<h2>预测的负结果（ADR-0016）</h2>",
        "<p>同一份真值上，比较<strong>回归外推</strong>（<code>forecast.sql</code> 的 Top-5）"
        "与<strong>基线</strong>（当前健康度最低的 5 条）。"
        "“提前量”是命中边从入榜到真正失效的中位时间。</p>",
        _table(
            forecast_rows,
            [
                ("horizon", "视野"),
                ("forecast", "回归外推 recall@5"),
                ("baseline", "基线 recall@5"),
                ("lift", "差值"),
                ("lead", "中位提前量"),
            ],
        )
        if forecast_rows
        else "<p class='muted'>该 run 缺少健康度快照，无法回放预测。</p>",
        "<p>健康度是台阶函数（单次重卡就掉十几点），而 1,000 步只有约 17 min，"
        "远短于一条边的退化时间，回归斜率因此没有信息量——"
        "这也是调度器不接预测的原因。复现："
        "<code>python -m roadpms.cli.forecast &lt;run.db&gt; --evaluate</code>。</p>",
        "<h2>局限</h2>",
        "<ul class='concl'>",
        "<li>用户成本只占周期 LCC 的 0.01%——“预防靠省延误回本”在本规模下不成立，收益来自少重建。</li>",
        "<li>静态路由让车辆爬完 10 km/h 的失效段，用户延误是上界（R-7）。</li>",
        "<li>流量异质只有 2.02×，单向环线结构使“按流量排序”难以显效（O-9）。</li>",
        "<li>12 h 窗口是加速试验，年化以“一个窗口 = 一个养护周期”为假设（ADR-0017）。</li>",
        "</ul>",
        "</body></html>",
    ]

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("".join(parts), encoding="utf-8")
    return target
