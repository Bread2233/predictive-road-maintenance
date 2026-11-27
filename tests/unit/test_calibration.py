"""伤害系数校准的数学自洽性测试（P1 接实际过边数后启用端到端版本）。"""

from __future__ import annotations

import pytest

from roadpms.common.config import load_config
from roadpms.scenario.calibration import estimate_scale_k, fleet_mix, mean_unit_damage

MODEL = load_config("config/damage_model.yaml")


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
