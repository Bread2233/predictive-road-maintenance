"""roadpms-sim —— 跑一次仿真。

四臂差异只来自 `config/strategies/*.yaml` 的三个字段（ADR-0008）：
    trigger    never | on_failure | preventive
    selection  none | lowest_health_first | expected_loss | benefit_cost
    budget_multiplier
因此 CLI 不需要为每个策略写分支。
"""

from __future__ import annotations

import argparse
from pathlib import Path

from roadpms.cli import load_bundle, positive_int
from roadpms.common.paths import RUNS_DIR, new_run_id
from roadpms.maintenance.scheduler import (
    policy_max_orders,
    policy_window_budget,
    scaled_limits,
)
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
    parser.add_argument("--seed", type=int, default=None,
                        help="覆盖 simulation.seed（配对实验用：各臂同 seed）")
    parser.add_argument("--steps", type=positive_int, default=None, help="覆盖总步数（冒烟用）")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--resource-scale",
        type=float,
        default=None,
        help="预算与产能同乘的系数（P7b 资源梯度；1.0 = 基线，见 R-5）",
    )
    args = parser.parse_args(argv)

    overrides: dict[str, dict[str, float]] = {}
    if args.seed is not None:
        overrides["simulation"] = {"seed": args.seed}
    if args.resource_scale is not None:
        # 先按基线读一次，才能算出"乘以系数后"的绝对预算与队伍数
        baseline = load_bundle(scenario=args.scenario, strategy=args.strategy)
        budget, orders = scaled_limits(baseline, args.resource_scale)
        overrides["budget"] = {
            "per_window": budget,
            "max_orders_per_window": orders,
            "resource_scale": float(args.resource_scale),
        }
    config = load_bundle(
        scenario=args.scenario,
        strategy=args.strategy,
        overrides=overrides or None,
    )
    plan = plan_network(config)

    step_length = config.as_float("simulation.step_length_s")
    duration = config.as_float("simulation.duration_s")
    total_steps = args.steps or int(duration / step_length)
    target_passes = config.as_int("simulation.target_edge_passes")
    snapshot_every = int(config.as_float("simulation.snapshot_interval_s") / step_length)
    kpi_every = int(config.as_float("simulation.kpi_interval_s") / step_length)
    scheduler_every = int(config.as_float("scheduler.interval_steps"))

    trigger = str(config.get("policy.trigger", "preventive"))
    selection = str(config.get("policy.selection", "benefit_cost"))
    window_budget = policy_window_budget(config)
    max_orders = policy_max_orders(config)

    run_id = args.run_id or new_run_id(args.strategy)
    db_path = Path(args.db) if args.db else RUNS_DIR / run_id / "run.db"

    print(f"运行规划 : {run_id}")
    print(f"  策略      : {args.strategy} (trigger={trigger}, selection={selection})")
    scale = config.as_float("budget.resource_scale")
    if scale != 1.0:
        print(f"  资源缩放  : ×{scale:g}（预算与施工队同乘，P7b）")
    print(f"  seed      : {config.as_int('simulation.seed')}")
    print(f"  总步数    : {total_steps:,}（{total_steps * step_length:,.0f} s）")
    print(f"  目标过边  : {target_passes:,} → 每边 ≈ {target_passes // plan.segments} 次")
    print(f"  快照/预测 : 每 {snapshot_every:,} 步；Top-N 视野 "
          f"{config.as_int('scheduler.forecast_horizon_steps'):,} 步")
    print(f"  KPI       : 每 {kpi_every:,} 步")
    if window_budget > 0 and max_orders > 0:
        print(f"  调度      : 每 {scheduler_every:,} 步，预算 {window_budget:,.0f}"
              f"（上限 {max_orders} 单/窗口）")
    else:
        print(f"  调度      : 每 {scheduler_every:,} 步，预算 0 → 不派工（零养护基线）")
    print(f"  DB        : {db_path}")

    if args.dry_run:
        print("\n[dry-run] 未启动 SUMO，未写任何文件。")
        return 0

    from roadpms.simulation.runner import SimulationRunner

    try:
        result = SimulationRunner(
            config,
            run_id=run_id,
            db_path=db_path,
            steps=args.steps,
            strategy=args.strategy,
        ).run()
    except FileNotFoundError as exc:
        print(f"\n[缺少场景文件] {exc}")
        return 3

    drift = (result.passages - target_passes) / target_passes
    print(
        f"\n完成：{result.steps:,} 步 / {result.passages:,} 次过边"
        f"（目标 {target_passes:,}，偏差 {drift * 100:+.2f}%）"
    )
    print(
        f"      失效 {result.failures} 次 / 平均健康度 {result.mean_health:.1f}"
        f" / {result.wall_clock_s:.1f} s"
    )
    if result.orders_issued:
        rate = result.completion_rate or 0.0
        print(
            f"      工单 {result.orders_issued} 单 → 完工 {result.orders_done}"
            f"（{rate * 100:.0f}%），局方 {result.agency_cost:,.0f}"
            f" / 用户 {result.user_cost:,.0f}"
        )
    else:
        print("      工单 0 单（零养护臂）")
    print(
        f"      可用率 {result.uptime_pct:.2f}%（最低 {result.min_uptime_pct:.2f}%）"
    )
    print(f"      → {result.db_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
