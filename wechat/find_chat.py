"""微信寻人：顶部搜索 -> 解析 layer-3 弹层 -> 点击结果首行 -> 校验聊天标题。

只打开聊天窗口，不发送任何消息。详见仓库 README.md。
"""
import argparse
import base64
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

from core import clipboard, driver, ocr, paths  # noqa: E402
from wechat import config  # noqa: E402


def norm(s):
    return re.sub(r"\s+", "", s or "").lower()


def norm_title(s):
    # 群聊标题会带成员数后缀，如 "群名（6）"/"群名 (6)"
    s = re.sub(r"\s*[（(]\s*\d+\s*[）)]\s*$", "", s or "")
    return norm(s)


def title_matches(observed, target):
    a, b = norm_title(observed), norm_title(target)
    return bool(a and b and (a == b or b in a))


class Run:
    def __init__(self, name, session=None, evidence=False):
        self.name = name
        self.session = session or f"wechat_find_{os.getpid()}"
        self.evidence = evidence
        self.timings = {}
        self.t0 = time.time()
        self.tmp = Path(tempfile.mkdtemp(prefix="wechat_find_", dir=str(paths.tmp_dir())))
        self.steps = []

    def ms(self, key, started):
        self.timings[key] = round((time.time() - started) * 1000)

    def step(self, phase, started, **extra):
        item = {"phase": phase, "ms": round((time.time() - started) * 1000), **extra}
        self.steps.append(item)
        return item

    def save_png(self, tag, state):
        png = base64.b64decode(state["screenshot_png_b64"])
        p = self.tmp / f"{tag}.png"
        p.write_bytes(png)
        return p


def find_main(pid):
    wins = driver.list_windows(pid=pid)
    cands = [w for w in wins if w.get("is_on_screen") and w.get("layer", 0) == 0
             and w.get("bounds", {}).get("width", 0) >= 400]
    if not cands:
        return None
    cands.sort(key=lambda w: w["bounds"]["width"] * w["bounds"]["height"], reverse=True)
    return cands[0]


def resolve_pid():
    for app in (config.APP_NAME, "WeChat"):
        wins = driver.list_windows(app=app)
        pids = [w["pid"] for w in wins if w.get("pid")]
        if pids:
            # 优先有主窗口的 pid
            for pid in dict.fromkeys(pids):
                if find_main(pid):
                    return pid
            return pids[0]
    return None


def extra_visible_windows(pid, main_id):
    out = []
    for w in driver.list_windows(pid=pid):
        if not w.get("is_on_screen") or w["window_id"] == main_id:
            continue
        b = w.get("bounds") or {}
        # 排除菜单栏状态项等系统层窗口（layer 25，38x24 这类），它们永远关不掉
        if (w.get("layer") or 0) > 3:
            continue
        if b.get("width", 0) < 100 or b.get("height", 0) < 60:
            continue
        out.append(w)
    return out


def cleanup_extras(pid, main, session):
    for attempt in range(3):
        extras = extra_visible_windows(pid, main["window_id"])
        if not extras:
            return
        for w in extras:
            width = w.get("bounds", {}).get("width", 0)
            if width >= 500:
                # 残留的独立搜索窗口（如「搜一搜」）
                try:
                    driver.hotkey(pid, w["window_id"], ["cmd", "w"], session, "foreground")
                except Exception:
                    pass
            else:
                # layer-3 搜索弹层：先清空搜索词，再在主窗口按 Escape
                try:
                    driver.press_key(pid, main["window_id"], "escape", session, "foreground")
                except Exception:
                    pass
        time.sleep(0.25)
    still = extra_visible_windows(pid, main["window_id"])
    if still:
        raise RuntimeError(f"cleanup_failed: {[(w['window_id'], w.get('bounds')) for w in still]}")


def parse_popup(items, target):
    """Return dict: sections, match (None or row)."""
    items = [it for it in items if it.get("text", "").strip()]
    all_headers = set(config.SECTION_WHITELIST) | set(config.OTHER_HEADERS)
    norm_headers = {re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", h): h for h in all_headers}
    headers = []
    for it in items:
        t = it["text"].strip()
        key = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", t)
        if key in norm_headers:
            headers.append((norm_headers[key], float(it["cy"]), float(it["cx"])))
    headers.sort(key=lambda x: x[1])

    sections = {}
    matched = []
    for idx, (label, hy, _) in enumerate(headers):
        if label not in config.SECTION_WHITELIST:
            continue
        next_y = headers[idx + 1][1] if idx + 1 < len(headers) else 10 ** 9
        rows = [it for it in items
                if hy + config.ROW_FIRST_MIN_DY < float(it["cy"]) < min(hy + config.ROW_FIRST_MAX_DY, next_y)
                and float(it["cx"]) > 75
                and not it["text"].strip().startswith("查看全部")]
        if not rows:
            sections[label] = {"header_y": hy, "first_row": None}
            continue
        rows.sort(key=lambda it: float(it["cy"]))
        first_cy = float(rows[0]["cy"])
        group = [it for it in rows if float(it["cy"]) <= first_cy + 30]
        group.sort(key=lambda it: float(it["cx"]))
        # 标题用第一行文本（副标题可能包含关键字，不能参与匹配）
        title_text = rows[0]["text"].strip()
        cy = sum(float(it["cy"]) for it in group) / len(group)
        cx = sum(float(it["cx"]) for it in group) / len(group)
        row = {"text": title_text, "cx": cx, "cy": cy, "conf": max(float(it.get("confidence", 0)) for it in group)}
        sections[label] = {"header_y": hy, "first_row": row}
        nt, nrow = norm(target), norm(title_text)
        if nt and nrow and (nt in nrow or nrow in nt):
            matched.append({"section": label, "row": row})
    return {"sections": sections, "matched": matched}


def try_fast_path(pid, main, run, name):
    """当前聊天 / 左侧可见列表快速路径。返回 dict 或 None（fallback 到搜索）。"""
    t = time.time()
    state = driver.get_window_state(pid, main["window_id"], run.session)
    run.ms("fast_main_capture", t)
    png = run.save_png("fast_main", state)
    bw = main["bounds"]["width"]
    bh = main["bounds"]["height"]
    title_crop = config.title_crop(bw, bh)
    sidebar_crop = config.sidebar_crop(bw, bh)
    t = time.time()
    title_ocr = ocr.run(png, crop=title_crop)
    run.ms("fast_title_ocr", t)
    title_text = " ".join(it["text"].strip() for it in title_ocr["items"] if it["text"].strip())
    if title_matches(title_text, name):
        return {"via": "current_chat", "section": None, "observed_title": title_text}

    # 左侧列表（当前视口）匹配：仅在唯一精确匹配时点击
    t = time.time()
    sidebar_ocr = ocr.run(png, crop=sidebar_crop)
    run.ms("fast_sidebar_ocr", t)
    ox, oy, _, _ = sidebar_crop
    target_n = norm(name)
    exact = [it for it in sidebar_ocr["items"]
             if norm(it["text"].strip()) == target_n and it["text"].strip()]
    if len(exact) != 1:
        return None
    item = exact[0]
    x, y = ox + float(item["cx"]), oy + float(item["cy"])
    t = time.time()
    driver.click(pid, main["window_id"], round(x), round(y), run.session, "foreground")
    run.ms("fast_click_list", t)
    time.sleep(0.2)
    t = time.time()
    state = driver.get_window_state(pid, main["window_id"], run.session)
    png2 = run.save_png("fast_after", state)
    run.ms("fast_after_capture", t)
    t = time.time()
    title_ocr2 = ocr.run(png2, crop=title_crop)
    run.ms("fast_title_verify_ocr", t)
    title_text2 = " ".join(it["text"].strip() for it in title_ocr2["items"] if it["text"].strip())
    if title_matches(title_text2, name):
        return {"via": "visible_list", "section": None, "observed_title": title_text2}
    return None


def _find_chat_impl(name, evidence=False, allow_fast=True):
    run = Run(name, evidence=evidence)
    result = {"ok": False, "target": name, "timings": run.timings, "steps": run.steps}

    t = time.time()
    pid = resolve_pid()
    run.ms("resolve_pid", t)
    if not pid:
        result["error"] = "wechat_not_running"
        return result, run

    main = find_main(pid)
    run.ms("find_main", t)
    if not main:
        result["error"] = "main_window_missing"
        return result, run
    result["main"] = {"pid": pid, "window_id": main["window_id"], "bounds": main["bounds"]}

    bw, bh = main["bounds"]["width"], main["bounds"]["height"]
    min_w, min_h = config.MIN_MAIN_SIZE
    if bw < min_w or bh < min_h:
        result["error"] = "geometry_changed"
        result["expected_min_size"] = list(config.MIN_MAIN_SIZE)
        result["actual_size"] = [bw, bh]
        return result, run

    t = time.time()
    try:
        b = driver.bring_to_front(pid, main["window_id"])
    except Exception as e:
        result["error"] = "bring_to_front_failed"
        result["detail"] = str(e)
        return result, run
    run.ms("bring_to_front", t)
    eff = (b.get("exact_window_effect") or {})
    result["front"] = {"verified": bool(eff.get("verified")), "focused": bool(eff.get("focused")),
                       "unobstructed": bool(eff.get("unobstructed"))}
    if not (eff.get("focused") and eff.get("unobstructed")):
        result["error"] = "window_not_ready"
        return result, run

    t = time.time()
    try:
        cleanup_extras(pid, main, run.session)
    except Exception as e:
        result["error"] = "cleanup_failed"
        result["detail"] = str(e)
        return result, run
    run.ms("cleanup", t)

    # 旁路快速路径：当前聊天 / 左侧可见列表（不搜索）
    try:
        fast = try_fast_path(pid, main, run, name) if allow_fast else None
    except Exception as e:
        fast = None
        result["fast_path_error"] = str(e)
    if fast:
        result["ok"] = True
        result["via"] = fast["via"]
        result["chosen_section"] = fast.get("section")
        result["observed_title"] = fast.get("observed_title")
        result["title_matched"] = True
        result["total_ms"] = round((time.time() - run.t0) * 1000)
        if not evidence:
            for fp in list(run.tmp.glob("*.png")):
                fp.unlink(missing_ok=True)
        return result, run

    clip_backup = clipboard.get_text()
    try:
        # CLI 像素点击要求同一 session 先读该窗口，建立 screenshot context
        t = time.time()
        driver.get_window_state(pid, main["window_id"], run.session)
        run.ms("read_main_before_search", t)

        t = time.time()
        # 聚焦搜索框并清空
        driver.click(pid, main["window_id"], *config.SEARCH_BOX_POINT, run.session, "foreground")
        driver.hotkey(pid, main["window_id"], ["cmd", "a"], run.session, "foreground")
        driver.press_key(pid, main["window_id"], "delete", run.session, "foreground")
        run.ms("focus_search_clear", t)

        t = time.time()
        clipboard.set_text(name)
        driver.hotkey(pid, main["window_id"], ["cmd", "v"], run.session, "foreground")
        run.ms("paste_name", t)

        # 等 layer-3 弹层出现（按 pid 列全部 layer 的窗口）
        t = time.time()
        popup = None
        deadline = time.time() + config.POPUP_APPEAR_TIMEOUT_S
        while time.time() < deadline:
            extras = extra_visible_windows(pid, main["window_id"])
            if extras:
                extras.sort(key=lambda w: w.get("bounds", {}).get("width", 0) != config.POPUP_WIDTH)
                popup = extras[0]
                break
            time.sleep(config.POPUP_POLL_INTERVAL_S)
        run.ms("wait_popup", t)
        if not popup:
            result["error"] = "popup_not_found"
            return result, run
        result["popup"] = {"window_id": popup["window_id"], "bounds": popup["bounds"], "layer": popup.get("layer")}

        time.sleep(config.POPUP_RENDER_WAIT_S)
        t = time.time()
        state = driver.get_window_state(pid, popup["window_id"], run.session)
        png = run.save_png("popup", state)
        run.ms("capture_popup", t)
        t = time.time()
        parsed_ocr = ocr.run(png)
        run.ms("ocr_popup", t)
        result["popup_ocr_ms_internal"] = round(parsed_ocr.get("elapsed_ms", 0))
        result["popup_ocr_regions"] = parsed_ocr.get("count", 0)

        parsed = parse_popup(parsed_ocr["items"], name)
        # 若没识别到 section，等 200ms 重试一次
        if not parsed["sections"]:
            time.sleep(config.POPUP_OCR_RETRY_WAIT_S)
            state = driver.get_window_state(pid, popup["window_id"], run.session)
            png = run.save_png("popup_retry", state)
            t = time.time()
            parsed_ocr = ocr.run(png)
            run.ms("ocr_popup_retry", t)
            parsed = parse_popup(parsed_ocr["items"], name)
        result["sections"] = list(parsed["sections"].keys())
        result["section_first_rows"] = {k: (v["first_row"] or {}).get("text") for k, v in parsed["sections"].items()}

        if not parsed["sections"]:
            result["error"] = "not_found_no_whitelisted_section"
            return result, run
        matched = parsed["matched"]
        if len(matched) == 0:
            result["error"] = "not_found"
            return result, run
        if len(matched) > 1:
            result["error"] = "ambiguous"
            result["candidates"] = [m["section"] for m in matched]
            return result, run
        chosen = matched[0]
        row = chosen["row"]
        result["chosen_section"] = chosen["section"]
        result["row_center"] = [round(row["cx"]), round(row["cy"])]

        t = time.time()
        try:
            driver.click(pid, popup["window_id"], round(row["cx"]), round(row["cy"]), run.session, "background")
        except Exception as e:
            result["error"] = "click_failed"
            result["detail"] = str(e)
            return result, run
        run.ms("click_row", t)

        t = time.time()
        closed = False
        deadline = time.time() + 1.5
        while time.time() < deadline:
            extras = extra_visible_windows(pid, main["window_id"])
            if not extras:
                closed = True
                break
            time.sleep(0.08)
        run.ms("wait_popup_close", t)
        if not closed:
            result["error"] = "popup_not_closed"
            return result, run

        t = time.time()
        state = driver.get_window_state(pid, main["window_id"], run.session)
        png = run.save_png("main_after", state)
        run.ms("capture_main", t)
        t = time.time()
        main_ocr = ocr.run(png, crop=config.title_crop(bw, bh))
        run.ms("ocr_title", t)
        titles = [it["text"].strip() for it in main_ocr["items"] if it["text"].strip()]
        title_text = " ".join(titles)
        result["observed_title"] = title_text
        if not title_matches(title_text, name):
            result["error"] = "title_mismatch"
            return result, run
        result["ok"] = True
        result["via"] = "search"
        result["title_matched"] = True
        return result, run
    finally:
        try:
            clipboard.set_text(clip_backup)
        except Exception:
            pass
        # 失败退出时如果搜索弹层还开着，清空搜索并关闭，避免污染下轮/用户界面
        try:
            if pid and main and extra_visible_windows(pid, main["window_id"]):
                try:
                    driver.click(pid, main["window_id"], *config.SEARCH_BOX_POINT, run.session, "foreground")
                    driver.hotkey(pid, main["window_id"], ["cmd", "a"], run.session, "foreground")
                    driver.press_key(pid, main["window_id"], "delete", run.session, "foreground")
                except Exception:
                    pass
                try:
                    driver.press_key(pid, main["window_id"], "escape", run.session, "foreground")
                except Exception:
                    pass
        except Exception:
            pass
        if not evidence:
            for p in list(run.tmp.glob("*.png")):
                p.unlink(missing_ok=True)
        result["total_ms"] = round((time.time() - run.t0) * 1000)
        result["evidence_dir"] = str(run.tmp) if evidence else None



def find_chat(name, evidence=False, allow_fast=True, restore_frontmost=True):
    previous = driver.active_app() if restore_frontmost else None
    result = None
    run = None
    try:
        result, run = _find_chat_impl(name, evidence=evidence, allow_fast=allow_fast)
        return result, run
    finally:
        if restore_frontmost:
            if previous is None:
                restore_info = {"ok": False, "reason": "no_previous_app"}
            elif driver.is_wechat_app(previous):
                restore_info = {"ok": True, "skipped": "previous_is_wechat"}
            else:
                wechat_pid = ((result or {}).get("main") or {}).get("pid")
                restore_info = driver.restore_app(previous, expected_current_pid=wechat_pid)
            if result is not None:
                result["front_before"] = previous
                result["restore"] = restore_info
        if run is not None and not evidence:
            try:
                for p in list(run.tmp.glob("*")):
                    if p.is_file():
                        p.unlink(missing_ok=True)
                run.tmp.rmdir()
            except Exception:
                pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--evidence", action="store_true")
    ap.add_argument("--no-fast", action="store_true")
    args = ap.parse_args()
    res, run = find_chat(args.name, evidence=args.evidence, allow_fast=not args.no_fast)
    out = json.dumps(res, ensure_ascii=False, indent=2)
    print(out)
    runs = paths.runs_dir()
    if runs is not None:
        (runs / f"find_{int(time.time()*1000)}.json").write_text(out, encoding="utf-8")
    sys.exit(0 if res.get("ok") else 1)


if __name__ == "__main__":
    main()
