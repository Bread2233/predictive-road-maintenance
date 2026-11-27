"""roadpms-sim —— 跑一次仿真（P0：可 --dry-run 打印按口径计划的运行）。"""

from __future__ import annotations

import argparse
from pathlib import Path

from roadpms.cli import load_bundle, positive_int
from roadpms.common.paths import RUNS_DIR, new_run_id
from roadpms.scenario.network_builder import plan_network


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="roadpms-sim", description="TraCI 仿真主循环（一次运行 = 一个 run.db）"
    )
    parser.add_argument("--scenario", default="config/scenario.yaml")
    parser.add_argument("--strategy", default="priority_preventive",
                        help="config/strategies/ 下的策略名")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--db", default=None, help="显式指定 DB 路径")
    parser.add_argument("--steps", type=positive_int, default=None, help="覆盖总步数（冒烟用）")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    config = load_bundle(scenario=args.scenario, strategy=args.strategy)
    plan = plan_network(config)

    step_length = config.as_float("simulation.step_length_s")
    duration = config.as_float("simulation.duration_s")
    total_steps = args.steps or int(duration / step_length)
    target_passes = config.as_int("simulation.target_edge_passes")
    snapshot_every = int(config.as_float("simulation.snapshot_interval_s") / step_length)
    kpi_every = int(config.as_float("simulation.kpi_interval_s") / step_length)
    scheduler_every = int(config.as_float("scheduler.interval_steps"))

    run_id = args.run_id or new_run_id(args.strategy)
    db_path = Path(args.db) if args.db else RUNS_DIR / run_id / "run.db"

    print(f"运行规划 : {run_id}")
    print(f"  策略      : {args.strategy} "
          f"({config.get('policy.selection', '-')})")
    print(f"  总步数    : {total_steps:,}（{total_steps * step_length:,.0f} s）")
    print(f"  目标过边  : {target_passes:,} → 每边 ≈ {target_passes // plan.segments} 次")
    print(f"  快照/预测 : 每 {snapshot_every:,} 步；Top-N 视野 "
          f"{config.as_int('scheduler.forecast_horizon_steps'):,} 步")
    print(f"  KPI       : 每 {kpi_every:,} 步")
    print(f"  调度      : 每 {scheduler_every:,} 步，预算 "
          f"{config.as_float('budget.per_window'):,.0f}")
    print(f"  DB        : {db_path}")

    if args.dry_run:
        print("\n[dry-run] 未启动 SUMO，未写任何文件。")
        return 0

    from roadpms.simulation.runner import SimulationRunner

    try:
        result = SimulationRunner(config, run_id=run_id, db_path=db_path).run()
    except NotImplementedError as exc:
        print(f"\n[P2 未实现] {exc}")
        return 3

    print(f"\n完成：{result.steps:,} 步 / {result.passages:,} 次过边 / "
          f"{result.wall_clock_s:.1f} s → {result.db_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
