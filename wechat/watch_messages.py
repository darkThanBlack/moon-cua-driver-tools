"""轮询 macOS 通知中心数据库，输出新的微信通知事件（JSON Lines）。

只做检测与打印；不操作界面、不发送消息。
"""
import argparse
import atexit
import json
import os
import plistlib
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from core import paths  # noqa: E402

DB_PATH = os.path.expanduser("~/Library/Group Containers/group.com.apple.usernoted/db2/db")
APPLE_EPOCH_OFFSET = 978307200


def _decode_archive_dict(blob):
    try:
        o = plistlib.loads(blob)
    except Exception:
        return {}
    objs = o.get("$objects", [])
    top = o.get("$top", {})
    root = top.get("root")
    if isinstance(root, plistlib.UID):
        root = objs[root.data] if root.data < len(objs) else None
    if not isinstance(root, dict) or "NS.keys" not in root:
        return {}

    def deref(x):
        if isinstance(x, plistlib.UID) and x.data < len(objs):
            return objs[x.data]
        return x

    keys = [deref(k) for k in root.get("NS.keys", [])]
    vals = [deref(v) for v in root.get("NS.objects", [])]
    out = {}
    for k, v in zip(keys, vals):
        if isinstance(k, str):
            out[k] = v if isinstance(v, str) else str(v)
    return out


def _query_max(con):
    row = con.execute(
        """SELECT COALESCE(MAX(r.rec_id), 0) FROM record r
           JOIN app a ON r.app_id = a.app_id
           WHERE lower(a.identifier) = 'com.tencent.xinwechat'"""
    ).fetchone()
    return int(row[0] or 0)


def _query_new(con, after_id):
    return con.execute(
        """SELECT r.rec_id, r.data, r.delivered_date
           FROM record r JOIN app a ON r.app_id = a.app_id
           WHERE lower(a.identifier) = 'com.tencent.xinwechat' AND r.rec_id > ?
           ORDER BY r.rec_id ASC""",
        (after_id,),
    ).fetchall()



def _persist_event(ev):
    """可选：未设置 CUA_MESSAGES_DIR 时不落盘。"""
    base = paths.messages_dir()
    if base is None:
        return
    p = base / "events.jsonl"
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        f.flush()



def _connect():
    return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--merge-window", type=float, default=4.0)
    ap.add_argument("--pid-file", default=None,
                    help="启动时写入自己的 pid（供 core.away_guard --kill-pidfile 读取）")
    args = ap.parse_args()

    if args.pid_file:
        pf = Path(args.pid_file)
        pf.parent.mkdir(parents=True, exist_ok=True)
        pf.write_text(str(os.getpid()))

        def _cleanup_pidfile():
            try:
                if pf.exists() and pf.read_text().strip() == str(os.getpid()):
                    pf.unlink()
            except Exception:
                pass

        atexit.register(_cleanup_pidfile)
        # SIGTERM（如 away_guard 触发）也要走正常退出，让 atexit 清掉 pidfile
        import signal
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    con = None
    last_id = None
    pending = []
    last_event_at = None
    next_poll = time.time()
    try:
        con = _connect()
        last_id = _query_max(con)
        print(f"watch ready baseline={last_id} interval={args.interval}s merge_window={args.merge_window}s",
              file=sys.stderr, flush=True)
    except Exception as e:
        print(f"watch init error: {e}", file=sys.stderr, flush=True)

    def flush_pending():
        nonlocal pending, last_event_at
        if not pending:
            return
        # 一次性连续输出，Monitor 会把 200ms 内的多行合成一条通知
        for ev in pending:
            print(json.dumps(ev, ensure_ascii=False), flush=True)
        pending = []
        last_event_at = None

    while True:
        now = time.time()
        if now >= next_poll:
            try:
                if con is None:
                    con = _connect()
                    if last_id is None:
                        last_id = _query_max(con)
                rows = _query_new(con, last_id or 0)
                for rid, blob, dd in rows:
                    last_id = max(last_id or 0, int(rid))
                    try:
                        o = plistlib.loads(blob)
                    except Exception:
                        continue
                    req = o.get("req", {}) if isinstance(o, dict) else {}
                    usda = _decode_archive_dict(req.get("usda", b""))
                    ev = {
                        "wxid": usda.get("chatname") or usda.get("chatName"),
                        "timestamp": (float(dd) + APPLE_EPOCH_OFFSET) if dd else None,
                    }
                    try:
                        _persist_event(ev)
                    except Exception as pe:
                        print(f"watch persist error: {pe}", file=sys.stderr, flush=True)
                    pending.append(ev)
                    last_event_at = time.time()
            except sqlite3.OperationalError as e:
                print(f"watch db error: {e}", file=sys.stderr, flush=True)
                try:
                    if con:
                        con.close()
                except Exception:
                    pass
                con = None
            except Exception as e:
                print(f"watch error: {e}", file=sys.stderr, flush=True)
            finally:
                next_poll = time.time() + max(0.2, args.interval)

        now = time.time()
        if pending and (args.merge_window <= 0 or now - last_event_at >= args.merge_window):
            flush_pending()
        now = time.time()
        if pending and args.merge_window > 0:
            sleep_for = max(0.05, (last_event_at + args.merge_window) - now)
            sleep_for = min(sleep_for, max(0.05, next_poll - now))
        else:
            sleep_for = max(0.2, next_poll - now)
        time.sleep(max(0.05, sleep_for))


if __name__ == "__main__":
    main()
