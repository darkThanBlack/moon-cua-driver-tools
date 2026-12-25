"""Hermes 群机器人 HTTP API 客户端（仅标准库）。

契约见 hermes/API_CONTRACT.md：
- GET  {base}/healthz
- POST {base}/ask   Authorization: Bearer <token>
  入参 {"query": str, "session_id": str?}
  出参 {"ok": true, "answer": str, "session_id": str?}

所有函数不抛网络异常，统一返回结构化 dict：
  {"ok": true, ...} / {"ok": false, "error": <kind>, "detail": ..., "status": int|None}
error kind: config | connection | timeout | unauthorized | not_found | http_error | bad_response | bot_error
"""
import argparse
import json
import socket
import sys
import time
import urllib.error
import urllib.request

from .config import load_config

# 局域网直连：不走环境代理
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _fail(kind, detail, status=None):
    out = {"ok": False, "error": kind, "detail": str(detail)}
    if status is not None:
        out["status"] = status
    return out


def _request(method, url, token="", body=None, timeout=60.0):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.monotonic()
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as e:
        try:
            raw = e.read()
        except Exception:
            raw = b""
        return None, e.code, raw, int((time.monotonic() - t0) * 1000)
    except (socket.timeout, TimeoutError) as e:
        return None, None, f"timeout: {e}", int((time.monotonic() - t0) * 1000)
    except urllib.error.URLError as e:
        if isinstance(e.reason, (socket.timeout, TimeoutError)):
            return None, None, f"timeout: {e.reason}", int((time.monotonic() - t0) * 1000)
        return None, None, f"connection: {e.reason}", int((time.monotonic() - t0) * 1000)
    except OSError as e:
        return None, None, f"connection: {e}", int((time.monotonic() - t0) * 1000)
    return raw, status, raw, int((time.monotonic() - t0) * 1000)


def _parse_json(raw):
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return None


def _http_error(status, raw):
    payload = _parse_json(raw)
    detail = ""
    if isinstance(payload, dict):
        detail = payload.get("error") or payload.get("message") or ""
    if not detail:
        detail = (raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw))[:300]
    if status == 401:
        return _fail("unauthorized", detail or "token 缺失或无效", status)
    if status == 404:
        return _fail("not_found", detail or "接口不存在", status)
    return _fail("http_error", detail or f"HTTP {status}", status)


def _check_config(cfg, need_token):
    if not cfg["base_url"]:
        return _fail("config", "HERMES_BASE_URL 未配置（环境变量或 ~/.config/cua/hermes.json）")
    if not (cfg["base_url"].startswith("http://") or cfg["base_url"].startswith("https://")):
        return _fail("config", f"HERMES_BASE_URL 必须以 http:// 或 https:// 开头: {cfg['base_url']!r}")
    if need_token and not cfg["token"]:
        return _fail("config", "HERMES_TOKEN 未配置（环境变量或 ~/.config/cua/hermes.json）")
    return None


def _load():
    try:
        cfg = load_config()
    except ValueError as e:
        return None, _fail("config", e)
    return (cfg.base_url, cfg.token, cfg.timeout, cfg.session_id), None


def health(timeout=None):
    cfg, err = _load()
    if err:
        return err
    base_url, token, cfg_timeout, _ = cfg
    err = _check_config({"base_url": base_url, "token": token}, need_token=False)
    if err:
        return err
    parsed, status, raw, ms = _request("GET", f"{base_url}/healthz", token=token, timeout=timeout or min(cfg_timeout, 10.0))
    if status is None:
        return _fail("timeout" if str(raw).startswith("timeout") else "connection", raw)
    if status != 200:
        return _http_error(status, raw)
    payload = _parse_json(raw)
    if not isinstance(payload, dict):
        return _fail("bad_response", "healthz 返回非 JSON 对象", status)
    return {"ok": bool(payload.get("ok", True)), "status": status, "elapsed_ms": ms, "detail": payload}


def ask(query, session_id=None):
    if not isinstance(query, str) or not query.strip():
        return _fail("config", "query 不能为空")
    cfg, err = _load()
    if err:
        return err
    base_url, token, cfg_timeout, default_session = cfg
    err = _check_config({"base_url": base_url, "token": token}, need_token=True)
    if err:
        return err
    sid = session_id or default_session
    body = {"query": query}
    if sid:
        body["session_id"] = sid
    parsed, status, raw, ms = _request("POST", f"{base_url}/ask", token=token, body=body, timeout=cfg_timeout)
    if status is None:
        return _fail("timeout" if str(raw).startswith("timeout") else "connection", raw)
    if status != 200:
        return _http_error(status, raw)
    payload = _parse_json(raw)
    if not isinstance(payload, dict):
        return _fail("bad_response", "ask 返回非 JSON 对象", status)
    if payload.get("ok") is False:
        detail = payload.get("error") or payload.get("message") or payload.get("answer") or "bot 返回 ok=false"
        return _fail("bot_error", detail, status)
    answer = payload.get("answer")
    if not isinstance(answer, str):
        return _fail("bad_response", "ask 返回缺少字符串字段 answer", status)
    out = {"ok": True, "answer": answer, "elapsed_ms": ms}
    if payload.get("session_id"):
        out["session_id"] = str(payload["session_id"])
    elif sid:
        out["session_id"] = sid
    return out


def main(argv=None):
    p = argparse.ArgumentParser(prog="python3 -m hermes.client")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("health", help="GET /healthz")
    pa = sub.add_parser("ask", help="POST /ask")
    pa.add_argument("query")
    pa.add_argument("--session-id", default=None)
    args = p.parse_args(argv)

    result = health() if args.cmd == "health" else ask(args.query, args.session_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
