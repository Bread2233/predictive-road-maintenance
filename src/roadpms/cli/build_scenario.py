"""roadpms-build —— 生成 50 km 场景（P1：路网 + 资产 + 需求 + sumocfg）。"""

from __future__ import annotations

import argparse
from pathlib import Path

from roadpms.cli import load_bundle
from roadpms.common.config import resolve_path
from roadpms.scenario.assets import plan_assets, write_assets_csv
from roadpms.scenario.demand import build_demand, plan_demand
from roadpms.scenario.network_builder import build_network, plan_network
from roadpms.scenario.sumocfg import write_sumocfg


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="roadpms-build", description="生成 50 km 路网 + 20 桥隧资产 + 需求"
    )
    parser.add_argument("--scenario", default="config/scenario.yaml")
    parser.add_argument("--out-dir", default=None, help="默认取 config#output.network_dir")
    parser.add_argument("--dry-run", action="store_true", help="只打印规划，不调用 netconvert")
    args = parser.parse_args(argv)

    config = load_bundle(scenario=args.scenario)
    plan = plan_network(config)
    assets = plan_assets(config, plan)
    demand = plan_demand(config, plan)
    bridges = sum(1 for a in assets if a["asset_type"] == "bridge")
    tunnels = len(assets) - bridges
    per_edge = demand.passes_per_edge()
    busiest, quietest = max(per_edge.values()), min(per_edge.values())

    print("场景规划")
    print(f"  主环线    : {plan.segments} 段 × {plan.segment_length_m:.0f} m "
          f"= {plan.total_length_km:.2f} km, {plan.lanes} 车道")
    print(f"  平行辅路  : {'开启' if plan.relief_route else '关闭'}"
          f"（{plan.connectors} 条联络线）")
    print(f"  资产      : {len(assets)} 个（bridge {bridges} / tunnel {tunnels}）"
          f" → {', '.join(a['edge_id'] for a in assets[:5])} …")
    print(f"  目标过边  : {demand.total_passes:,} 次")
    print(f"  车队需求  : {demand.total_vehicles:,} 车次"
          f"（{', '.join(f'{r.route_id}={r.vehicles}' for r in demand.routes)}）")
    print(f"  流量分布  : 最忙 {busiest} / 最闲 {quietest} 次"
          f"（{busiest / max(quietest, 1):.2f}× 差异，短环制造热点）")
    print(f"  仿真窗口  : {config.as_float('simulation.duration_s'):.0f} s"
          f" @ step {config.as_float('simulation.step_length_s'):.1f} s")
    print(f"  伤害校准  : scale_k = {config.as_float('scale.truck_scale_k'):.6f}"
          "（P1c 由 calibration.py 反解）")

    if args.dry_run:
        print("\n[dry-run] 未调用 netconvert，未写任何文件。")
        return 0

    network_dir = (
        Path(args.out_dir) if args.out_dir else resolve_path(config.require("output.network_dir"))
    )
    demand_dir = resolve_path(config.require("output.demand_dir"))
    net_file = build_network(config, network_dir)
    route_file = build_demand(config, demand_dir, plan)
    sumocfg = write_sumocfg(config, network_dir / "scenario.sumocfg")
    asset_csv = write_assets_csv(assets, network_dir / "assets.csv")

    print(f"\n生成完成：{net_file}")
    print(f"           {route_file}")
    print(f"           {sumocfg}")
    print(f"           {asset_csv}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
