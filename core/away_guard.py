"""离场守卫：监听物理键鼠输入，一旦有人碰键鼠就锁屏、杀进程并退出。

判定用 CGEventSourceSecondsSinceLastEventType(.hidSystemState, any) 的物理输入
空闲秒数，并与「最近一次 cua-driver 调用结束时间」（core.driver.call 写入
$CUA_TMP_DIR/self_action.ts）比对：若空闲秒数明显小于距上次自身动作的时间，
说明期间有人动了键鼠（cua-driver 自己的合成点击也会让计数归零，所以不能只看归零）。
触发后整条链路在本进程内一次跑完：锁屏 -> 写 away.flag -> 杀进程 -> 打印 fired -> 退出，
不经过 agent。一次性：触发一次即退出，不会重新 arm。

用法:
  python3 -m core.away_guard [--interval 0.5] [--dry-run]
      [--kill-pid PID] [--kill-pidfile PATH] [--kill-match PATTERN] [--flag-file PATH]
"""
import argparse
import ctypes
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import driver, paths  # noqa: E402

_CG = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
_CG.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
_CG.CGEventSourceSecondsSinceLastEventType.argtypes = [ctypes.c_int32, ctypes.c_uint32]

_HID_SYSTEM_STATE = 1
_ANY_INPUT_EVENT = 0xFFFFFFFF

_MENU_CANDIDATES = (["Apple", "锁定屏幕"], ["Apple", "Lock Screen"])


def hid_idle():
    """距上一次物理（HID）键鼠输入的秒数；合成事件不计入。"""
    return float(_CG.CGEventSourceSecondsSinceLastEventType(_HID_SYSTEM_STATE, _ANY_INPUT_EVENT))


def flag_path():
    return paths.tmp_dir() / "away.flag"


_AWAY_TOL = 0.3


def self_action_ts():
    """最近一次 cua-driver 调用结束时间（core.driver.call 写入）；没有则 0。"""
    try:
        return float((paths.tmp_dir() / "self_action.ts").read_text().strip())
    except Exception:
        return 0.0


def check_away(min_idle=1.0, flag=None, tol=_AWAY_TOL):
    """发送前复核：有离场标记，或自身动作之后有人动过键鼠 -> 不允许发送。"""
    p = Path(flag) if flag else flag_path()
    idle = hid_idle()
    if p.exists():
        return {"ok": False, "reason": "away_flag", "flag": str(p), "idle": round(idle, 3)}
    sts = self_action_ts()
    if sts:
        since_self = time.time() - sts
        if since_self - idle > tol:
            return {"ok": False, "reason": "recent_input", "idle": round(idle, 3),
                    "since_self": round(since_self, 3)}
        return {"ok": True, "idle": round(idle, 3), "since_self": round(since_self, 3)}
    if idle < min_idle:
        return {"ok": False, "reason": "recent_input", "idle": round(idle, 3)}
    return {"ok": True, "idle": round(idle, 3)}


def screen_locked():
    try:
        out = subprocess.run(["ioreg", "-n", "Root", "-d1"],
                             capture_output=True, text=True, timeout=3).stdout
        return 'CGSSessionScreenIsLocked"=Yes' in out
    except Exception:
        return False


def _main_window(pid):
    try:
        wins = driver.list_windows(pid=pid)
    except Exception:
        return None
    cands = [w for w in wins
             if w.get("is_on_screen") and (w.get("layer") or 0) == 0
             and ((w.get("bounds") or {}).get("width") or 0) > 0]
    if not cands:
        return None
    cands.sort(key=lambda w: w["bounds"]["width"] * w["bounds"]["height"], reverse=True)
    return cands[0]


def resolve_lock_target():
    """返回 (pid, window_id)：借一个有普通窗口的 App 的菜单栏调 Apple 菜单。"""
    app = driver.active_app()
    if app and app.get("pid"):
        w = _main_window(app["pid"])
        if w:
            return app["pid"], w["window_id"]
    try:
        apps = (driver.call("list_apps", {}) or {}).get("apps", [])
    except Exception:
        apps = []
    for a in apps:
        pid = a.get("pid")
        if not a.get("running") or not pid:
            continue
        w = _main_window(pid)
        if w:
            return pid, w["window_id"]
    return None


def detect_menu_label(target=None):
    """探测系统语言的「锁定屏幕」菜单项标签（探测不点任何项）。"""
    tgt = target or resolve_lock_target()
    if not tgt:
        return None
    try:
        res = driver.call("invoke_menu", {"pid": tgt[0], "window_id": tgt[1],
                                          "path": ["Apple", "__cua_away_guard_probe__"]})
        msg = json.dumps(res, ensure_ascii=False)
    except Exception as e:
        # cua-driver 对 refusal 以非零退出，driver.call 抛 DriverError，消息里带菜单项列表
        msg = str(e)
    for label in ("锁定屏幕", "Lock Screen"):
        if label in msg:
            return ["Apple", label]
    return None


def lock_screen(path=None, target=None):
    """通过 Apple 菜单「锁定屏幕」锁屏。返回 (ok, detail)。"""
    paths_try = [path] if path else []
    paths_try += [p for p in _MENU_CANDIDATES if p not in paths_try]
    tried = []
    cur_target = target
    for _ in range(2):
        tgt = cur_target or resolve_lock_target()
        cur_target = None  # 首轮失败（如目标窗口已关闭）后重新解析
        if not tgt:
            tried.append("no_window_target")
            continue
        pid, wid = tgt
        for p in paths_try:
            try:
                res = driver.call("invoke_menu", {"pid": pid, "window_id": wid, "path": p})
            except Exception as e:
                tried.append(f"{p[-1]}:error:{e}")
                continue
            if isinstance(res, dict) and res.get("status") == "refused":
                tried.append(f"{p[-1]}:refused")
                continue
            for _ in range(10):
                time.sleep(0.15)
                if screen_locked():
                    return True, {"pid": pid, "window_id": wid, "path": p}
            tried.append(f"{p[-1]}:not_locked")
    return False, tried


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                            capture_output=True, text=True, timeout=2).stdout.strip()
        if st.startswith("Z"):
            return False
    except Exception:
        pass
    return True


def _collect_kill_pids(args):
    pids = [int(p) for p in (args.kill_pid or [])]
    for pf in args.kill_pidfile or []:
        try:
            pids.append(int(Path(os.path.expanduser(pf)).read_text().strip()))
        except Exception:
            pass
    for pat in args.kill_match or []:
        try:
            out = subprocess.run(["pgrep", "-f", pat], capture_output=True,
                                 text=True, timeout=2).stdout
            pids.extend(int(s) for s in out.split() if s.isdigit())
        except Exception:
            pass
    me = os.getpid()
    return sorted({p for p in pids if p and p != me})


def _kill_pids(pids, grace=1.0):
    termed = []
    for p in pids:
        try:
            os.kill(p, signal.SIGTERM)
            termed.append(p)
        except ProcessLookupError:
            pass
        except Exception:
            pass
    deadline = time.time() + grace
    alive = {p for p in pids if _pid_alive(p)}
    while alive and time.time() < deadline:
        time.sleep(0.05)
        alive = {p for p in alive if _pid_alive(p)}
    killed = sorted(alive)
    for p in killed:
        try:
            os.kill(p, signal.SIGKILL)
        except Exception:
            pass
    return {"term": termed, "kill": killed}


def _fire(state, args):
    out = {"event": "fired", "ts": round(time.time(), 3), "idle": round(state["idle"], 3),
           "interval": args.interval, "dry_run": bool(args.dry_run)}
    if not args.dry_run:
        t0 = time.time()
        ok, detail = lock_screen(path=state.get("menu_path"), target=state.get("target"))
        out["lock"] = {"ok": ok, "detail": detail,
                       "ms": round((time.time() - t0) * 1000)}
        try:
            f = Path(args.flag_file) if args.flag_file else flag_path()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"ts": round(time.time(), 3)}))
        except Exception as e:
            out["flag_error"] = str(e)
        out["kill"] = _kill_pids(_collect_kill_pids(args))
    print(json.dumps(out, ensure_ascii=False), flush=True)
    return out


def main():
    ap = argparse.ArgumentParser(description="离场守卫：物理键鼠输入一旦发生，锁屏并退出")
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--dry-run", action="store_true", help="只检测并打印 fired，不锁屏/不杀进程/不写标记")
    ap.add_argument("--kill-pid", type=int, action="append", default=[])
    ap.add_argument("--kill-pidfile", action="append", default=[])
    ap.add_argument("--kill-match", action="append", default=[])
    ap.add_argument("--flag-file", default=None)
    args = ap.parse_args()

    # 新一轮 arm：清掉上一次触发留下的 away.flag（标记只属于上一轮，这里由脚本自己清理）
    flag_file = Path(args.flag_file) if args.flag_file else flag_path()
    try:
        flag_file.unlink()
    except FileNotFoundError:
        pass
    except Exception:
        pass

    target = None
    menu_path = None
    if not args.dry_run:
        target = resolve_lock_target()
        menu_path = detect_menu_label(target)
    print(f"away armed interval={args.interval}s "
          f"target={target or 'none'} menu={(menu_path or ['?'])[-1]}",
          file=sys.stderr, flush=True)

    arm_ts = time.time()
    last_self = max(self_action_ts(), arm_ts)
    while True:
        time.sleep(max(0.05, args.interval))
        now = time.time()
        cur_self = self_action_ts()
        if cur_self > last_self:
            last_self = cur_self
        idle = hid_idle()
        # 自身动作之后没人碰键鼠时 idle >= now - last_self；明显小于说明有他人输入
        if (now - last_self) - idle > _AWAY_TOL:
            _fire({"idle": idle, "target": target, "menu_path": menu_path}, args)
            return 0


if __name__ == "__main__":
    sys.exit(main())
