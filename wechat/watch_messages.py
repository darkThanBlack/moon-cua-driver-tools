"""轮询 macOS 通知中心数据库，输出新的微信通知事件（JSON Lines）。

只做检测与打印；不操作界面、不发送消息。
"""
import argparse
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
    """追加写入总表 events.jsonl 与该 chatname 的分文件 chats/<chat>.jsonl。"""
    line = json.dumps(ev, ensure_ascii=False) + "\n"
    for p in paths.messages_paths(ev.get("chatname")):
        if p is None:
            continue
        with p.open("a", encoding="utf-8") as f:
            f.write(line)
            f.flush()



def _connect():
    return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=7.0)
    args = ap.parse_args()

    con = None
    last_id = None
    try:
        con = _connect()
        last_id = _query_max(con)
        print(f"watch ready baseline={last_id} interval={args.interval}s", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"watch init error: {e}", file=sys.stderr, flush=True)

    while True:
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
                    "rec_id": int(rid),
                    "timestamp": (float(dd) + APPLE_EPOCH_OFFSET) if dd else None,
                    "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(dd) + APPLE_EPOCH_OFFSET)) if dd else None,
                    "chatname": usda.get("chatname") or usda.get("chatName"),
                    "unique_id": usda.get("unique_id") or usda.get("uniqueId"),
                    "body": req.get("body"),
                }
                try:
                    _persist_event(ev)
                except Exception as pe:
                    print(f"watch persist error: {pe}", file=sys.stderr, flush=True)
                print(json.dumps(ev, ensure_ascii=False), flush=True)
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
        time.sleep(max(0.2, args.interval))


if __name__ == "__main__":
    main()
