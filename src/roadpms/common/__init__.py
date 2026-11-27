"""跨模块基础设施：配置、路径、日志、枚举。此处不放任何业务规则。"""

from roadpms.common.config import Config, ConfigError, load_config, load_strategy, resolve_path
from roadpms.common.logging import get_logger
from roadpms.common.paths import ensure_dir, project_root, run_dir, sumo_binary, sumo_home
from roadpms.common.types import (
    Action,
    AssetType,
    CostType,
    HealthStatus,
    Passage,
    Treatment,
)

__all__ = [
    "Action",
    "AssetType",
    "Config",
    "ConfigError",
    "CostType",
    "HealthStatus",
    "Passage",
    "Treatment",
    "ensure_dir",
    "get_logger",
    "load_config",
    "load_strategy",
    "project_root",
    "resolve_path",
    "run_dir",
    "sumo_binary",
    "sumo_home",
]
