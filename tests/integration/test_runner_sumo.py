"""TraCI 主循环的端到端测试（需要本机 SUMO，CI 跳过）。

为什么跑 30 min 而不是 12 h：验证的是"数据面是否正确"，
不是规模口径（规模口径由 ``--steps`` 之外的完整运行 + 容差断言负责）。
30 min 内仍有几十辆车、数百次过边，足以覆盖订阅差分、损伤计算、快照、KPI。
"""

from __future__ import annotations

import pytest

from roadpms.cli import load_bundle
from roadpms.database.connection import connect
from roadpms.scenario.demand import build_demand
from roadpms.scenario.network_builder import build_network, plan_network
from roadpms.scenario.sumocfg import write_sumocfg
from roadpms.simulation.runner import SimulationRunner


@pytest.mark.needs_sumo
@pytest.mark.integration
def test_runner_records_passages_damage_and_kpi(tmp_path) -> None:
    config = load_bundle(scenario="config/scenario.yaml", strategy="do_nothing")
    plan = plan_network(config)

    network_dir = tmp_path / "network"
    demand_dir = tmp_path / "demand"
    build_network(config, network_dir)
    build_demand(config, demand_dir, plan)
    write_sumocfg(config, network_dir / "scenario.sumocfg")
    config = config.merge(
        {"output": {"network_dir": str(network_dir), "demand_dir": str(demand_dir)}}
    )

    db_path = tmp_path / "run.db"
    result = SimulationRunner(
        config, run_id="p2test", db_path=db_path, steps=1800, strategy="do_nothing"
    ).run()
    assert result.steps == 1800
    assert result.passages > 100

    con = connect(db_path, readonly=True)
    try:
        count = con.execute("SELECT COUNT(*) FROM passage_event").fetchone()[0]
        assert count == result.passages

        # 只登记主环线：辅路/联络线不参与健康度
        assert con.execute(
            "SELECT COUNT(*) FROM passage_event WHERE edge_id NOT LIKE 'I\\_%' ESCAPE '\\'"
        ).fetchone()[0] == 0

        # 触发器确实扣了血，且与 passage_event 一一对应
        total_passes = con.execute("SELECT SUM(cumulative_passes) FROM edge_health").fetchone()[0]
        assert total_passes == count
        # 有车过的边必然掉血，没车过的边保持 100（30 min 内远端边可能还没车到）
        damaged = con.execute(
            "SELECT COUNT(*) FROM edge_health WHERE health < 100.0"
        ).fetchone()[0]
        touched = con.execute(
            "SELECT COUNT(DISTINCT edge_id) FROM passage_event"
        ).fetchone()[0]
        assert damaged == touched > 0

        # 损伤集中在卡车（四次方法则）
        truck = con.execute(
            "SELECT AVG(damage_delta) FROM passage_event WHERE vclass = 'truck'"
        ).fetchone()[0]
        car = con.execute(
            "SELECT AVG(damage_delta) FROM passage_event WHERE vclass = 'passenger'"
        ).fetchone()[0]
        assert truck > 100 * car

        # 采集器按间隔落库：1800 步 / 60 s = 30 个快照 × 25 条边
        snapshots = con.execute("SELECT COUNT(*) FROM edge_health_history").fetchone()[0]
        assert snapshots == 25 * 30
        assert con.execute("SELECT COUNT(*) FROM kpi_timeseries").fetchone()[0] >= 5
        assert con.execute("SELECT COUNT(*) FROM edge_traffic_window").fetchone()[0] == 25

        run = con.execute("SELECT strategy, seed FROM sim_run").fetchone()
        assert run["strategy"] == "do_nothing"
        assert run["seed"] == 42
    finally:
        con.close()
