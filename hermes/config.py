"""Hermes 群机器人 HTTP API 配置。

优先级：环境变量 > 配置文件 > 默认值
- HERMES_BASE_URL   例如 http://192.168.1.20:8787
- HERMES_TOKEN      Bearer token
- HERMES_TIMEOUT    单次请求超时秒数，默认 60
- HERMES_SESSION_ID 默认会话 id（可选，不传则每次新会话）
- HERMES_CONFIG     配置文件路径，默认 ~/.config/cua/hermes.json
"""
import json
import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG_PATH = Path("~/.config/cua/hermes.json")
DEFAULT_TIMEOUT = 60.0


@dataclass
class HermesConfig:
    base_url: str = ""
    token: str = ""
    timeout: float = DEFAULT_TIMEOUT
    session_id: str = ""


def _read_file(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as e:
        raise ValueError(f"配置文件读取失败 {path}: {e}")
    return data if isinstance(data, dict) else {}


def load_config():
    path = Path(os.path.expanduser(os.environ.get("HERMES_CONFIG") or DEFAULT_CONFIG_PATH))
    cfg = _read_file(path)

    base_url = (os.environ.get("HERMES_BASE_URL") or cfg.get("base_url") or "").strip().rstrip("/")
    token = (os.environ.get("HERMES_TOKEN") or cfg.get("token") or "").strip()
    raw_timeout = os.environ.get("HERMES_TIMEOUT") or cfg.get("timeout") or DEFAULT_TIMEOUT
    try:
        timeout = float(raw_timeout)
    except (TypeError, ValueError):
        raise ValueError(f"HERMES_TIMEOUT 非法: {raw_timeout!r}")
    if timeout <= 0:
        raise ValueError(f"HERMES_TIMEOUT 必须 > 0: {timeout}")
    session_id = (os.environ.get("HERMES_SESSION_ID") or cfg.get("session_id") or "").strip()

    return HermesConfig(base_url=base_url, token=token, timeout=timeout, session_id=session_id)
