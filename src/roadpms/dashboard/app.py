"""Streamlit 看板（P6 实现，不阻塞主线）。

启动：python -m streamlit run src/roadpms/dashboard/app.py
"""

from __future__ import annotations


def main() -> int:
    try:
        import streamlit as st
    except ImportError:
        print("看板需要可选依赖：python -m pip install -e .[dashboard]")
        return 2

    from roadpms.common.paths import RUNS_DIR
    from roadpms.database import repo
    from roadpms.database.connection import connect

    st.set_page_config(page_title="Road PMS", page_icon="🛣️", layout="wide")
    st.title("🛣️ Road Predictive Maintenance")

    candidates = sorted(RUNS_DIR.glob("*/run.db")) if RUNS_DIR.exists() else []
    if not candidates:
        st.info("还没有运行结果。先跑 `roadpms-sim`。")
        return 0

    chosen = st.sidebar.selectbox("run.db", candidates, format_func=lambda p: p.parent.name)
    con = connect(chosen, readonly=True)
    try:
        st.subheader("运行摘要")
        st.dataframe(repo.run_summary(con))
        st.subheader("Top 5 风险边")
        st.dataframe(repo.forecast(con, limit=5))
        st.subheader("KPI 时间序列")
        rows = con.execute(
            "SELECT step, network_uptime, health_variance, closed_lane_ratio "
            "FROM kpi_timeseries ORDER BY step"
        ).fetchall()
        st.line_chart([dict(r) for r in rows], x="step", y="network_uptime")
    finally:
        con.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
