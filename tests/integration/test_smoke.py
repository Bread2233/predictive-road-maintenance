"""端到端冒烟：CLI 的 dry-run 与报告链路（不需要启动 SUMO）。"""

from __future__ import annotations

import pytest

from roadpms.analytics.report import render_run_report
from roadpms.cli.build_scenario import main as build_main
from roadpms.cli.compare import main as compare_main
from roadpms.cli.run_sim import main as sim_main
from roadpms.database import repo
from roadpms.database.connection import connect
from roadpms.database.migrate import apply_migrations


@pytest.mark.integration
def test_build_dry_run_reports_required_scale(capsys) -> None:
    assert build_main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "50.00 km" in out
    assert "20 个" in out
    assert "10,000" in out
    assert "dry-run" in out


@pytest.mark.integration
@pytest.mark.parametrize(
    "strategy",
    ["do_nothing", "reactive", "uniform", "priority_preventive"],
)
def test_sim_dry_run_for_every_strategy(capsys, strategy: str) -> None:
    assert sim_main(["--strategy", strategy, "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "43,200" in out or "总步数" in out
    assert "dry-run" in out
    if strategy == "do_nothing":
        # 零养护基线：预算必须真的是 0，否则 A0 与 A1 会退化成同一个臂
        assert "预算 0" in out
    else:
        from roadpms.common.config import load_config

        budget = load_config("config/maintenance.yaml").as_float("budget.per_window")
        assert f"{budget:,.0f}" in out


@pytest.mark.integration
def test_report_and_compare_on_bootstrapped_db(tmp_path, capsys) -> None:
    db_path = tmp_path / "runs" / "demo" / "run.db"
    apply_migrations(db_path)
    con = connect(db_path)
    try:
        repo.start_run(
            con,
            run_id="demo",
            scenario="smoke",
            strategy="priority_preventive",
            seed=42,
            step_length_s=1.0,
            config_hash="smoke",
        )
        repo.seed_edges(
            con,
            [
                {"edge_id": "I_0", "lanes": 3, "length_m": 2000},
                {"edge_id": "I_1", "lanes": 3, "length_m": 2000},
            ],
        )
        con.execute(
            "INSERT INTO network_asset (asset_id, edge_id, asset_type, length_m, lanes, "
            "speed_limit_ms, criticality, detour_km) "
            "VALUES ('BR-01','I_0','bridge',2000,3,27.8,0.9,5.0)"
        )
        con.commit()

        target = render_run_report(con, tmp_path / "report.html")
        html = target.read_text(encoding="utf-8")
        assert "运行报告" in html
        assert "Top 5" in html
    finally:
        con.close()

    assert compare_main(["--runs-dir", str(tmp_path / "runs")]) == 0
    assert "priority_preventive" in capsys.readouterr().out
