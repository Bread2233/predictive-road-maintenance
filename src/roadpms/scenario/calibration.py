"""损伤系数校准（P1c）：把 ``scale.truck_scale_k`` 反解到"窗口内看得见失效"。

## 为什么需要校准

题目要求 43,200 s 内能观察到失效（health → 0 → 限速/封道）。但
``truck_scale_k`` 是一个**纯标定旋钮**，没有物理单位可查：

* 太小 → 20 个资产一个都不坏 → 四臂曲线重合，对比实验失去意义；
* 太大 → 开局就全坏 → 同样失去区分度。

因此反过来解：先算"单位缩放下的平均单次通过损伤"，再让**锚点资产**
在窗口内累计损失 ``calibration.target_health_loss`` 点健康度。

## 锚点怎么选

锚点 = **过边次数最多的资产边 × 最脆弱的资产类型系数**（保守取上界）：

    k = target_health_loss / (passes_anchor × mean_unit_damage(anchor_factor))

用"最忙 × 最脆弱"而不是"平均"，是为了保证**至少有一个资产会失效**——
否则整轮仿真里没有任何 close 事件，可用率恒为 100%，A0 与 A1 无法区分。

低流量资产因此**不会**失效（本场景约 0.6 次），这不是 bug：
损伤与流量成正比正是"按流量排序"有价值的前提（ADR-0010）。

## 已知简化

* 速度因子按**自由流**（``network.speed_limit_kmh``）计算。失效边被限速后
  单次伤害会下降，形成负反馈；校准刻意不模拟它（保守，即真实伤害只会更小）。
* 这是"加速时间尺度"：真实桥梁不会 12 h 内失效两次。``target_health_loss``
  是**仿真口径**，报告必须写明它不是物理寿命预测（ADR-0011）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from roadpms.common.config import Config
from roadpms.scenario.demand import DemandPlan
from roadpms.simulation.damage import esal_ratio, speed_factor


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
        esal += shares[name] * esal_ratio(
            float(spec["weight_t"]),
            standard_axle_t=standard_axle_t,
            load_exponent=load_exponent,
        )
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


# ---------------------------------------------------------------------------
# 端到端校准：吃真实需求 + 资产清单，吐一张可复核的表
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class AssetProjection:
    """单个资产在窗口内的预期损伤（按自由流速度、不修复的假设）。"""

    asset_id: str
    edge_id: str
    asset_type: str
    passes: int
    expected_loss: float

    @property
    def failures(self) -> float:
        return self.expected_loss / 100.0


@dataclass(frozen=True, slots=True)
class CalibrationReport:
    scale_k: float
    configured_k: float
    target_health_loss: float
    anchor_passes: int
    anchor_factor: float
    speed_factor: float
    fleet_mean_pass_damage: float
    heavy_truck_pass_damage: float
    car_pass_damage: float
    tolerance: float
    projections: tuple[AssetProjection, ...]

    @property
    def drift(self) -> float:
        """配置值与反解值的相对偏差（0.05 = 5%）。"""
        return abs(self.configured_k - self.scale_k) / self.scale_k

    @property
    def within_tolerance(self) -> bool:
        return self.drift <= self.tolerance

    @property
    def failing_assets(self) -> int:
        return sum(1 for item in self.projections if item.failures >= 1.0)

    @property
    def max_failures(self) -> float:
        return max(item.failures for item in self.projections)

    @property
    def min_failures(self) -> float:
        return min(item.failures for item in self.projections)


def calibrate(
    config: Config, demand: DemandPlan, assets: Sequence[Mapping[str, Any]]
) -> CalibrationReport:
    """按真实需求与资产清单反解 k，并与配置值比对。"""
    if not assets:
        raise ValueError("没有资产，无法校准（assets 为空）")

    fleet = config.require("fleet")
    factors = {name: float(value) for name, value in config.require("asset_factor").items()}
    exponent = config.as_float("model.load_exponent")
    standard_axle_t = config.as_float("model.standard_axle_t")
    target = config.as_float("calibration.target_health_loss")
    tolerance = config.as_float("calibration.drift_tolerance")

    free_flow_ms = config.as_float("network.speed_limit_kmh") / 3.6
    speed_boost = speed_factor(
        free_flow_ms,
        ref_speed_ms=config.as_float("model.speed_ref_ms"),
        alpha=config.as_float("model.speed_alpha"),
        cap_ratio=config.as_float("model.speed_cap_ratio"),
    )

    passes = demand.passes_per_edge()
    anchor_passes = max(int(passes[item["edge_id"]]) for item in assets)
    anchor_factor = max(factors.values())

    k = estimate_scale_k(
        fleet=fleet,
        asset_factor=anchor_factor,
        load_exponent=exponent,
        standard_axle_t=standard_axle_t,
        target_health_loss=target,
        passes_per_asset=anchor_passes,
        speed_factor=speed_boost,
    )

    def pass_damage(weight_t: float, factor: float) -> float:
        unit = (
            esal_ratio(weight_t, standard_axle_t=standard_axle_t, load_exponent=exponent)
            * speed_boost
            * factor
        )
        return min(k * unit, 100.0)

    # 车队平均单次通过的单位损伤（按锚点资产系数算，再按系数比例缩放）。
    # 注意不能用"平均车重"代入四次方：损伤对载重是凸的，
    # 平均值会严重低估卡车贡献（(40/8.16)^4 = 577 vs 平均车重的 4 次方）。
    mean_unit_at_anchor = mean_unit_damage(
        fleet=fleet,
        asset_factor=anchor_factor,
        load_exponent=exponent,
        standard_axle_t=standard_axle_t,
        speed_factor=speed_boost,
    )

    def fleet_pass_damage(factor: float) -> float:
        """车队平均单次通过造成的伤害（百分点），指定资产系数。"""
        return min(k * mean_unit_at_anchor * factor / anchor_factor, 100.0)

    heaviest = max(fleet.values(), key=lambda spec: float(spec["weight_t"]))
    lightest = min(fleet.values(), key=lambda spec: float(spec["weight_t"]))

    projections = tuple(
        AssetProjection(
            asset_id=str(item["asset_id"]),
            edge_id=str(item["edge_id"]),
            asset_type=str(item["asset_type"]),
            passes=int(passes[item["edge_id"]]),
            expected_loss=fleet_pass_damage(factors[str(item["asset_type"])])
            * int(passes[item["edge_id"]]),
        )
        for item in assets
    )

    return CalibrationReport(
        scale_k=k,
        configured_k=config.as_float("scale.truck_scale_k"),
        target_health_loss=target,
        anchor_passes=anchor_passes,
        anchor_factor=anchor_factor,
        speed_factor=speed_boost,
        fleet_mean_pass_damage=fleet_pass_damage(anchor_factor),
        heavy_truck_pass_damage=pass_damage(float(heaviest["weight_t"]), anchor_factor),
        car_pass_damage=pass_damage(float(lightest["weight_t"]), anchor_factor),
        tolerance=tolerance,
        projections=projections,
    )
