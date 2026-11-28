"""损伤模型与失效分级的纯函数测试。

这里断言的是"形状"（量级关系、单调性、边界），不是具体数值——
具体数值由 P1c 反解（``roadpms-calibrate``），一致性由 ``test_calibration.py`` 兜底。
"""

from __future__ import annotations

import pytest

from roadpms.common.config import load_config
from roadpms.simulation.actuator import plan_actions
from roadpms.simulation.damage import damage_delta, speed_factor, unit_damage

MODEL = load_config("config/damage_model.yaml")
ACTUATOR = load_config("config/maintenance.yaml").require("failure_actuator")


def _params() -> dict:
    return dict(
        standard_axle_t=MODEL.as_float("model.standard_axle_t"),
        load_exponent=MODEL.as_float("model.load_exponent"),
        speed_ref_ms=MODEL.as_float("model.speed_ref_ms"),
        speed_alpha=MODEL.as_float("model.speed_alpha"),
        speed_cap_ratio=MODEL.as_float("model.speed_cap_ratio"),
        asset_factors=dict(MODEL.require("asset_factor")),
    )


def _damage(weight_t: float, asset_type: str = "road", speed_ms: float = 25.0) -> float:
    return damage_delta(
        weight_t, speed_ms, asset_type, scale_k=MODEL.as_float("scale.truck_scale_k"), **_params()
    )


def test_truck_damage_is_orders_of_magnitude_worse_than_car() -> None:
    car = _damage(1.6)
    truck = _damage(26.0)
    assert truck > 0 and car > 0
    # 四次方法则：(26/1.6)^4 ≈ 7e4，至少应达到 1e4 量级
    assert truck / car > 1e4


def test_damage_is_monotonic_in_weight() -> None:
    weights = [1.6, 3.5, 26.0, 40.0]
    damages = [_damage(w) for w in weights]
    assert damages == sorted(damages)
    assert len(set(damages)) == len(damages)


def test_asset_vulnerability_ordering() -> None:
    road, tunnel, bridge = _damage(26.0, "road"), _damage(26.0, "tunnel"), _damage(26.0, "bridge")
    assert road < tunnel < bridge


def test_damage_never_exceeds_full_health() -> None:
    huge = damage_delta(
        200.0, 40.0, "bridge", scale_k=1.0, **_params()
    )
    assert huge == pytest.approx(100.0)


def test_speed_factor_saturates() -> None:
    cap = MODEL.as_float("model.speed_cap_ratio")
    fast = speed_factor(
        80.0,
        ref_speed_ms=MODEL.as_float("model.speed_ref_ms"),
        alpha=MODEL.as_float("model.speed_alpha"),
        cap_ratio=cap,
    )
    assert fast == pytest.approx(cap)
    assert speed_factor(0.0, ref_speed_ms=27.8, alpha=0.15, cap_ratio=1.5) == 1.0


def test_unit_damage_matches_delta_at_scale_one() -> None:
    unit = unit_damage(26.0, 25.0, "bridge", **_params())
    assert damage_delta(26.0, 25.0, "bridge", scale_k=1.0, **_params()) == pytest.approx(
        min(unit, 100.0)
    )


def test_truck_damage_within_calibrated_band() -> None:
    """单次重卡过桥伤害落在 5–25 个百分点（P1c 校准后的回归门禁）。

    为什么不是最初的「0.1–3」：这两个条件在数学上无法同时满足。
    最忙资产边 445 次过边，若单次重卡只伤 3 点，则
        k = 3 / (577.5 × 1.15 × 1.6) ≈ 0.0028
    全窗口累计只有 445 × 0.0028 × 32.6 ≈ 41 点 → 没有任何资产会失效，
    四臂曲线重合，对比实验失去意义。

    下限 5  = 窗口内至少能失效（100 点 / 445 次）；
    上限 25 = 一次重卡不超过一次 patch 的修复量（25 点），否则修复没有意义。
    推导与取舍见 docs/adr/0011-calibration.md。
    """
    assert 5.0 <= _damage(40.0, "bridge") <= 25.0


def test_actuator_bands() -> None:
    assert plan_actions(edge_id="I_0", health=90, lanes=3, actuator_cfg=ACTUATOR).status == "ok"
    assert plan_actions(edge_id="I_0", health=40, lanes=3, actuator_cfg=ACTUATOR).status == "degraded"
    assert (
        plan_actions(edge_id="I_0", health=20, lanes=3, actuator_cfg=ACTUATOR).status
        == "restricted"
    )
    failed = plan_actions(edge_id="I_0", health=0, lanes=3, actuator_cfg=ACTUATOR)
    assert failed.status == "failed"
    assert failed.speed_limit_ms == pytest.approx(10 / 3.6)


def test_failed_edge_never_fully_blocks_itself() -> None:
    """封道后必须留至少一条车道，否则车辆会被困在边上（见 ADR-0005）。"""
    plan = plan_actions(edge_id="I_0", health=0, lanes=1, actuator_cfg=ACTUATOR)
    assert plan.lanes_closed == 0
