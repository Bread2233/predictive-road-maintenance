"""资产登记（P0 已可规划，P1 落盘 + 接入 netconvert）。

20 个桥/隧从 25 条主环线边中确定性地抽取（固定 seed，可复现），
其余边按普通路段登记（asset_type='road' 只在报表里出现，不入 network_asset）。
"""

from __future__ import annotations

import csv
import random
from collections.abc import Sequence
from pathlib import Path

from roadpms.common.config import Config
from roadpms.scenario.network_builder import NetworkPlan


def plan_assets(config: Config, plan: NetworkPlan) -> list[dict]:
    count = config.as_int("assets.count")
    if count > plan.segments:
        raise ValueError(f"资产数 {count} 超过路网边数 {plan.segments}")
    bridge_share = config.as_float("assets.bridge_share")
    seed = config.as_int("simulation.seed")
    crit_lo, crit_hi = config.require("assets.criticality_range")
    detour_lo, detour_hi = config.require("assets.detour_km_range")
    year_lo, year_hi = config.require("assets.build_year_range")
    cost_per_m = config.require("assets.replacement_cost_per_m")
    speed_ms = config.as_float("network.speed_limit_kmh") / 3.6

    rng = random.Random(seed)
    chosen = sorted(rng.sample(range(plan.segments), count))
    n_bridge = round(count * bridge_share)
    kinds = ["bridge"] * n_bridge + ["tunnel"] * (count - n_bridge)
    rng.shuffle(kinds)

    assets: list[dict] = []
    for index, (edge_index, asset_type) in enumerate(zip(chosen, kinds), start=1):
        prefix = "BR" if asset_type == "bridge" else "TN"
        assets.append(
            {
                "asset_id": f"{prefix}-{index:02d}",
                "edge_id": plan.edges[edge_index],
                "asset_type": asset_type,
                "road_name": f"Ring {asset_type} {index:02d}",
                "length_m": plan.segment_length_m,
                "lanes": plan.lanes,
                "speed_limit_ms": speed_ms,
                "criticality": round(rng.uniform(float(crit_lo), float(crit_hi)), 2),
                "detour_km": round(rng.uniform(float(detour_lo), float(detour_hi)), 1),
                "replacement_cost": round(
                    plan.segment_length_m * float(cost_per_m[asset_type]), 2
                ),
                "build_year": rng.randint(int(year_lo), int(year_hi)),
            }
        )
    return assets


def write_assets_csv(assets: Sequence[dict], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(assets[0].keys()))
        writer.writeheader()
        writer.writerows(assets)
    return target
