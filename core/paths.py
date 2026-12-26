"""运行时目录：全部可通过环境变量覆盖。

- CUA_TMP_DIR       临时文件/截图目录（必有；默认系统临时目录下的 cua）
- CUA_RUNS_DIR      运行元数据 json（可选；未设置则不落盘）
- CUA_MESSAGES_DIR  监听事件/消息记录（可选；未设置则不落盘）
"""
import os
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _dir(env_name, default):
    raw = os.environ.get(env_name)
    p = Path(os.path.expanduser(raw)) if raw else default
    p.mkdir(parents=True, exist_ok=True)
    return p


def _opt_dir(env_name):
    """可选目录：环境变量未设置（或为空）时返回 None，调用方不落盘。"""
    raw = (os.environ.get(env_name) or "").strip()
    if not raw:
        return None
    p = Path(os.path.expanduser(raw))
    p.mkdir(parents=True, exist_ok=True)
    return p


def tmp_dir():
    return _dir("CUA_TMP_DIR", Path(tempfile.gettempdir()) / "cua")


def runs_dir():
    return _opt_dir("CUA_RUNS_DIR")


def messages_dir():
    return _opt_dir("CUA_MESSAGES_DIR")


def safe_chat_name(chatname):
    s = str(chatname or "unknown")
    s = re.sub(r"[^A-Za-z0-9_.@-]", "_", s)
    return s[:160] or "unknown"


def messages_paths(chatname=None):
    base = messages_dir()
    if base is None:
        return None, None
    if chatname is None:
        return base / "events.jsonl", None
    chat_dir = base / "chats"
    chat_dir.mkdir(parents=True, exist_ok=True)
    return base / "events.jsonl", chat_dir / f"{safe_chat_name(chatname)}.jsonl"
