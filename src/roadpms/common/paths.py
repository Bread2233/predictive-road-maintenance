"""路径解析。SUMO 位置一律经 :func:`sumo_home` 解析，禁止写死本机路径。"""

from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = PROJECT_ROOT / "config"
SRC_DIR = PROJECT_ROOT / "src"
DATA_DIR = PROJECT_ROOT / "data"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"
RUNS_DIR = OUTPUTS_DIR / "runs"
DOCS_DIR = PROJECT_ROOT / "docs"
SQL_DIR = Path(__file__).resolve().parent.parent / "database" / "sql"


def project_root() -> Path:
    return PROJECT_ROOT


def ensure_dir(path: str | Path) -> Path:
    resolved = Path(path)
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def sumo_home() -> Path:
    """优先 ``SUMO_HOME``，否则由 PATH 上的 ``sumo`` 反推安装根目录。"""
    env = os.environ.get("SUMO_HOME")
    if env:
        return Path(env)
    exe = shutil.which("sumo")
    if exe:
        return Path(exe).resolve().parent.parent
    raise RuntimeError(
        "找不到 SUMO：请设置环境变量 SUMO_HOME，或把 SUMO 的 bin 目录加入 PATH。"
    )


def sumo_binary(gui: bool = False) -> Path:
    name = "sumo-gui.exe" if gui and os.name == "nt" else ("sumo-gui" if gui else "sumo")
    candidate = sumo_home() / "bin" / name
    if candidate.exists():
        return candidate
    found = shutil.which(name)
    if found:
        return Path(found)
    raise FileNotFoundError(f"SUMO 可执行文件不存在：{candidate}")


def sumo_tool(name: str) -> Path:
    """定位 SUMO 工具（netconvert / duarouter / sumo ...）。"""
    suffix = ".exe" if os.name == "nt" else ""
    candidate = sumo_home() / "bin" / f"{name}{suffix}"
    if candidate.exists():
        return candidate
    found = shutil.which(name)
    if found:
        return Path(found)
    raise FileNotFoundError(f"找不到 SUMO 工具：{name}（{candidate}）")


def ensure_sumo_tools_on_path() -> Path:
    """把 ``$SUMO_HOME/tools`` 放入 ``sys.path``，以便 import traci / sumolib。"""
    tools = sumo_home() / "tools"
    if not tools.exists():
        raise FileNotFoundError(f"SUMO tools 目录不存在：{tools}")
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    return tools


def new_run_id(strategy: str = "run") -> str:
    return f"{datetime.now():%Y%m%d_%H%M%S}_{strategy}"


def run_dir(run_id: str) -> Path:
    return RUNS_DIR / run_id
