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


def _mark_self_action():
    """记录本进程最后一次 cua-driver 调用的结束时间（away_guard 用来区分自身合成输入与物理输入）。"""
    try:
        from core import paths
        (paths.tmp_dir() / "self_action.ts").write_text(str(time.time()))
    except Exception:
        pass


def call(tool, args=None, timeout=30):
    payload = dict(args or {})
    cmd = [_bin(), "call", tool, json.dumps(payload, ensure_ascii=False)]
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    finally:
        _mark_self_action()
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
    # cua-driver 0.86 (Rust) 没有独立的 hotkey 工具，用 press_key + modifiers 实现
    keys = [str(k).lower() for k in keys]
    args = {
        "pid": pid, "window_id": window_id, "key": keys[-1],
        "session": session, "delivery_mode": delivery_mode,
    }
    if len(keys) > 1:
        args["modifiers"] = keys[:-1]
    return call("press_key", args)


def type_text(pid, window_id, text, session, delivery_mode="foreground"):
    return call("type_text", {
        "pid": pid, "window_id": window_id, "text": text,
        "session": session, "delivery_mode": delivery_mode,
    })


def active_app():
    """当前正在前台操作的应用（list_apps 的 active 标记）。"""
    try:
        data = call("list_apps", {})
    except Exception:
        return None
    for a in data.get("apps", []):
        if a.get("active"):
            return {
                "name": a.get("name"),
                "bundle_id": a.get("bundle_id"),
                "pid": a.get("pid"),
            }
    return None


def is_wechat_app(app):
    if not app:
        return False
    name = (app.get("name") or "").lower()
    bid = (app.get("bundle_id") or "").lower()
    return ("xinwechat" in bid) or name in ("微信", "wechat")


def restore_app(previous, expected_current_pid=None):
    """把焦点切回脚本开始前用户正在操作的应用。

    expected_current_pid 给定时，仅当当前前台仍是该进程（通常是微信）才恢复，
    避免用户脚本运行期间自己切走后又把它抢回旧应用。
    """
    if not previous or not previous.get("pid"):
        return {"ok": False, "reason": "no_previous_app"}
    pid = previous.get("pid")
    cur = active_app()
    if cur and cur.get("pid") == pid:
        return {"ok": True, "skipped": "already_active"}
    if expected_current_pid is not None and cur and cur.get("pid") != expected_current_pid:
        return {"ok": False, "reason": "user_changed_app", "current": cur}
    wins = list_windows(pid=pid)
    cands = [w for w in wins if w.get("is_on_screen") and w.get("layer", 0) == 0
             and w.get("bounds", {}).get("width", 0) > 0]
    if cands:
        cands.sort(key=lambda w: w["bounds"]["width"] * w["bounds"]["height"], reverse=True)
        try:
            b = bring_to_front(pid, cands[0]["window_id"])
            eff = (b.get("exact_window_effect") or {})
            return {"ok": bool(eff.get("focused")), "via": "bring_to_front",
                    "window_id": cands[0]["window_id"]}
        except Exception as e:
            err = str(e)
    else:
        err = "no_window"
    # 没有可激活的普通窗口时退回 open -b
    try:
        bid = previous.get("bundle_id")
        if bid:
            subprocess.run(["open", "-b", bid], capture_output=True, timeout=10)
            return {"ok": True, "via": "open"}
    except Exception as e:
        err = f"{err}; {e}"
    return {"ok": False, "reason": err}
