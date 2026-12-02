"""图表与对比报告渲染测试（P5）。

这些测试守住三件事：
1. SVG 是**合法 XML**（浏览器能渲染，不是拼字符串拼坏的）；
2. 图表数值来自数据而不是写死（柱高、堆叠总量、折线点数）；
3. 报告结论**由实测数据生成**，缺臂时降级而不是编造。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from roadpms.analytics.plots import (
    _nice_max,
    bar_chart_svg,
    line_chart_svg,
    stacked_bar_svg,
)
from roadpms.analytics.report import render_comparison_report
from roadpms.database import repo
from roadpms.database.connection import connect
from roadpms.database.migrate import apply_migrations

SVG_NS = "{http://www.w3.org/2000/svg}"


# ---------------------------------------------------------------- 图表
def _parse(svg: str) -> ET.Element:
    return ET.fromstring(svg)


def test_nice_max_keeps_bar_height_readable() -> None:
    # 56.4 若被放大到 100，柱子只剩 56% 高；应该取到 60。
    assert _nice_max(56.4) == pytest.approx(60.0)
    assert _nice_max(88.59) == pytest.approx(100.0)
    assert _nice_max(0.0) == pytest.approx(1.0)


def test_bar_chart_is_valid_svg_with_one_rect_per_value() -> None:
    svg = bar_chart_svg(
        ["A0", "A1", "A2"],
        [("可用率", [79.5, 80.73, 88.59])],
        title="uptime",
        digits=1,
    )
    root = _parse(svg)
    rects = list(root.iter(f"{SVG_NS}rect"))
    # 1 个图例色块 + 3 根柱子
    assert len(rects) == 4
    heights = [float(r.get("height")) for r in rects[1:]]
    assert heights == sorted(heights)  # 数据升序 → 柱高升序
    texts = [t.text for t in root.iter(f"{SVG_NS}text")]
    assert "uptime" in texts
    assert "88.6" in texts  # 标签跟随数据


def test_stacked_bar_totals_are_sum_of_segments() -> None:
    svg = stacked_bar_svg(
        ["A0", "A2"],
        [("局方", [0.0, 16.24]), ("用户", [0.008, 0.004]), ("负债", [56.4, 22.8])],
        title="LCC",
    )
    root = _parse(svg)
    texts = [t.text for t in root.iter(f"{SVG_NS}text")]
    assert "56" in texts  # A0 合计 ≈ 56.4 → 四舍五入 56
    assert "39" in texts  # A2 合计 ≈ 39.0
    # 每根柱 3 段 + 3 个图例色块
    assert len(list(root.iter(f"{SVG_NS}rect"))) == 2 * 3 + 3


def test_line_chart_emits_one_polyline_per_series() -> None:
    svg = line_chart_svg(
        [
            ("A0", [(0.0, 1.0), (3600.0, 0.9), (7200.0, 0.8)]),
            ("A2", [(0.0, 1.0), (3600.0, 0.99), (7200.0, 0.98)]),
        ],
        title="uptime",
        x_divisor=3600.0,
    )
    root = _parse(svg)
    lines = list(root.iter(f"{SVG_NS}polyline"))
    assert len(lines) == 2
    assert len(lines[0].get("points").split()) == 3


def test_empty_series_does_not_crash() -> None:
    assert _parse(bar_chart_svg([], [])) is not None
    assert _parse(line_chart_svg([])) is not None


# ---------------------------------------------------------------- 报告
def _make_run(
    path: Path,
    *,
    run_id: str,
    strategy: str,
    seed: int,
    health: float,
    agency: float,
    user: float,
    uptime: float,
) -> None:
    """造一个最小但结构完整的 run.db：能过 load_run 的全部取数口。"""
    apply_migrations(path)
    con = connect(path)
    try:
        repo.seed_params(con, {"discount_rate": 0.05, "analysis_years": 20.0})
        repo.start_run(
            con,
            run_id=run_id,
            scenario="unit-test",
            strategy=strategy,
            seed=seed,
            step_length_s=1.0,
            config_hash="deadbeef",
        )
        repo.seed_edges(
            con,
            [
                {"edge_id": "I_0", "lanes": 3, "length_m": 2000},
                {"edge_id": "I_1", "lanes": 3, "length_m": 2000},
            ],
        )
        con.execute("UPDATE edge_health SET health = ?", (health,))
        for step in (0, 3600):
            repo.insert_kpi(
                con,
                run_id,
                step,
                {
                    "network_uptime": uptime,
                    "health_variance": 10.0,
                    "closed_lane_ratio": 0.0,
                },
            )
        if agency:
            repo.insert_cost(con, run_id, step=0, edge_id="I_0", cost_type="agency_repair", amount=agency)
        if user:
            repo.insert_cost(con, run_id, step=0, edge_id=None, cost_type="user_delay", amount=user)
        con.commit()
    finally:
        con.close()


@pytest.fixture()
def two_arms(tmp_path: Path) -> Path:
    runs_dir = tmp_path / "runs"
    _make_run(
        runs_dir / "do_nothing_s42" / "run.db",
        run_id="do_nothing_s42",
        strategy="do_nothing",
        seed=42,
        health=0.0,
        agency=0.0,
        user=1000.0,
        uptime=0.60,
    )
    _make_run(
        runs_dir / "uniform_s42" / "run.db",
        run_id="uniform_s42",
        strategy="uniform",
        seed=42,
        health=100.0,
        agency=1_000_000.0,
        user=500.0,
        uptime=0.90,
    )
    return runs_dir


def test_comparison_report_renders_all_charts(two_arms: Path, tmp_path: Path) -> None:
    out = tmp_path / "comparison.html"
    target = render_comparison_report(two_arms, out, reference="do_nothing")

    assert target.exists()
    text = target.read_text(encoding="utf-8")
    assert text.count("<svg") == 6
    assert text.count("</svg>") == 6
    for svg in re.findall(r"<svg.*?</svg>", text, re.S):
        ET.fromstring(svg)  # 每张图都是合法 XML
    assert "A0 不养护" in text and "A2 均匀预防" in text


def test_comparison_report_counts_liability(two_arms: Path, tmp_path: Path) -> None:
    """不修臂 2 条边 health=0 → 负债 2 × 2000 m × 1800 = 7.2 M。"""
    out = tmp_path / "comparison.html"
    render_comparison_report(two_arms, out, reference="do_nothing")
    text = out.read_text(encoding="utf-8")

    assert "7,200,000" in text  # 期末负债
    assert "7,201,000" in text  # 周期 LCC = 0 + 1,000 + 7,200,000
    # 结论由数据生成：降幅 (7,201,000 − 1,000,500) / 7,201,000 ≈ 86.1%
    assert "86.1%" in text
    assert "养护值不值" in text


def test_comparison_report_degrades_without_reference(tmp_path: Path) -> None:
    """只有 A2、没有 A0 时不能编造差值，应提示缺参考臂。"""
    runs_dir = tmp_path / "runs"
    _make_run(
        runs_dir / "uniform_s42" / "run.db",
        run_id="uniform_s42",
        strategy="uniform",
        seed=42,
        health=100.0,
        agency=1_000_000.0,
        user=500.0,
        uptime=0.90,
    )
    out = tmp_path / "comparison.html"
    render_comparison_report(runs_dir, out, reference="do_nothing")
    text = out.read_text(encoding="utf-8")

    assert "缺少参考臂" in text
    assert "养护值不值" not in text


def test_comparison_report_rejects_empty_dir(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        render_comparison_report(tmp_path / "nope", tmp_path / "out.html")
