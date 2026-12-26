"""读取当前已打开的微信聊天窗口（不寻人、不切聊天），OCR 对话上下文。

输出 JSON：
- current_time / current_epoch
- timestamps: OCR 识别到的时间分割标签及其解析后的绝对时间
- lines: 聊天区 OCR 行（window 坐标、方向启发式、所属时间标签）
- ocr_items: 原始 OCR 项

用法:
  python3 -m wechat.read_chat --name "显示名" [--wxid wxid_xxx] [--evidence]
"""
import argparse
import base64
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import driver, ocr, paths  # noqa: E402
from wechat import config  # noqa: E402
from wechat.find_chat import find_main, norm_title, resolve_pid, title_matches  # noqa: E402


_WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}


def _norm_ts_text(s):
    s = (s or "").strip().replace("：", ":")
    s = re.sub(r"\s+", " ", s)
    return s


def parse_timestamp_label(text, now=None):
    """尝试把微信聊天时间标签解析成绝对时间（本地时区，naive datetime）。

    支持: HH:MM / 昨天 HH:MM / 前天 HH:MM / 星期X HH:MM /
          YYYY年M月D日 HH:MM / M月D日 HH:MM / YYYY-M-D HH:MM / YYYY/M/D HH:MM
    """
    now = now or datetime.now()
    s = _norm_ts_text(text)
    if not s:
        return None

    def set_time(dt_date, hh, mm):
        try:
            return datetime(dt_date.year, dt_date.month, dt_date.day, int(hh), int(mm))
        except Exception:
            return None

    m = re.match(r"^(今天|昨天|前天)\s*(\d{1,2}):(\d{2})$", s)
    if m:
        delta = {"今天": 0, "昨天": 1, "前天": 2}[m.group(1)]
        return set_time(now.date() - timedelta(days=delta), m.group(2), m.group(3))

    m = re.match(r"^(?:星期|周)([一二三四五六日天])\s*(\d{1,2}):(\d{2})$", s)
    if m:
        target = _WEEKDAY[m.group(1)]
        diff = (now.weekday() - target) % 7
        if diff == 0:
            diff = 7  # 当天一般显示 HH:MM，不显示星期
        return set_time(now.date() - timedelta(days=diff), m.group(2), m.group(3))

    m = re.match(r"^(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})日?\s+(\d{1,2}):(\d{2})$", s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)))
        except Exception:
            return None

    m = re.match(r"^(\d{1,2})月(\d{1,2})日\s+(\d{1,2}):(\d{2})$", s)
    if m:
        try:
            dt = datetime(now.year, int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)))
        except Exception:
            return None
        if dt > now + timedelta(days=1):
            try:
                dt = dt.replace(year=dt.year - 1)
            except Exception:
                pass
        return dt

    m = re.match(r"^(\d{1,2}):(\d{2})$", s)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2))
        if hh > 23 or mm > 59:
            return None
        dt = set_time(now.date(), hh, mm)
        if dt and dt > now + timedelta(minutes=5):
            dt = dt - timedelta(days=1)
        return dt
    return None


def _fmt_dt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S") if dt else None


def read_chat(name=None, wxid=None, evidence=False):
    result = {"ok": False, "target": name, "wxid": wxid, "timestamps": [], "lines": []}
    run_tmp = None
    try:
        pid = resolve_pid()
        if not pid:
            result["error"] = "wechat_not_running"
            return result
        main = find_main(pid)
        if not main:
            result["error"] = "main_window_missing"
            return result

        window_id = main.get("window_id")
        run_tmp = Path(tempfile.mkdtemp(prefix="wechat_read_", dir=str(paths.tmp_dir())))
        st = driver.get_window_state(pid, window_id, f"wechat_read_{os.getpid()}")
        png = run_tmp / "chat.png"
        png.write_bytes(base64.b64decode(st["screenshot_png_b64"]))

        w = float((main.get("bounds") or {}).get("width") or st.get("screenshot_width") or 0)
        h = float((main.get("bounds") or {}).get("height") or st.get("screenshot_height") or 0)

        # 顶部标题校验（不改变当前聊天）
        title_res = ocr.run(png, crop=config.title_crop(w, h))
        observed_title = " ".join(it.get("text", "").strip() for it in title_res.get("items", [])
                                  if it.get("text", "").strip())
        result["observed_title"] = observed_title
        if name:
            # 标题 OCR 可能带图标噪声前缀（如 "~Q 月之暗面"），复用 find_chat 的宽松匹配
            matched = title_matches(observed_title, name)
            result["title_matched"] = matched
            if not matched:
                result["ok"] = False
                result["error"] = "title_mismatch"
                return result

        x0 = 300.0
        y0 = 60.0
        cw = max(120.0, w - x0)
        ch = max(120.0, h - y0 - 160.0)  # 排除底部输入区
        crop = (int(x0), int(y0), int(cw), int(ch))
        res = ocr.run(png, crop=crop)
        now = datetime.now()
        result["current_time"] = _fmt_dt(now)
        result["current_epoch"] = round(time.time(), 3)
        result["window"] = {"width": w, "height": h, "crop": list(crop)}

        raw_items = []
        for it in res.get("items", []):
            txt = (it.get("text") or "").strip()
            if not txt:
                continue
            raw_items.append({
                "text": txt,
                "x": round(x0 + float(it.get("x", 0)), 1),
                "y": round(y0 + float(it.get("y", 0)), 1),
                "w": round(float(it.get("w", 0)), 1),
                "h": round(float(it.get("h", 0)), 1),
                "cx": round(x0 + float(it.get("cx", 0)), 1),
                "cy": round(y0 + float(it.get("cy", 0)), 1),
                "confidence": it.get("confidence"),
            })
        raw_items.sort(key=lambda it: (it["cy"], it["x"]))
        result["ocr_items"] = raw_items

        timestamps = []
        message_items = []
        for it in raw_items:
            dt = parse_timestamp_label(it["text"], now)
            if dt is not None and len(it["text"]) <= 24:
                timestamps.append({"text": it["text"], "x": it["x"], "y": it["y"],
                                   "datetime": _fmt_dt(dt), "epoch": round(dt.timestamp(), 3)})
            else:
                message_items.append(it)

        timestamps.sort(key=lambda t: t["y"])
        mid_x = x0 + cw / 2.0
        lines = []
        for it in message_items:
            above = [t for t in timestamps if t["y"] <= it["y"] + 2]
            cur = above[-1] if above else None
            if any(k in it["text"] for k in ("以上是打招呼", "你已添加", "撤回了一条消息", "以下为新消息")):
                direction = "system"
            else:
                direction = "out" if it["cx"] > mid_x else "in"
            lines.append({
                "text": it["text"],
                "x": it["x"], "y": it["y"],
                "cx": it["cx"], "cy": it["cy"],
                "direction": direction,
                "timestamp_label": cur["text"] if cur else None,
                "datetime": cur["datetime"] if cur else None,
            })
        result["timestamps"] = timestamps
        result["lines"] = lines
        result["ok"] = True
        if evidence:
            result["evidence_dir"] = str(run_tmp)
            run_tmp = None
        return result
    finally:
        if run_tmp is not None:
            try:
                for p in run_tmp.glob("*"):
                    p.unlink(missing_ok=True)
                run_tmp.rmdir()
            except Exception:
                pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default=None)
    ap.add_argument("--wxid", default=None)
    ap.add_argument("--evidence", action="store_true")
    ap.add_argument("--brief", action="store_true", help="只输出 current_time/timestamps/lines，省略 ocr_items/window 等大字段")
    args = ap.parse_args()
    res = read_chat(args.name, wxid=args.wxid, evidence=args.evidence)
    out = res
    if args.brief and res.get("ok"):
        out = {k: res.get(k) for k in ("ok", "error", "target", "wxid", "observed_title",
                                        "title_matched", "current_time", "current_epoch",
                                        "timestamps", "lines") if k in res}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    runs = paths.runs_dir()
    if runs is not None:
        (runs / f"read_{int(time.time()*1000)}.json").write_text(
            json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.exit(0 if res.get("ok") else 1)


if __name__ == "__main__":
    main()
