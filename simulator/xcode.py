"""Xcode 当前 workspace 的运行控制（cua-driver invoke_menu，不依赖 AppleScript）。

- find_xcode_window(): 找 Xcode 主窗口（优先含指定 workspace 名的窗口）
- status(): 解析 "Running <scheme> on <device>" / "Finished running ..." 与 scheme
- stop() / run(): invoke_menu Product > Stop / Run，并轮询状态确认

CLI：
  python3 -m simulator.xcode status [--workspace SmartSales.xcworkspace]
  python3 -m simulator.xcode run    [--timeout 180]
  python3 -m simulator.xcode stop   [--timeout 20]
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import driver  # noqa: E402

SESSION = "cua-xcode"


def find_xcode_window(workspace=None):
    wins = [w for w in driver.list_windows(app="Xcode")
            if w.get("layer", 0) == 0 and w.get("is_on_screen") and w.get("bounds", {}).get("width", 0) > 400]
    if not wins:
        raise RuntimeError("Xcode window not found")
    wins.sort(key=lambda w: w["bounds"]["width"] * w["bounds"]["height"], reverse=True)
    if workspace:
        for w in wins:
            d = driver.get_window_state(w["pid"], w["window_id"], SESSION,
                                        extra={"include_screenshot": False, "query": workspace, "timeout_ms": 1500})
            if workspace in d.get("tree_markdown", ""):
                return {"pid": w["pid"], "window_id": w["window_id"], "title": w.get("title", "")}
    w = wins[0]
    return {"pid": w["pid"], "window_id": w["window_id"], "title": w.get("title", "")}


def status(win=None, workspace=None):
    win = win or find_xcode_window(workspace)
    d = driver.get_window_state(win["pid"], win["window_id"], SESSION,
                                extra={"include_screenshot": False, "query": "Running", "timeout_ms": 2500})
    tree = d.get("tree_markdown", "")
    d2 = driver.get_window_state(win["pid"], win["window_id"], SESSION,
                                 extra={"include_screenshot": False, "query": "Active Scheme", "timeout_ms": 2000})
    tree2 = d2.get("tree_markdown", "")
    running = None
    running_re = re.compile(r'AXStaticText = "(Running .+? on .+?)"')
    for line in tree.splitlines():
        m = running_re.search(line)
        if m:
            running = m.group(1)
    scheme_m = re.search(r'AXPopUpButton = "([^"]+)" \(Active Scheme\)', tree2)
    state = "running" if running else ("finished" if "Finished running" in tree else "idle")
    return {"ok": True, "state": state, "running_text": running, "scheme": scheme_m.group(1) if scheme_m else None,
            "window": win}


def _wait_state(predicate, timeout, interval=1.0):
    t0 = time.time()
    last = None
    while True:
        last = status()
        if predicate(last):
            last["elapsed_ms"] = round((time.time() - t0) * 1000)
            return last
        if time.time() - t0 >= timeout:
            last["ok"] = False
            last["error"] = "timeout"
            last["elapsed_ms"] = round((time.time() - t0) * 1000)
            return last
        time.sleep(interval)


def stop(timeout=25.0):
    st = status()
    if st["state"] != "running":
        st["skipped"] = "not_running"
        return st
    win = st["window"]
    driver.call("invoke_menu", {"pid": win["pid"], "window_id": win["window_id"],
                                "path": ["Product", "Stop"], "session": SESSION})
    return _wait_state(lambda s: s["state"] != "running", timeout)


def run(timeout=240.0):
    st = status()
    if st["state"] == "running":
        st["skipped"] = "already_running"
        return st
    win = st["window"]
    driver.call("invoke_menu", {"pid": win["pid"], "window_id": win["window_id"],
                                "path": ["Product", "Run"], "session": SESSION})
    return _wait_state(lambda s: s["state"] == "running", timeout)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python3 -m simulator.xcode")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("status", "run", "stop"):
        sp = sub.add_parser(name)
        sp.add_argument("--workspace", default=None)
        sp.add_argument("--timeout", type=float, default=None)
    args = p.parse_args(argv)
    if args.cmd == "status":
        r = status(workspace=args.workspace)
    elif args.cmd == "run":
        r = run(timeout=args.timeout or 240.0)
    else:
        r = stop(timeout=args.timeout or 25.0)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
