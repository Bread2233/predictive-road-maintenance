"""Streamlit 看板（P6）：只读地看一次运行，不参与任何决策。

启动方式（任选）：

```powershell
roadpms-dashboard                                   # 推荐，自动定位 app.py
python -m streamlit run src/roadpms/dashboard/app.py
```

依赖是**可选**的：``python -m pip install -e .[dashboard]``。没装时脚本会打印
安装命令并以 2 退出，而不是抛 ImportError——`roadpms-dashboard --check` 就是靠
这个行为在 CI 里做冒烟。

设计约束（与 `docs/architecture.md` 一致）：

- **只读**：所有连接都是 `readonly=True`，看板不改任何事实；
- **不重算**：金额与 LCC 全部来自 `dashboard/data.py`（后者复用 `cycle_lcc`、
  `order_stats`、`backlog.sql`），保证看板与 `roadpms-compare` / HTML 报告同数；
- **不做决策**：这里没有排序、没有派工，只有"看"。
"""

from __future__ import annotations

from typing import Any


def _metric_row(st: Any, items: list[tuple[str, str, str | None]]) -> None:
    columns = st.columns(len(items))
    for column, (label, value, help_text) in zip(columns, items, strict=True):
        column.metric(label, value, help=help_text)


def _money(value: float) -> str:
    """指标卡里的紧凑金额：4 列布局下 `$15,500,000` 会被截成 `$15,5…`。"""
    amount = float(value or 0.0)
    for scale, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(amount) >= scale:
            return f"${amount / scale:,.1f}{suffix}"
    return f"${amount:,.0f}"


def main() -> int:
    try:
        import streamlit as st
    except ImportError:  # pragma: no cover - 取决于是否装了可选依赖
        print("看板需要可选依赖：python -m pip install -e .[dashboard]")
        return 2

    import pandas as pd

    from roadpms.dashboard import data
    from roadpms.database.connection import connect

    st.set_page_config(page_title="Road PMS 看板", page_icon="🛣️", layout="wide")
    st.title("🛣️ 高速公路预测性养护 · 运行看板")
    st.caption(
        "只读视图。金额与 LCC 与 `roadpms-compare`、`roadpms-report` 同源"
        "（`cost_ledger` + `backlog.sql` + `cycle_lcc`）。"
    )

    runs = data.discover_runs()
    if not runs:
        st.warning("还没有运行结果。先跑一次 `roadpms-sim --strategy uniform`。")
        return 0

    st.sidebar.header("运行")
    labels = [f"{ref.label} — {ref.run_id}" for ref in runs]
    chosen = st.sidebar.selectbox("选择 run.db", labels, index=0)
    ref = runs[labels.index(chosen)]

    st.sidebar.caption(
        f"目录：`{ref.db_path.parent.name}`\n\n"
        f"开始：{ref.started_at or '—'}\n\n"
        f"结束：{ref.finished_at or '未完成'}"
    )
    if not ref.finished:
        st.sidebar.warning("这次运行没有 finished_at，数字可能不完整。")

    con = connect(ref.db_path, readonly=True)
    try:
        overview = data.run_overview(con, ref.run_id)
        kpis = data.kpi_series(con, ref.run_id)

        tab_overview, tab_health, tab_orders, tab_forecast, tab_compare = st.tabs(
            ["概览", "健康度", "工单与成本", "Top-5 风险", "四臂对比"]
        )

        # ------------------------------------------------------------- 概览
        with tab_overview:
            _metric_row(
                st,
                [
                    ("网络可用率", f"{float(overview['uptime_pct'] or 0):.2f}%", "ADR-0001：车道等权、时间加权"),
                    ("周期 LCC", _money(overview["cost_per_km_year"]), "每 km·年；台账 + 期末续建负债，CRF 年化（ADR-0017）"),
                    ("失效边次", f"{int(overview['failures'])}", "`failure_event` 中 action = close"),
                    ("工单完工率", f"{overview['completion_rate'] * 100:.0f}%", f"{overview['orders_done']} / {overview['orders_issued']}"),
                ],
            )
            _metric_row(
                st,
                [
                    ("局方成本", _money(overview["agency_cost"]), "日常 + 修复 + 重建"),
                    ("用户成本", _money(overview["user_cost"]), "延误 + 绕行 + 运营"),
                    ("期末续建负债", _money(overview["rebuild_liability"]), f"{overview['failed_edges']} 条边仍为 health = 0"),
                    ("平均健康度", f"{overview['mean_health']:.1f}", "0–100"),
                ],
            )

            if kpis:
                frame = pd.DataFrame(kpis)
                # KPI 表存的是 0..1 的小数，图上要看百分数
                frame["可用率 %"] = frame["network_uptime"] * 100.0
                frame = frame.rename(columns={"health_variance": "健康方差"})
                st.subheader("可用率与健康方差")
                st.line_chart(frame, x="step", y="可用率 %")
                st.line_chart(frame, x="step", y="健康方差")

            windows = data.budget_windows(con, ref.run_id)
            if windows:
                st.subheader("预算窗口：额度 vs 实花")
                frame = pd.DataFrame(windows)
                frame["窗口"] = frame["window_start"].map(lambda s: f"{int(s) / 3600:.0f}h")
                st.bar_chart(frame, x="窗口", y=["budget_total", "spent"])
                st.caption(
                    "预算通常不是绑定约束（R-5：4 M 额度实测最高只花 2.8 M），"
                    "真正绑定的是同时在场的工作面数。"
                )

        # ----------------------------------------------------------- 健康度
        with tab_health:
            snapshot = data.edge_snapshot(con)
            if snapshot:
                st.subheader("当前边状态（最差在前）")
                frame = pd.DataFrame(snapshot)[
                    ["edge_id", "health", "status_label", "lanes", "closed_lanes", "length_m"]
                ].rename(
                    columns={
                        "edge_id": "边",
                        "health": "健康度",
                        "status_label": "状态",
                        "lanes": "车道",
                        "closed_lanes": "已封车道",
                        "length_m": "长度 m",
                    }
                )
                st.dataframe(frame, hide_index=True)

            history = data.health_history(con, ref.run_id)
            if history:
                st.subheader("健康度演化（每条边一条线）")
                frame = pd.DataFrame(history).pivot(
                    index="step", columns="edge_id", values="health"
                )
                # 720 个快照 × 25 条边：全画会糊成一片，按步长抽稀到 ~600 行
                stride = max(1, len(frame) // 600)
                st.line_chart(frame.iloc[::stride])
                st.caption(
                    f"共 {len(frame)} 个快照，图中每 {stride} 个取 1 个。"
                    "曲线台阶状是四次方法则的粒度（R-6），不是噪声。"
                )

        # -------------------------------------------------------- 工单与成本
        with tab_orders:
            orders = data.work_orders(con, ref.run_id)
            _metric_row(
                st,
                [
                    ("已下发", str(overview["orders_issued"]), "planned + active + done"),
                    ("已完工", str(overview["orders_done"]), "status = done"),
                    ("未完工", str(overview["orders_open"]), "窗口结束时仍在施工/排队"),
                    ("失效事件", str(len(data.failures(con, ref.run_id))), "含 warn / speed_limit / close / reopen"),
                ],
            )

            if orders:
                st.subheader("工单")
                frame = pd.DataFrame(orders)[
                    ["order_id", "created_step", "edge_id", "treatment", "cost",
                     "duration_s", "status", "health_before", "health_after"]
                ].rename(
                    columns={
                        "order_id": "#",
                        "created_step": "下发步",
                        "edge_id": "边",
                        "treatment": "处治",
                        "cost": "成本",
                        "duration_s": "工期 s",
                        "status": "状态",
                        "health_before": "修前",
                        "health_after": "修后",
                    }
                )
                st.dataframe(frame, hide_index=True)
                st.caption(
                    "未完工不是失败：rebuild 工期 4 h，而窗口只有 12 h，"
                    "最后几小时下发的工单本来就做不完（ADR-0013）。"
                )

            costs = data.cost_breakdown(con, ref.run_id)
            if costs:
                st.subheader("成本构成")
                frame = pd.DataFrame(costs).rename(
                    columns={"label": "项目", "amount": "金额", "side": "侧"}
                )[["项目", "金额", "侧"]]
                st.dataframe(frame, hide_index=True)
                st.bar_chart(pd.DataFrame(costs), x="label", y="amount")
                st.caption(
                    "“期末续建负债”是没付的账单：不计入它，不养护臂会因为局方成本为 0 "
                    "而显得最省（ADR-0017）。"
                )

            events = data.failures(con, ref.run_id)
            if events:
                st.subheader("失效/执行事件")
                st.dataframe(pd.DataFrame(events), hide_index=True)

        # ------------------------------------------------------- Top-5 风险
        with tab_forecast:
            rows = data.top_risk(con, ref.run_id, limit=5)
            if rows:
                st.dataframe(pd.DataFrame(rows), hide_index=True)
            else:
                st.info("没有可用的预测行（需要至少 k 个健康快照）。")
            st.warning(
                "这是题目要求的“未来 1,000 步最可能失效的 Top-5”查询，"
                "**不参与调度**。实测该视野不如直接看健康度：1,000 步 recall 32–77%，"
                "而从 50 点掉到 0 要 ~4 h（ADR-0016）。"
            )

        # --------------------------------------------------------- 四臂对比
        with tab_compare:
            rows = data.comparison_rows()
            if not rows:
                st.info("`outputs/runs/` 下还没有可对比的运行。")
            else:
                st.subheader("逐运行明细")
                frame = pd.DataFrame(rows)
                # 金额换单位再显示：整串 54,000,000 会把后面几列挤出屏幕。
                # 单位写进表头，表里只留一位小数。
                frame["臂"] = frame["label"]
                frame["可用率 %"] = frame["uptime_pct"]
                frame["失效"] = frame["failures"]
                frame["完工"] = frame["repairs_done"]
                frame["局方成本 M$"] = frame["agency_cost"] / 1e6
                frame["期末负债 M$"] = frame["rebuild_liability"] / 1e6
                frame["周期 LCC M$"] = frame["cycle_lcc"] / 1e6
                frame["k$/(km·年)"] = frame["cost_per_km_year"] / 1e3
                st.dataframe(
                    frame[
                        ["臂", "seed", "可用率 %", "失效", "完工",
                         "局方成本 M$", "期末负债 M$", "周期 LCC M$", "k$/(km·年)"]
                    ],
                    hide_index=True,
                    column_config={
                        "可用率 %": st.column_config.NumberColumn(format="%.2f"),
                        "局方成本 M$": st.column_config.NumberColumn(format="%.1f"),
                        "期末负债 M$": st.column_config.NumberColumn(format="%.1f"),
                        "周期 LCC M$": st.column_config.NumberColumn(format="%.1f"),
                        "k$/(km·年)": st.column_config.NumberColumn(format="%.1f"),
                    },
                )

                st.subheader("按臂平均的 $/(km·年)")
                grouped = (
                    pd.DataFrame(rows)
                    .groupby("label", as_index=False)["cost_per_km_year"]
                    .mean()
                )
                st.bar_chart(grouped, x="label", y="cost_per_km_year")
                st.caption(
                    "资源梯度（×0.5/×1/×2）的运行在 `outputs/gradient/`，"
                    "用 `roadpms-gradient` 查看；混进主表会被当成多个 seed（ADR-0019）。"
                )
    finally:
        con.close()

    return 0


if __name__ == "__main__":  # pragma: no cover
    # Streamlit 的 runner 也以 __main__ 执行本文件。返回 0 时**不要**抛 SystemExit：
    # 否则正常结束会被 Streamlit 记成异常（AppTest 里表现为 at.exception 非空）。
    _code = main()
    if _code:
        raise SystemExit(_code)
