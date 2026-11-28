"""roadpms-calibrate —— 反解损伤系数 k，并检查配置值是否漂移（P1c）。"""

from __future__ import annotations

import argparse

from roadpms.cli import load_bundle
from roadpms.scenario.assets import plan_assets
from roadpms.scenario.calibration import calibrate
from roadpms.scenario.demand import plan_demand
from roadpms.scenario.network_builder import plan_network


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="roadpms-calibrate",
        description="按真实需求反解 scale.truck_scale_k，并检查配置漂移",
    )
    parser.add_argument("--scenario", default="config/scenario.yaml")
    parser.add_argument(
        "--no-check", action="store_true", help="只打印，不因漂移返回非零（默认漂移即失败）"
    )
    args = parser.parse_args(argv)

    config = load_bundle(scenario=args.scenario)
    plan = plan_network(config)
    demand = plan_demand(config, plan)
    assets = plan_assets(config, plan)
    report = calibrate(config, demand, assets)

    print("损伤系数校准（P1c）")
    print(
        f"  锚点          : 最忙资产边 {report.anchor_passes} 次过边"
        f" × 系数 {report.anchor_factor:.2f}（最脆弱资产类型）"
    )
    print(
        f"  目标损失      : {report.target_health_loss:.0f} 点"
        f"（≈ {report.target_health_loss / 100:.2f} 次失效）"
    )
    print(f"  速度因子      : {report.speed_factor:.3f}（自由流，未模拟限速后的负反馈）")
    print(f"  反解 k        : {report.scale_k:.6f}")
    print(f"  配置 k        : {report.configured_k:.6f}")
    verdict = "✓ 一致" if report.within_tolerance else "✗ 漂移"
    print(
        f"  偏差          : {report.drift * 100:.1f}%"
        f"（容差 {report.tolerance * 100:.0f}%）{verdict}"
    )
    print()
    print("单次通过伤害（百分点）")
    print(f"  重卡 × 最脆弱资产 : {report.heavy_truck_pass_damage:.2f}")
    print(f"  车队平均          : {report.fleet_mean_pass_damage:.4f}")
    print(f"  小汽车            : {report.car_pass_damage:.6f}")
    print()
    print("窗口内预期（不修复、自由流）")
    print(f"  会失效的资产 : {report.failing_assets} / {len(report.projections)}")
    print(f"  失效次数     : 最多 {report.max_failures:.2f} / 最少 {report.min_failures:.2f}")
    print()
    print("按预期损失排序（Top 5）")
    for item in sorted(report.projections, key=lambda row: row.expected_loss, reverse=True)[:5]:
        print(
            f"  {item.asset_id:<6} {item.asset_type:<6} {item.edge_id:<5}"
            f" {item.passes:>4} 次 → {item.expected_loss:6.1f} 点"
            f"（{item.failures:.2f} 次失效）"
        )

    if not report.within_tolerance and not args.no_check:
        print(
            "\n配置与反解不一致：请把 config/damage_model.yaml#scale.truck_scale_k "
            f"改为 {report.scale_k:.6f}，或说明为何保留现值。"
        )
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
