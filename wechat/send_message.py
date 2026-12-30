"""微信发送消息：复用 find_chat 寻人+打开，清空输入框、粘贴文本、点击发送。

按约定：发送后不做验证/重试，是否发出、是否需要重试由 agent 看结果决定。
加 --dry-run 只清空+粘贴，不点发送。
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import away_guard, clipboard, driver, ocr, paths  # noqa: E402
from wechat import config  # noqa: E402
from wechat.find_chat import find_chat  # noqa: E402


def _send_message_impl(name, text, dry_run=False, evidence=False, require_away=False):
    started = time.time()
    result = {"ok": False, "target": name, "dry_run": bool(dry_run), "dispatched": False,
              "timings": {}}

    # 1. 寻人 + 打开 + 标题校验（复用独立流程）
    t = time.time()
    find_res, _find_run = find_chat(name, evidence=evidence, restore_frontmost=False)
    result["timings"]["find_chat"] = round((time.time() - t) * 1000)
    if not find_res.get("ok"):
        result["error"] = f"find_chat_failed:{find_res.get('error')}"
        result["find"] = {k: find_res.get(k) for k in ("error", "sections", "chosen_section",
                                                         "observed_title", "title_matched")}
        return result
    result["find"] = {"section": find_res.get("chosen_section"),
                      "title_matched": find_res.get("title_matched", False)}

    main = find_res.get("main") or {}
    pid = main.get("pid")
    window_id = main.get("window_id")
    if not pid or not window_id:
        result["error"] = "main_window_unknown"
        return result
    result["main"] = main
    session = f"wechat_send_{os.getpid()}"

    clip_backup = clipboard.get_text()
    try:
        t = time.time()
        b = driver.bring_to_front(pid, window_id)
        eff = (b.get("exact_window_effect") or {})
        result["timings"]["bring_to_front"] = round((time.time() - t) * 1000)
        if not (eff.get("focused") and eff.get("unobstructed")):
            result["error"] = "window_not_ready"
            return result

        # 建立该 session 的截图上下文
        t = time.time()
        driver.get_window_state(pid, window_id, session)
        result["timings"]["read_main"] = round((time.time() - t) * 1000)

        bounds = main.get("bounds") or {}
        bw = bounds.get("width") or config.EXPECTED_MAIN_SIZE[0]
        bh = bounds.get("height") or config.EXPECTED_MAIN_SIZE[1]

        # 2. 聚焦输入框并清空一次
        t = time.time()
        driver.click(pid, window_id, *config.input_box_point(bw, bh), session, "foreground")
        driver.hotkey(pid, window_id, ["cmd", "a"], session, "foreground")
        driver.press_key(pid, window_id, "delete", session, "foreground")
        result["timings"]["clear_input"] = round((time.time() - t) * 1000)

        # 3. 剪贴板粘贴文本
        t = time.time()
        clipboard.set_text(text)
        driver.hotkey(pid, window_id, ["cmd", "v"], session, "foreground")
        result["timings"]["paste_text"] = round((time.time() - t) * 1000)

        if dry_run:
            result["ok"] = True
            result["dispatched"] = False
            return result

        # 4. 点击「发送」；之后不验证、不重试（交给 agent）
        t = time.time()
        send_pt = config.send_button_point(bw, bh)
        send_tmp = None
        png = None
        try:
            time.sleep(0.2)
            st = driver.get_window_state(pid, window_id, session)
            send_tmp = Path(tempfile.mkdtemp(prefix="wechat_send_", dir=str(paths.tmp_dir())))
            png = send_tmp / "send_before_click.png"
            png.write_bytes(__import__("base64").b64decode(st["screenshot_png_b64"]))
            crop = (300, max(0, int(bh) - 160), max(120, int(bw) - 300), min(160, int(bh)))
            res = ocr.run(png, crop=crop)
            hit = None
            for it in res.get("items", []):
                if "发送" in (it.get("text") or ""):
                    hit = it
                    break
            if hit:
                send_pt = (round(crop[0] + float(hit["cx"])), round(crop[1] + float(hit["cy"])))
        except Exception:
            pass
        finally:
            if png is not None:
                try:
                    png.unlink(missing_ok=True)
                except Exception:
                    pass
            if send_tmp is not None:
                try:
                    send_tmp.rmdir()
                except Exception:
                    pass
        if require_away:
            away = away_guard.check_away()
            result["away_check"] = away
            if not away.get("ok"):
                result["error"] = f"away_check_failed:{away.get('reason')}"
                return result
        driver.click(pid, window_id, *send_pt, session, "foreground")
        result["send_point"] = list(send_pt)
        result["timings"]["click_send"] = round((time.time() - t) * 1000)
        result["ok"] = True
        result["dispatched"] = True
        return result
    except Exception as e:
        result["error"] = f"driver_error:{e}"
        return result
    finally:
        try:
            clipboard.set_text(clip_backup)
        except Exception:
            pass
        result["total_ms"] = round((time.time() - started) * 1000)



def send_message(name, text, dry_run=False, evidence=False, require_away=False):
    previous = driver.active_app()
    result = None
    try:
        result = _send_message_impl(name, text, dry_run=dry_run, evidence=evidence,
                                    require_away=require_away)
        return result
    finally:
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--text", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--evidence", action="store_true")
    ap.add_argument("--require-away", action="store_true",
                    help="点击发送前复核离场状态（away.flag / 上次 cua-driver 动作后有人动过键鼠则放弃发送）")
    args = ap.parse_args()
    res = send_message(args.name, args.text, dry_run=args.dry_run, evidence=args.evidence,
                       require_away=args.require_away)
    out = json.dumps(res, ensure_ascii=False, indent=2)
    print(out)
    runs = paths.runs_dir()
    if runs is not None:
        (runs / f"send_{int(time.time()*1000)}.json").write_text(out, encoding="utf-8")
    sys.exit(0 if res.get("ok") else 1)


if __name__ == "__main__":
    main()
