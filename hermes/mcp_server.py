"""cua-hermes：把 Hermes 群机器人 HTTP API 暴露为 MCP 工具（stdio JSON-RPC 2.0，行分隔）。

只依赖标准库。stdout 仅用于协议输出，日志走 stderr。

工具：
- hermes_health  检查 API 可达性/鉴权
- hermes_ask     向「智能产品经理」Hermes 机器人提问，返回 answer（可带 session_id 多轮）

本地联调：
  python3 -m hermes.mcp_server
"""
import json
import sys
import traceback
from pathlib import Path

if __package__ in (None, ""):  # 允许 python3 /path/to/hermes/mcp_server.py 直接启动
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hermes import client  # noqa: E402

SERVER_NAME = "cua-hermes"
SERVER_VERSION = "0.1.0"
DEFAULT_PROTOCOL = "2024-11-05"

TOOLS = [
    {
        "name": "hermes_health",
        "description": "检查钉钉「智能产品经理」Hermes 机器人的局域网 HTTP API 是否可达且 token 有效（GET /healthz）。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "hermes_ask",
        "description": (
            "向钉钉群「小麦助教智能产品经理」里的「智能产品经理」Hermes 机器人提问（POST /ask），"
            "同步返回 answer。需要配置 HERMES_BASE_URL 与 HERMES_TOKEN。"
            "传同一个 session_id 可做多轮追问。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "要问机器人的问题"},
                "session_id": {"type": "string", "description": "可选，多轮会话 id；不传则新会话"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
]


def _log(msg):
    print(f"[cua-hermes] {msg}", file=sys.stderr, flush=True)


def _text_result(result, is_error):
    return {
        "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
        "isError": bool(is_error),
    }


def _call_tool(name, arguments):
    arguments = arguments if isinstance(arguments, dict) else {}
    if name == "hermes_health":
        return _text_result(client.health(), False)
    if name == "hermes_ask":
        query = arguments.get("query")
        if not isinstance(query, str) or not query.strip():
            return _text_result({"ok": False, "error": "bad_params", "detail": "缺少字符串参数 query"}, True)
        session_id = arguments.get("session_id")
        if session_id is not None and not isinstance(session_id, str):
            return _text_result({"ok": False, "error": "bad_params", "detail": "session_id 必须是字符串"}, True)
        result = client.ask(query, session_id=session_id or None)
        return _text_result(result, not result.get("ok"))
    return _text_result({"ok": False, "error": "unknown_tool", "detail": f"未知工具: {name}"}, True)


def handle_message(msg):
    """处理单条 JSON-RPC 消息；返回 response dict 或 None（通知）。"""
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    method = msg.get("method")
    has_id = "id" in msg
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    if not isinstance(method, str):
        if has_id:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32600, "message": "Invalid Request"}}
        return None

    if not has_id:  # 通知，不回包
        return None

    if method == "initialize":
        pv = params.get("protocolVersion") if isinstance(params, dict) else None
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": pv if isinstance(pv, str) and pv else DEFAULT_PROTOCOL,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        if not isinstance(params, dict):
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": "Invalid params"}}
        name = params.get("name")
        names = {t["name"] for t in TOOLS}
        if name not in names:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": f"Unknown tool: {name}"}}
        try:
            result = _call_tool(name, params.get("arguments"))
        except Exception as e:  # 兜底：工具异常也返回结果而不是断连接
            _log(f"tool {name} raised: {e}\n{traceback.format_exc()}")
            result = _text_result({"ok": False, "error": "exception", "detail": str(e)}, True)
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main():
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    _log("started (newline-delimited JSON-RPC over stdio)")
    for raw_line in stdin:
        line = raw_line.decode("utf-8", "replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            try:
                resp = handle_message(msg)
            except Exception as e:
                _log(f"handler error: {e}\n{traceback.format_exc()}")
                resp = {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                        "error": {"code": -32603, "message": f"Internal error: {e}"}}
        if resp is not None:
            stdout.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
            stdout.flush()
    _log("stdin closed, exiting")


if __name__ == "__main__":
    main()
