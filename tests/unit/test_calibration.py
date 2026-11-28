"""伤害系数校准的数学自洽性测试（P1 接实际过边数后启用端到端版本）。"""

from __future__ import annotations

import pytest

from roadpms.common.config import load_config
from roadpms.scenario.assets import plan_assets
from roadpms.scenario.calibration import (
    calibrate,
    estimate_scale_k,
    fleet_mix,
    mean_unit_damage,
)
from roadpms.scenario.demand import plan_demand
from roadpms.scenario.network_builder import plan_network

MODEL = load_config("config/damage_model.yaml")
BUNDLE = load_config("config/scenario.yaml", "config/damage_model.yaml")
PLAN = plan_network(BUNDLE)
DEMAND = plan_demand(BUNDLE, PLAN)
ASSETS = plan_assets(BUNDLE, PLAN)
REPORT = calibrate(BUNDLE, DEMAND, ASSETS)


def test_fleet_shares_sum_to_one() -> None:
    shares = fleet_mix(MODEL.require("fleet"))
    assert sum(shares.values()) == pytest.approx(1.0)


def test_fleet_shares_must_sum_to_one() -> None:
    with pytest.raises(ValueError):
        fleet_mix({"a": {"share": 0.6, "weight_t": 1.6}})


def test_mean_unit_damage_is_between_light_and_heavy() -> None:
    fleet = MODEL.require("fleet")
    unit = mean_unit_damage(
        fleet=fleet,
        asset_factor=1.6,
        load_exponent=MODEL.as_float("model.load_exponent"),
        standard_axle_t=MODEL.as_float("model.standard_axle_t"),
    )
    # 平均值必须落在小汽车与重卡的单次损伤之间
    car = (1.6 / 8.16) ** 4 * 1.6
    heavy = (40.0 / 8.16) ** 4 * 1.6
    assert car < unit < heavy


def test_estimate_scale_k_is_inverse_of_passes() -> None:
    fleet = MODEL.require("fleet")
    kwargs = dict(
        fleet=fleet,
        asset_factor=1.6,
        load_exponent=MODEL.as_float("model.load_exponent"),
        standard_axle_t=MODEL.as_float("model.standard_axle_t"),
    )
    k_500 = estimate_scale_k(target_health_loss=100.0, passes_per_asset=500, **kwargs)
    k_1000 = estimate_scale_k(target_health_loss=100.0, passes_per_asset=1000, **kwargs)
    assert k_500 == pytest.approx(2 * k_1000)


def test_estimate_scale_k_rejects_zero_passes() -> None:
    with pytest.raises(ValueError):
        estimate_scale_k(
            fleet=MODEL.require("fleet"),
            asset_factor=1.0,
            load_exponent=4.0,
            standard_axle_t=8.16,
            passes_per_asset=0,
        )


# ---------------------------------------------------------------------------
# 端到端：反解值必须与配置一致，且窗口内"坏得刚好"
# ---------------------------------------------------------------------------
def test_configured_k_matches_reverse_engineered_k() -> None:
    """配置里的 k 必须与按真实需求反解的值一致（漂移门禁）。

    改了车队构成、需求或 target_health_loss 却忘了重跑校准，会静默让
    场景"什么都不坏"或"开局全坏"——这正是四臂实验最容易失效的地方。
    """
    assert REPORT.within_tolerance, (
        f"配置 k={REPORT.configured_k:.6f} 与反解 k={REPORT.scale_k:.6f} "
        f"偏差 {REPORT.drift * 100:.1f}% 超过容差 {REPORT.tolerance * 100:.0f}%"
    )


def test_anchor_is_the_busiest_asset_edge() -> None:
    passes = DEMAND.passes_per_edge()
    assert REPORT.anchor_passes == max(passes[item["edge_id"]] for item in ASSETS)


def test_anchor_asset_fails_once_or_twice() -> None:
    """锚点资产在窗口内失效 1–2 次：少了没有信号，多了没有区分度。"""
    assert 1.0 <= REPORT.max_failures <= 2.0


def test_most_assets_fail_so_uptime_has_signal() -> None:
    """至少一半资产会失效，否则 A0（零养护）与 A1（反应式）看不出差别。"""
    assert REPORT.failing_assets >= len(ASSETS) / 2


def test_low_traffic_assets_survive_the_window() -> None:
    """低流量资产不失效——流量异质必须转化成失效异质，否则 traffic 权重无意义。"""
    assert REPORT.min_failures < 1.0
    assert REPORT.min_failures < REPORT.max_failures


def test_heavy_truck_damage_dominates_fleet_average() -> None:
    """重卡单次伤害至少是车队平均的 20 倍（四次方法则的必然结果）。"""
    assert REPORT.heavy_truck_pass_damage > 20 * REPORT.fleet_mean_pass_damage


def test_car_damage_is_negligible() -> None:
    """小汽车对桥面的单次伤害应小于 0.01 点，否则模型失去物理意义。"""
    assert REPORT.car_pass_damage < 0.01


def test_calibration_scales_inversely_with_target() -> None:
    """目标损失翻倍 → k 翻倍（反解是线性的）。"""
    fleet = BUNDLE.require("fleet")
    kwargs = dict(
        fleet=fleet,
        asset_factor=REPORT.anchor_factor,
        load_exponent=BUNDLE.as_float("model.load_exponent"),
        standard_axle_t=BUNDLE.as_float("model.standard_axle_t"),
        passes_per_asset=REPORT.anchor_passes,
        speed_factor=REPORT.speed_factor,
    )
    assert estimate_scale_k(target_health_loss=160, **kwargs) == pytest.approx(
        2 * estimate_scale_k(target_health_loss=80, **kwargs)
    )
