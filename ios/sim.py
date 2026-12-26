"""iOS Simulator 内容识别与手势（基于 cua-driver + Vision OCR，仅标准库）。

- 内容识别：get_window_state 截图 + tools/ocr，返回文本与窗口截图坐标（可直接用于点击/滑动）
- 手势：click（点按）、drag（单指滑动；实测 background 模式在 Simulator 生效）、type_text、press_key
- 窗口自动发现：list_windows(app="Simulator")，不写死 pid/window_id/尺寸
- 几何动态获取：每次从当前窗口截图尺寸 + AX 工具栏高度计算 macOS 标题栏下边界和可操作内容区，
  窗口缩放（Point Accurate / Physical Size 等）或切换设备后自动适配

CLI：
  python3 -m ios.sim dump [--json]
  python3 -m ios.sim tap X Y
  python3 -m ios.sim tap-text 文本 [--exact] [--index N]
  python3 -m ios.sim swipe up|down|left|right [--distance N] [--x X] [--y Y]
  python3 -m ios.sim wait 文本 [--timeout 10]
  python3 -m ios.sim type 文本
  python3 -m ios.sim key return
"""
import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import driver, ocr  # noqa: E402

SESSION = "cua-sim"
# AX 树拿不到工具栏高度时的兜底：按当前窗口截图高度估算 macOS 标题栏占比（不是固定像素）
FALLBACK_CHROME_RATIO = 0.055


def find_window():
    """返回 Simulator 主窗口 {pid, window_id, title, bounds}。"""
    wins = [w for w in driver.list_windows(app="Simulator")
            if w.get("layer", 0) == 0 and w.get("is_on_screen") and w.get("bounds", {}).get("width", 0) > 100]
    if not wins:
        raise RuntimeError("Simulator window not found")
    wins.sort(key=lambda w: w["bounds"]["width"] * w["bounds"]["height"], reverse=True)
    w = wins[0]
    return {"pid": w["pid"], "window_id": w["window_id"], "title": w.get("title", ""), "bounds": w["bounds"]}


def _screenshot(win):
    fd, path = tempfile.mkstemp(prefix="cua-sim-", suffix=".png")
    os.close(fd)
    try:
        d = driver.get_window_state(win["pid"], win["window_id"], SESSION,
                                    extra={"screenshot_out_file": path, "tree_format": "elements"})
        return path, d
    except Exception:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise


def _chrome_bottom(d, bounds, scale_y, height):
    """macOS 标题栏（AXToolbar）下边界，换算到截图坐标；拿不到时按截图高度比例估算。"""
    els = d.get("elements") or []
    bar = next((e for e in els if e.get("role") == "AXToolbar" and e.get("frame")), None)
    if bar is not None:
        win_el = next((e for e in els if e.get("role") == "AXWindow" and e.get("frame")), None)
        win_top = float((win_el or {}).get("frame", {}).get("y", bounds.get("y", bar["frame"]["y"])))
        bottom = float(bar["frame"]["y"]) + float(bar["frame"]["h"]) - win_top
        return max(0.0, bottom * scale_y)
    return height * FALLBACK_CHROME_RATIO


def _content_rect(width, height, chrome_bottom):
    """标题栏以下设备画面里的安全手势区（按当前窗口尺寸比例计算，不含固定像素）。"""
    ch = max(1.0, height - chrome_bottom)
    left, right = width * 0.08, width * 0.92
    top, bottom = chrome_bottom + ch * 0.12, height * 0.94
    return {"x": round(left), "y": round(top), "w": round(right - left), "h": round(bottom - top)}


def _window_geometry(d, win=None, width=None, height=None):
    """从一次 get_window_state 结果动态计算几何（不写死窗口大小/标题栏高度）。"""
    bounds = d.get("window_bounds") or (win or {}).get("bounds") or {}
    bw = float(bounds.get("width") or 0)
    bh = float(bounds.get("height") or 0)
    sw = float(width or d.get("screenshot_width") or bw or 0)
    sh = float(height or d.get("screenshot_height") or bh or 0)
    scale_y = (sh / bh) if bh else 1.0
    chrome_bottom = _chrome_bottom(d, bounds, scale_y, sh)
    return {"width": round(sw), "height": round(sh),
            "scale": round(scale_y, 4),
            "chrome_bottom": round(chrome_bottom, 1),
            "content": _content_rect(sw, sh, chrome_bottom)}


def probe_geometry(win=None):
    """只取窗口截图元数据 + AX 工具栏计算几何（不做 OCR）。"""
    win = win or find_window()
    path, d = _screenshot(win)
    try:
        return _window_geometry(d, win)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def capture(win=None):
    """截图 + OCR。返回 {window, width, height, geometry, items:[{text,confidence,x,y,w,h,cx,cy}]}。"""
    win = win or find_window()
    path, d = _screenshot(win)
    try:
        data = ocr.run(path)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    geom = _window_geometry(d, win, width=data.get("width"), height=data.get("height"))
    # 过滤 macOS 窗口标题栏里的文字（设备名/iOS 版本等），保留设备屏幕内所有 OCR 结果
    items = [it for it in data.get("items", []) if it.get("cy", 0) >= geom["chrome_bottom"]]
    return {"window": win, "width": data.get("width"), "height": data.get("height"),
            "geometry": geom, "items": items, "ocr_ms": round(data.get("elapsed_ms", 0))}


def _norm(s):
    return re.sub(r"\s+", "", str(s or ""))


def find_text(text, items=None, exact=False, index=0):
    """在 OCR 结果中找文本（默认去空白后包含匹配）。返回匹配列表（按 y,x 排序）。"""
    if items is None:
        items = capture()["items"]
    target = _norm(text)
    hits = []
    for it in items:
        t = _norm(it.get("text"))
        if not t:
            continue
        if (t == target) if exact else (target in t):
            hits.append(it)
    hits.sort(key=lambda it: (round(it["cy"] / 10), it["cx"]))
    return hits


def wait_text(text, timeout=10.0, interval=0.5, exact=False):
    t0 = time.time()
    last = []
    while True:
        last = find_text(text, exact=exact)
        if last:
            return {"ok": True, "item": last[0], "matches": len(last), "elapsed_ms": round((time.time() - t0) * 1000)}
        if time.time() - t0 >= timeout:
            return {"ok": False, "error": "not_found", "text": text, "elapsed_ms": round((time.time() - t0) * 1000)}
        time.sleep(interval)


def tap(x, y, count=1, delivery_mode="background"):
    win = find_window()
    driver.click(win["pid"], win["window_id"], int(round(x)), int(round(y)), SESSION,
                 delivery_mode=delivery_mode, count=count)
    return {"ok": True, "x": int(round(x)), "y": int(round(y)), "count": count}


def tap_text(text, exact=False, index=0, delivery_mode="background"):
    cap = capture()
    hits = find_text(text, cap["items"], exact=exact)
    if not hits:
        return {"ok": False, "error": "not_found", "text": text}
    if index >= len(hits):
        return {"ok": False, "error": "index_out_of_range", "matches": len(hits), "text": text}
    it = hits[index]
    r = tap(it["cx"], it["cy"], delivery_mode=delivery_mode)
    r.update({"text": it["text"], "matches": len(hits)})
    return r


def swipe(x1, y1, x2, y2, duration_ms=350, steps=30, delivery_mode="background"):
    """单指滑动：从 (x1,y1) 拖到 (x2,y2)。坐标为窗口截图坐标。"""
    win = find_window()
    driver.call("drag", {
        "pid": win["pid"], "window_id": win["window_id"],
        "from_x": float(x1), "from_y": float(y1), "to_x": float(x2), "to_y": float(y2),
        "duration_ms": int(duration_ms), "steps": int(steps),
        "session": SESSION, "delivery_mode": delivery_mode,
    })
    return {"ok": True, "from": [x1, y1], "to": [x2, y2], "duration_ms": duration_ms}


def swipe_dir(direction, distance=None, x=None, y=None, duration_ms=350, steps=30):
    """方向滑动（模拟手指方向）：up=内容向上滚（看后面），down=内容向下滚（看前面）。

    x/y 是滑动起点；默认在动态计算出的内容区内（up 起点偏下、down 起点偏上），起止点都限制在内容区内。
    """
    win = find_window()
    geo = probe_geometry(win)
    w, h = geo["width"], geo["height"]
    c = geo["content"]
    x_lo, x_hi = c["x"], c["x"] + c["w"]
    y_lo, y_hi = c["y"], c["y"] + c["h"]

    def clamp(v, lo, hi):
        return int(round(max(lo, min(hi, v))))

    cx = clamp(x if x is not None else c["x"] + c["w"] * 0.5, x_lo, x_hi)
    dist = int(distance if distance is not None else h * 0.45)
    if direction == "up":
        y1 = clamp(y if y is not None else c["y"] + c["h"] * 0.68, y_lo, y_hi)
        return swipe(cx, y1, cx, clamp(y1 - dist, y_lo, y_hi), duration_ms, steps)
    if direction == "down":
        # 起点必须落在列表内容区（会话页顶部 ~300 是筛选条，从那里开始拖不会滚动列表）
        y1 = clamp(y if y is not None else c["y"] + c["h"] * 0.55, y_lo, y_hi)
        return swipe(cx, y1, cx, clamp(y1 + dist, y_lo, y_hi), duration_ms, steps)
    if direction == "left":
        y1 = clamp(y if y is not None else c["y"] + c["h"] * 0.55, y_lo, y_hi)
        x1 = clamp(x if x is not None else c["x"] + c["w"] * 0.8, x_lo, x_hi)
        return swipe(x1, y1, clamp(x1 - dist, x_lo, x_hi), y1, duration_ms, steps)
    if direction == "right":
        y1 = clamp(y if y is not None else c["y"] + c["h"] * 0.55, y_lo, y_hi)
        x1 = clamp(x if x is not None else c["x"] + c["w"] * 0.2, x_lo, x_hi)
        return swipe(x1, y1, clamp(x1 + dist, x_lo, x_hi), y1, duration_ms, steps)
    raise ValueError(f"unknown direction: {direction}")


def type_text(text, delivery_mode="foreground"):
    win = find_window()
    driver.type_text(win["pid"], win["window_id"], text, SESSION, delivery_mode=delivery_mode)
    return {"ok": True, "text": text}


def press_key(key, delivery_mode="foreground"):
    win = find_window()
    driver.press_key(win["pid"], win["window_id"], key, SESSION, delivery_mode=delivery_mode)
    return {"ok": True, "key": key}


def _print_capture(cap, as_json=False):
    if as_json:
        print(json.dumps({"window": cap["window"], "width": cap["width"], "height": cap["height"],
                          "geometry": cap["geometry"], "items": cap["items"]}, ensure_ascii=False))
        return
    g = cap["geometry"]
    print(f"# {cap['window']['title']} {cap['width']}x{cap['height']} chrome_bottom={g['chrome_bottom']} "
          f"items={len(cap['items'])} ocr={cap['ocr_ms']}ms")
    for it in sorted(cap["items"], key=lambda i: (i["cy"], i["cx"])):
        print(f"  {it['text']}  @({it['cx']:.0f},{it['cy']:.0f}) conf={it['confidence']:.2f}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="python3 -m ios.sim")
    sub = p.add_subparsers(dest="cmd", required=True)
    pd = sub.add_parser("dump"); pd.add_argument("--json", action="store_true")
    pt = sub.add_parser("tap"); pt.add_argument("x", type=float); pt.add_argument("y", type=float); pt.add_argument("--count", type=int, default=1)
    ptt = sub.add_parser("tap-text"); ptt.add_argument("text"); ptt.add_argument("--exact", action="store_true"); ptt.add_argument("--index", type=int, default=0)
    ps = sub.add_parser("swipe"); ps.add_argument("direction"); ps.add_argument("--distance", type=int, default=None); ps.add_argument("--x", type=int, default=None); ps.add_argument("--y", type=int, default=None)
    pw = sub.add_parser("wait"); pw.add_argument("text"); pw.add_argument("--timeout", type=float, default=10.0); pw.add_argument("--exact", action="store_true")
    py_ = sub.add_parser("type"); py_.add_argument("text")
    pk = sub.add_parser("key"); pk.add_argument("key")
    args = p.parse_args(argv)

    if args.cmd == "dump":
        _print_capture(capture(), args.json); return 0
    if args.cmd == "tap":
        r = tap(args.x, args.y, count=args.count)
    elif args.cmd == "tap-text":
        r = tap_text(args.text, exact=args.exact, index=args.index)
    elif args.cmd == "swipe":
        r = swipe_dir(args.direction, distance=args.distance, x=args.x, y=args.y)
    elif args.cmd == "wait":
        r = wait_text(args.text, timeout=args.timeout, exact=args.exact)
    elif args.cmd == "type":
        r = type_text(args.text)
    elif args.cmd == "key":
        r = press_key(args.key)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
