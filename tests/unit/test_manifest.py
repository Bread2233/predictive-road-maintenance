"""manifest.json：每次运行的自证文件。

它必须能回答四个问题，且**全部从 DB 读**（口径唯一）：
1. 这一跑用的是什么配置（config_hash / git commit / SUMO 版本）；
2. 用了多少资源（预算 / 产能 / 资源梯度系数）；
3. 结果是什么（过边 / 失效 / 成本 / 期末负债）；
4. 参数是否被覆盖过（resource_scale != 1 时能看出来）。
"""

from __future__ import annotations

import json

import pytest

from roadpms.database import repo
from roadpms.database.connection import connect
from roadpms.database.migrate import apply_migrations
from roadpms.simulation.manifest import build_manifest, write_manifest


@pytest.fixture()
def con(tmp_path):
    path = tmp_path / "run.db"
    apply_migrations(path)
    connection = connect(path)
    repo.seed_params(
        connection,
        {
            "discount_rate": 0.05,
            "analysis_years": 20.0,
            "budget_per_window": 2_000_000.0,
            "budget_multiplier": 1.0,
            "budget_max_orders": 2.0,
            "resource_scale": 0.5,
        },
    )
    repo.start_run(
        connection,
        run_id="uniform_s42_x0.5",
        scenario="unit-test",
        strategy="uniform",
        seed=42,
        step_length_s=1.0,
        config_hash="abc123",
        sumo_version="1.26.0",
        git_commit="deadbee",
        notes=None,
    )
    repo.seed_edges(
        connection,
        [
            {"edge_id": "I_0", "lanes": 3, "length_m": 2000},
            {"edge_id": "I_1", "lanes": 3, "length_m": 2000},
        ],
    )
    connection.execute("UPDATE edge_health SET health = 0 WHERE edge_id = 'I_0'")
    repo.insert_cost(
        connection, "uniform_s42_x0.5", step=0, edge_id="I_0", cost_type="agency_repair", amount=240_000
    )
    connection.execute(
        "UPDATE sim_run SET finished_at = '2026-12-02T00:00:00Z', notes = ? WHERE run_id = ?",
        (json.dumps({"steps": 43200, "uptime_pct": 84.28, "completion_rate": 0.8}), "uniform_s42_x0.5"),
    )
    connection.commit()
    yield connection
    connection.close()


def test_manifest_records_resources_and_config(con) -> None:
    manifest = build_manifest(con, "uniform_s42_x0.5")

    assert manifest["config_hash"] == "abc123"
    assert manifest["git_commit"] == "deadbee"
    assert manifest["sumo_version"] == "1.26.0"
    assert manifest["resources"]["resource_scale"] == "0.5"
    assert float(manifest["resources"]["budget_per_window"]) == pytest.approx(2_000_000.0)
    assert float(manifest["resources"]["max_orders_per_window"]) == pytest.approx(2.0)
    assert manifest["simulation"]["steps"] == 43200


def test_manifest_records_results_and_liability(con) -> None:
    manifest = build_manifest(con, "uniform_s42_x0.5")

    assert manifest["result"]["passages"] == 0  # 没插 passage_event，不能编造
    assert manifest["result"]["agency_cost"] == pytest.approx(240_000.0)
    # 一条 health=0 的边 × 2000 m × 1800 = 3.6 M
    assert manifest["result"]["rebuild_liability"] == pytest.approx(3_600_000.0)
    assert manifest["result"]["failed_edges_at_end"] == 1
    assert manifest["result"]["network_km"] == pytest.approx(4.0)
    assert manifest["result"]["uptime_pct"] == pytest.approx(84.28)


def test_manifest_rejects_unknown_run(con) -> None:
    with pytest.raises(ValueError):
        build_manifest(con, "nope")


def test_write_manifest_is_utf8_and_round_trips(con, tmp_path) -> None:
    manifest = build_manifest(con, "uniform_s42_x0.5")
    target = write_manifest(tmp_path / "run" / "manifest.json", manifest)

    assert target.exists()
    text = target.read_text(encoding="utf-8")
    assert "uniform_s42_x0.5" in text
    assert json.loads(text)["run_id"] == "uniform_s42_x0.5"
