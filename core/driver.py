"""Thin wrapper around the local cua-driver CLI (stdlib only)."""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class DriverError(RuntimeError):
    def __init__(self, message, payload=None):
        super().__init__(message)
        self.payload = payload


def _bin():
    return shutil.which("cua-driver") or os.path.expanduser("~/.local/bin/cua-driver")


def call(tool, args=None, timeout=30):
    payload = dict(args or {})
    cmd = [_bin(), "call", tool, json.dumps(payload, ensure_ascii=False)]
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    elapsed_ms = round((time.time() - t0) * 1000)
    if p.returncode != 0:
        raise DriverError(f"{tool} exit {p.returncode}: {p.stderr.strip() or p.stdout.strip()}")
    out = p.stdout.strip()
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        data = {"raw": out}
    if isinstance(data, dict) and data.get("code") and data.get("error"):
        raise DriverError(f"{tool} refused: {data.get('code')} {data.get('hint','')}", data)
    if isinstance(data, dict):
        data.setdefault("_elapsed_ms", elapsed_ms)
    return data


def list_windows(pid=None, app=None):
    args = {}
    if pid is not None:
        args["pid"] = pid
    elif app:
        args["app"] = app
    data = call("list_windows", args)
    return data.get("windows", [])


def bring_to_front(pid, window_id):
    return call("bring_to_front", {"pid": pid, "window_id": window_id})


def get_window_state(pid, window_id, session, extra=None):
    args = {"pid": pid, "window_id": window_id, "session": session}
    if extra:
        args.update(extra)
    return call("get_window_state", args)


def click(pid, window_id, x, y, session, delivery_mode="background", count=1):
    return call("click", {
        "pid": pid, "window_id": window_id, "x": x, "y": y,
        "session": session, "delivery_mode": delivery_mode, "count": count,
    })


def press_key(pid, window_id, key, session, delivery_mode="foreground"):
    return call("press_key", {
        "pid": pid, "window_id": window_id, "key": key,
        "session": session, "delivery_mode": delivery_mode,
    })


def hotkey(pid, window_id, keys, session, delivery_mode="foreground"):
    return call("hotkey", {
        "pid": pid, "window_id": window_id, "keys": keys,
        "session": session, "delivery_mode": delivery_mode,
    })


def type_text(pid, window_id, text, session, delivery_mode="foreground"):
    return call("type_text", {
        "pid": pid, "window_id": window_id, "text": text,
        "session": session, "delivery_mode": delivery_mode,
    })
