"""运行时目录：全部可通过环境变量覆盖。

- CUA_TMP_DIR       临时文件/截图目录     默认 系统临时目录下的 cua（$TMPDIR/cua）
- CUA_RUNS_DIR      每次运行元数据 json   默认 <repo>/runs
- CUA_MESSAGES_DIR  收到的消息事件记录    默认 <repo>/messages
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


def tmp_dir():
    return _dir("CUA_TMP_DIR", Path(tempfile.gettempdir()) / "cua")


def runs_dir():
    return _dir("CUA_RUNS_DIR", ROOT / "runs")


def messages_dir():
    return _dir("CUA_MESSAGES_DIR", ROOT / "messages")


def safe_chat_name(chatname):
    s = str(chatname or "unknown")
    s = re.sub(r"[^A-Za-z0-9_.@-]", "_", s)
    return s[:160] or "unknown"


def messages_paths(chatname=None):
    base = messages_dir()
    if chatname is None:
        return base / "events.jsonl", None
    chat_dir = base / "chats"
    chat_dir.mkdir(parents=True, exist_ok=True)
    return base / "events.jsonl", chat_dir / f"{safe_chat_name(chatname)}.jsonl"
