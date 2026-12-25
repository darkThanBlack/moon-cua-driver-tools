# Hermes 群机器人 HTTP API 契约（给王苏阳 / Hermes 实现）

目的：让本机 agent 通过局域网 HTTP 调用钉钉群「小麦助教智能产品经理」里的「智能产品经理」Hermes 机器人。
只要求两个接口，返回 JSON，UTF-8。

## 1. 鉴权与部署

- 所有 `/ask` 请求带 `Authorization: Bearer <token>`（`/healthz` 也建议校验）。
- 监听内网地址（如 `0.0.0.0:8787` 或固定内网 IP），**不要暴露到公网**；机器保持常开/不休眠。
- 建议同步等待回复，正常 5–30s 内返回，最长不超过 60s（客户端默认超时 60s）。
- token 通过环境变量配置（如 `HERMES_API_TOKEN`），不要写进代码仓库。

## 2. `GET /healthz`

无需请求体。返回 `200`：

```json
{"ok": true, "service": "hermes-product-bot", "version": "0.1.0"}
```

## 3. `POST /ask`

请求头：`Authorization: Bearer <token>`、`Content-Type: application/json`

请求体：

```json
{"query": "介绍一下智能产品经理这个机器人能做什么", "session_id": "可选"}
```

- `query`：必填，字符串。
- `session_id`：可选；同一个 `session_id` 表示多轮追问，不传则由服务端新开会话。

成功 `200`：

```json
{"ok": true, "answer": "……", "session_id": "sess-xxxx"}
```

- `answer`：必填字符串；`session_id`：必填（服务端生成的会话标识，客户端会原样带回来）。

机器人自身处理失败（上游模型超时等）同样返回 `200`：

```json
{"ok": false, "error": "模型调用超时"}
```

鉴权失败 `401`：`{"ok": false, "error": "unauthorized"}`
数据库/会话不存在等其他错误：`400/404/5xx` + `{"ok": false, "error": "..."}`

## 4. curl 自测

```bash
curl -s http://<内网IP>:8787/healthz -H "Authorization: Bearer $TOKEN"
curl -s -X POST http://<内网IP>:8787/ask \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"query":"你好，介绍一下你自己"}'
```

## 5. 最小参考实现（标准库，可直接让 Hermes 改成调用现有 ask(query, session_id)）

```python
import json, os, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ["HERMES_API_TOKEN"]
SESSIONS = {}  # session_id -> 你的会话对象/历史

def handle_ask(query, session_id):  # 替换为实际调用 Hermes 的逻辑，返回 answer 字符串
    raise NotImplementedError

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authed(self):
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._send(401, {"ok": False, "error": "unauthorized"})
            return False
        return True

    def do_GET(self):
        if self.path == "/healthz":
            self._send(200, {"ok": True, "service": "hermes-product-bot", "version": "0.1.0"})
        else:
            self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if self.path != "/ask":
            self._send(404, {"ok": False, "error": "not found"})
            return
        if not self._authed():
            return
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            query = body.get("query")
            if not isinstance(query, str) or not query.strip():
                raise ValueError("query required")
        except Exception as e:
            self._send(400, {"ok": False, "error": str(e)})
            return
        sid = body.get("session_id") or uuid.uuid4().hex[:12]
        SESSIONS.setdefault(sid, [])
        try:
            answer = handle_ask(query, sid)
            self._send(200, {"ok": True, "answer": answer, "session_id": sid})
        except Exception as e:
            self._send(200, {"ok": False, "error": str(e)})

if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8787"))), Handler).serve_forever()
```

## 6. 本机配置方式

任选其一：

- 环境变量：`HERMES_BASE_URL=http://<内网IP>:8787`、`HERMES_TOKEN=<token>`（可选 `HERMES_TIMEOUT=60`、`HERMES_SESSION_ID=xxx`）
- 配置文件 `~/.config/cua/hermes.json`：

```json
{"base_url": "http://<内网IP>:8787", "token": "<token>", "timeout": 60}
```

拿到地址后本机可直接验证（不需要先登记 MCP）：

```bash
cd ~/st/cua
HERMES_BASE_URL=http://<内网IP>:8787 HERMES_TOKEN=<token> python3 -m hermes.client health
HERMES_BASE_URL=http://<内网IP>:8787 HERMES_TOKEN=<token> python3 -m hermes.client ask "你好"
```

拿到地址后可登记为 MCP（示例，环境变量也可省略改用配置文件）：

```bash
claude mcp add cua-hermes -e HERMES_BASE_URL=http://<内网IP>:8787 -e HERMES_TOKEN=<token> -- python3 ~/st/cua/hermes/mcp_server.py
```
