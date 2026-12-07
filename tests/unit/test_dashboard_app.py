"""Streamlit 看板冒烟：真跑一次脚本，确认没有异常、关键元素出现。

为什么值得有这一层：`data.py` 的测试只覆盖 SQL 与口径，覆盖不到
`st.dataframe(...)` 这类 API 用法错误（参数名、列不存在、pivot 失败）。
AppTest 在进程内跑真实脚本，能在 CI 里挡住"看板一打开就红"的情况。

没有装可选依赖时自动跳过（`.[dev]` 不含 streamlit）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402

APP = Path(__file__).resolve().parents[2] / "src" / "roadpms" / "dashboard" / "app.py"


@pytest.fixture()
def runs_dir(tmp_path, monkeypatch, make_run_db) -> Path:
    runs = tmp_path / "runs"
    make_run_db(runs / "uniform_s42" / "run.db")
    make_run_db(runs / "reactive_s42" / "run.db", run_id="reactive_s42", strategy="reactive")

    from roadpms.dashboard import data

    monkeypatch.setattr(data, "RUNS_DIR", runs)
    return runs


def test_app_renders_without_exception(runs_dir) -> None:
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()

    assert not at.exception
    labels = [metric.label for metric in at.metric]
    assert "网络可用率" in labels
    assert "周期 LCC" in labels
    assert "工单完工率" in labels
    # 6 张图：概览 2 折线 + 1 柱状、健康度 1 折线、工单 1 柱状、对比 1 柱状
    assert len(at.get("vega_lite_chart")) == 6


def test_app_has_all_tabs(runs_dir) -> None:
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()

    assert [tab.label for tab in at.tabs] == [
        "概览",
        "健康度",
        "工单与成本",
        "Top-5 风险",
        "四臂对比",
    ]


def test_app_shows_empty_state_without_runs(tmp_path, monkeypatch) -> None:
    from roadpms.dashboard import data

    monkeypatch.setattr(data, "RUNS_DIR", tmp_path / "empty")

    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()

    assert not at.exception
    assert any("还没有运行结果" in str(w.value) for w in at.warning)
