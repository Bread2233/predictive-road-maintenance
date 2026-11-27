"""累积损伤模型。

    damage_delta = scale_k · (W / W_std)^load_exponent · speed_factor · asset_factor

* 四次方法则（AASHTO ESAL）：载重翻倍 → 损伤约 16 倍；卡车与小汽车的差异是数量级级别的。
* 速度因子刻画动态轮载放大（经验占位，D-002 待复议）。
* 资产因子：桥 / 隧比普通路段更易损。
单位：健康度百分点。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from roadpms.common.config import Config


def esal_ratio(weight_t: float, *, standard_axle_t: float, load_exponent: float) -> float:
    if weight_t <= 0:
        raise ValueError("weight_t 必须为正")
    return (weight_t / standard_axle_t) ** load_exponent


def speed_factor(
    speed_ms: float, *, ref_speed_ms: float, alpha: float, cap_ratio: float
) -> float:
    """速度越高，动态轮载冲击越大；用二次项近似并在 cap 处截断。"""
    if speed_ms <= 0:
        return 1.0
    factor = 1.0 + alpha * (speed_ms / ref_speed_ms) ** 2
    return min(factor, cap_ratio)


def asset_factor(asset_type: str, factors: Mapping[str, float]) -> float:
    try:
        return float(factors[asset_type])
    except KeyError as exc:
        raise KeyError(f"asset_factor 缺少类型 {asset_type!r}，已有：{sorted(factors)}") from exc


def unit_damage(
    weight_t: float,
    speed_ms: float,
    asset_type: str,
    *,
    standard_axle_t: float,
    load_exponent: float,
    speed_ref_ms: float,
    speed_alpha: float,
    speed_cap_ratio: float,
    asset_factors: Mapping[str, float],
) -> float:
    """scale_k = 1 时的损伤（便于校准与参数扫描）。"""
    return (
        esal_ratio(weight_t, standard_axle_t=standard_axle_t, load_exponent=load_exponent)
        * speed_factor(
            speed_ms, ref_speed_ms=speed_ref_ms, alpha=speed_alpha, cap_ratio=speed_cap_ratio
        )
        * asset_factor(asset_type, asset_factors)
    )


def damage_delta(
    weight_t: float,
    speed_ms: float,
    asset_type: str,
    *,
    scale_k: float,
    standard_axle_t: float,
    load_exponent: float,
    speed_ref_ms: float,
    speed_alpha: float,
    speed_cap_ratio: float,
    asset_factors: Mapping[str, float],
    clamp: float = 100.0,
) -> float:
    """单次通过造成的健康度损失（百分点），上限 clamp。"""
    unit = unit_damage(
        weight_t,
        speed_ms,
        asset_type,
        standard_axle_t=standard_axle_t,
        load_exponent=load_exponent,
        speed_ref_ms=speed_ref_ms,
        speed_alpha=speed_alpha,
        speed_cap_ratio=speed_cap_ratio,
        asset_factors=asset_factors,
    )
    return min(scale_k * unit, clamp)


def damage_from_config(
    *, weight_t: float, speed_ms: float, asset_type: str, cfg: Config
) -> float:
    """从合并后的配置（damage_model.yaml）直接计算。"""
    return damage_delta(
        weight_t,
        speed_ms,
        asset_type,
        scale_k=cfg.as_float("scale.truck_scale_k"),
        standard_axle_t=cfg.as_float("model.standard_axle_t"),
        load_exponent=cfg.as_float("model.load_exponent"),
        speed_ref_ms=cfg.as_float("model.speed_ref_ms"),
        speed_alpha=cfg.as_float("model.speed_alpha"),
        speed_cap_ratio=cfg.as_float("model.speed_cap_ratio"),
        asset_factors=dict(cfg.require("asset_factor")),
    )


def fleet_spec(vclass: str, fleet: Mapping[str, Mapping[str, Any]]) -> Mapping[str, Any]:
    """按 sumo_vclass 反查车队条目（第一个匹配即返回）。"""
    for spec in fleet.values():
        if spec.get("sumo_vclass") == vclass:
            return spec
    raise KeyError(f"车队构成中找不到 sumo_vclass={vclass!r}")
