"""一次运行的 DB 初始化（P2）：元数据 + 静态登记 + 参数镜像。

为什么单独成模块：runner 只负责"推进仿真"，建库 / 灌参数 / 登记资产是纯 DB 操作，
可以脱离 SUMO 单测（CI 里能跑），也避免 runner 里塞满 INSERT。

不变量：Python 只写"事实"和"静态登记"，不写 ``edge_health.health``
（健康度只能由 ``passage_event`` 触发器扣减，见 repo 模块 docstring）。
"""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from roadpms.common.config import Config
from roadpms.database import repo
from roadpms.scenario.assets import plan_assets
from roadpms.scenario.network_builder import NetworkPlan, plan_network


def plan_edge_rows(config: Config, plan: NetworkPlan | None = None) -> list[dict[str, Any]]:
    """主环线 25 条边 → edge_health 静态字段。

    只登记主环线（``I_*``）：题目口径的 25 段 / 50 km 指它；
    辅路与联络线不参与健康度与可用率。
    """
    plan = plan or plan_network(config)
    return [
        {"edge_id": edge_id, "lanes": plan.lanes, "length_m": plan.segment_length_m}
        for edge_id in plan.edges
    ]


def plan_params(config: Config) -> dict[str, float]:
    """把 config 里的阈值/权重镜像进 sim_param（触发器与视图读这里）。"""
    actuator = config.require("failure_actuator")
    weights = config.require("scheduler.weights")
    return {
        "health_degraded_band": float(actuator["degraded"]["max_health"]),
        "health_restricted_band": float(actuator["restricted"]["max_health"]),
        "health_failed_band": float(actuator["failed"]["max_health"]),
        "weight_health": float(weights["health"]),
        "weight_traffic": float(weights["traffic"]),
        "weight_criticality": float(weights["criticality"]),
        "weight_detour": float(weights["detour"]),
        "detour_norm_km": config.as_float("scheduler.detour_norm_km"),
        "forecast_horizon_steps": config.as_int("scheduler.forecast_horizon_steps"),
        # LCCA 参数也镜像进 DB：报告与对比只读 DB 就能复算 $/(km·年)，
        # 不必再把 config 传进 analytics（ADR-0017）。
        "discount_rate": config.as_float("cost_model.discount_rate"),
        "analysis_years": config.as_float("cost_model.analysis_years"),
    }


def _git_commit() -> str | None:
    """当前提交（可复现性用）；不在 git 仓库里就返回 None，不阻断运行。"""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def bootstrap_run(
    con,
    config: Config,
    *,
    run_id: str,
    scenario: str,
    strategy: str,
    seed: int | None,
    sumo_version: str | None = None,
) -> None:
    """登记 sim_run + 参数 + 处治目录 + 边 + 资产。幂等性由调用方保证（run_id 唯一）。"""
    plan = plan_network(config)
    assets = plan_assets(config, plan)
    params = plan_params(config)
    params["budget_per_window"] = config.as_float("budget.per_window")
    params["budget_multiplier"] = float(config.get("policy.budget_multiplier", 1.0))
    # 资源梯度（P7b）：把实际产能与缩放系数也镜像进 DB，
    # 否则 report/compare 只能靠 run_id 猜这一跑用的是几支施工队。
    params["budget_max_orders"] = float(config.as_int("budget.max_orders_per_window"))
    params["resource_scale"] = float(config.get("budget.resource_scale", 1.0))

    repo.start_run(
        con,
        run_id=run_id,
        scenario=scenario,
        strategy=strategy,
        seed=seed,
        step_length_s=config.as_float("simulation.step_length_s"),
        config_hash=config.compact_hash(),
        params=params,
        sumo_version=sumo_version,
        git_commit=_git_commit(),
    )
    repo.seed_params(con, params)
    repo.seed_treatments(con, config.require("treatments"))
    repo.seed_edges(con, plan_edge_rows(config, plan))
    repo.seed_assets(con, assets)


def sumocfg_path(config: Config) -> Path:
    from roadpms.common.config import resolve_path

    return resolve_path(config.require("output.network_dir")) / "scenario.sumocfg"


def run_notes(
    config: Config,
    *,
    passages: int,
    failures: int,
    stats: Mapping[str, Any] | None = None,
) -> Mapping[str, Any]:
    """写进 ``sim_run.notes`` 的一页摘要（JSON 可序列化）。"""
    notes: dict[str, Any] = {
        "passages": passages,
        "failures": failures,
        "strategy": str(
            config.get("policy.name") or config.get("policy.strategy") or ""
        ),
        "trigger": str(config.get("policy.trigger", "")),
        "selection": str(config.get("policy.selection", "")),
    }
    notes.update(dict(stats or {}))
    return notes
