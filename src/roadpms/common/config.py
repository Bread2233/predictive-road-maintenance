"""配置加载：YAML → 支持点号访问的只读树。

约定（见 AGENTS.md 不变量）：
    数值只在 config/*.yaml 定义，代码与文档只引用键名，不复制数值。
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = PROJECT_ROOT / "config"


class ConfigError(ValueError):
    """配置缺失或格式不合法。"""


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(value, Mapping) and isinstance(current, Mapping):
            merged[key] = _deep_merge(current, value)
        else:
            merged[key] = value
    return merged


class Config(Mapping[str, Any]):
    """不可变配置视图；``cfg.get("simulation.duration_s")`` 走点号路径。"""

    def __init__(self, data: Mapping[str, Any], *, source: Path | None = None) -> None:
        self._data: dict[str, Any] = copy.deepcopy(dict(data))
        self.source = source

    # -- Mapping 协议 -------------------------------------------------------
    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    # -- 点号访问 ----------------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:  # type: ignore[override]
        node: Any = self._data
        for part in dotted.split("."):
            if isinstance(node, Mapping) and part in node:
                node = node[part]
            else:
                return default
        return node

    def require(self, dotted: str) -> Any:
        sentinel = object()
        value = self.get(dotted, sentinel)
        if value is sentinel:
            where = f"（来源 {self.source}）" if self.source else ""
            raise ConfigError(f"缺少配置项：{dotted}{where}")
        return value

    def as_float(self, dotted: str) -> float:
        try:
            return float(self.require(dotted))
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"配置项 {dotted} 不是数值：{self.get(dotted)!r}") from exc

    def as_int(self, dotted: str) -> int:
        return int(self.as_float(dotted))

    # -- 组合 --------------------------------------------------------------
    def merge(self, override: Mapping[str, Any]) -> "Config":
        return Config(_deep_merge(self._data, override), source=self.source)

    def to_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)

    def compact_hash(self) -> str:
        """用于 manifest / 结果溯源：同一份配置永远得到同一个短哈希。"""
        payload = json.dumps(self._data, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def __repr__(self) -> str:  # pragma: no cover - 调试友好
        return f"Config(keys={len(self._data)}, source={self.source})"


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"配置文件不存在：{path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, Mapping):
        raise ConfigError(f"配置文件顶层必须是映射：{path}")
    return dict(raw)


def load_config(
    *paths: str | Path,
    overrides: Mapping[str, Any] | None = None,
) -> Config:
    """按顺序叠加多个 YAML（后者覆盖前者），再套用 ``overrides``。"""
    data: dict[str, Any] = {}
    last_source: Path | None = None
    for item in paths:
        path = Path(item)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        data = _deep_merge(data, _read_yaml(path))
        last_source = path
    if overrides:
        data = _deep_merge(data, overrides)
    return Config(data, source=last_source)


def load_strategy(name: str) -> Config:
    """读取 config/strategies/<name>.yaml。"""
    path = CONFIG_DIR / "strategies" / f"{name}.yaml"
    if not path.exists():
        available = sorted(p.stem for p in path.parent.glob("*.yaml"))
        raise ConfigError(f"未知策略 {name!r}，可用：{', '.join(available) or '（无）'}")
    return Config(_read_yaml(path), source=path)


def resolve_path(value: str | Path) -> Path:
    """展开 ~ 与环境变量；相对路径一律相对项目根目录。"""
    text = os.path.expandvars(os.path.expanduser(str(value)))
    path = Path(text)
    return path if path.is_absolute() else PROJECT_ROOT / path
