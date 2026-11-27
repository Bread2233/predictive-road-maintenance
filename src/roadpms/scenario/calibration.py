"""损伤系数校准（P0 已有可用的数学模型，P1 接入实际过边数）。

问题：题目给定 10,000 次「过边」的成功标准是"能看到失效"。
若 ``truck_scale_k`` 取值过小，43,200 s 内不会有任何资产失效，整个实验失去意义。

解法：先按车队构成算「单位缩放下的平均单次通过损伤」，再反解 k，
使每个资产在窗口内累计损失的期望值落在目标区间（默认 60–160 点健康度，
即 1–2 次失效）。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def fleet_mix(fleet: Mapping[str, Mapping[str, Any]]) -> dict[str, float]:
    """归一化车队构成，顺带校验 share 之和。"""
    shares = {name: float(spec["share"]) for name, spec in fleet.items()}
    total = sum(shares.values())
    if abs(total - 1.0) > 1e-6:
        raise ValueError(f"车队 share 之和应为 1.0，实际 {total:.6f}")
    return shares


def mean_unit_damage(
    *,
    fleet: Mapping[str, Mapping[str, Any]],
    asset_factor: float,
    load_exponent: float,
    standard_axle_t: float,
    speed_factor: float = 1.0,
) -> float:
    """scale_k = 1 时，单次通过的平均健康度损伤（百分点）。"""
    shares = fleet_mix(fleet)
    esal = 0.0
    for name, spec in fleet.items():
        ratio = float(spec["weight_t"]) / standard_axle_t
        esal += shares[name] * ratio**load_exponent
    return esal * speed_factor * asset_factor


def estimate_scale_k(
    *,
    fleet: Mapping[str, Mapping[str, Any]],
    asset_factor: float,
    load_exponent: float,
    standard_axle_t: float,
    target_health_loss: float = 100.0,
    passes_per_asset: int = 500,
    speed_factor: float = 1.0,
) -> float:
    """反解 ``truck_scale_k``。

    target_health_loss = 每个资产在窗口内要损失的健康度（100 ≈ 恰好失效一次）。
    passes_per_asset   = 每个资产在窗口内承受的过边次数
                         ≈ target_edge_passes / 路网边数。
    """
    if passes_per_asset <= 0:
        raise ValueError("passes_per_asset 必须为正")
    unit = mean_unit_damage(
        fleet=fleet,
        asset_factor=asset_factor,
        load_exponent=load_exponent,
        standard_axle_t=standard_axle_t,
        speed_factor=speed_factor,
    )
    if unit <= 0:
        raise ValueError("单位损伤为 0，检查车队构成与系数")
    return target_health_loss / (passes_per_asset * unit)
