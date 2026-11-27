"""KPI 的纯函数部分（SQL 侧公式见 database/sql/kpi.sql，两者必须一致）。

定义（ADR-0001）：
    network_uptime(t) = 1 − Σclosed_lanes(t) / Σlanes
    uptime%           = ∫uptime dt / ∫dt        ← time_weighted_mean
    health_variance   = E[h²] − E[h]²           ← 总体方差（ddof=0）
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence


def time_weighted_mean(
    samples: Sequence[Mapping[str, float]], *, key: str = "network_uptime", step_key: str = "step"
) -> float:
    """按 step 间隔加权平均；用于把瞬时可用率积分成区间可用率。"""
    if len(samples) < 2:
        return float(samples[0][key]) if samples else 0.0

    total_weight = 0.0
    accumulated = 0.0
    for prev, cur in zip(samples, samples[1:]):
        dt = float(cur[step_key]) - float(prev[step_key])
        if dt <= 0:
            continue
        accumulated += float(prev[key]) * dt
        total_weight += dt
    return accumulated / total_weight if total_weight else float(samples[-1][key])


def uptime_percent(samples: Sequence[Mapping[str, float]]) -> float:
    return 100.0 * time_weighted_mean(samples)


def health_variance(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    mean = sum(values) / len(values)
    return sum((v - mean) ** 2 for v in values) / len(values)
