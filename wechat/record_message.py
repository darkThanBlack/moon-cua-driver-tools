"""OCR 后记录真实收到的消息文本（按 wxid + timestamp 关联）。

用法:
  python3 -m wechat.record_message --wxid wxid_xxx --timestamp 1798104634.875 --text "hhh"
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from core import paths  # noqa: E402


def record_message(wxid, timestamp, text):
    wxid = str(wxid or "").strip()
    text = (text or "").strip()
    if not wxid or not text:
        raise ValueError("wxid and text are required")
    ts = float(timestamp)
    rec = {"wxid": wxid, "timestamp": ts, "text": text}
    line = json.dumps(rec, ensure_ascii=False)
    base = paths.messages_dir()
    if base is None:
        return {"ok": True, "written": 0, "skipped": "CUA_MESSAGES_DIR not set", "record": rec}
    chat_dir = base / "chats"
    chat_dir.mkdir(parents=True, exist_ok=True)
    targets = [base / "messages.jsonl", chat_dir / f"{paths.safe_chat_name(wxid)}.jsonl"]
    written = 0
    for p in targets:
        # 幂等：同一个 wxid+timestamp 已存在则不重复追加
        if p.exists():
            try:
                for old in p.read_text(encoding="utf-8").splitlines():
                    if not old.strip():
                        continue
                    o = json.loads(old)
                    if o.get("wxid") == wxid and abs(float(o.get("timestamp", 0)) - ts) < 1e-6:
                        break
                else:
                    o = None  # 未命中
                if o is not None:
                    continue
            except Exception:
                pass
        with p.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
            f.flush()
        written += 1
    return {"ok": True, "written": written, "record": rec}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wxid", required=True)
    ap.add_argument("--timestamp", required=True, type=float)
    ap.add_argument("--text", required=True)
    args = ap.parse_args()
    res = record_message(args.wxid, args.timestamp, args.text)
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
