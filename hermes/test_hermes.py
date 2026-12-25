"""hermes 客户端 + MCP server 离线测试（本地 stub HTTP server，无外部依赖）。

运行：python3 -m unittest hermes.test_hermes -v
"""
import http.server
import json
import os
import socketserver
import subprocess
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hermes import client, mcp_server  # noqa: E402

TOKEN = "test-token-123"


class _Stub(http.server.BaseHTTPRequestHandler):
    mode = "ok"
    last = {}

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/healthz":
            self._send(200, {"ok": True, "service": "hermes-product-bot"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(n)
        type(self).last = {"path": self.path, "auth": self.headers.get("Authorization"), "body": json.loads(raw or b"{}")}
        if self.path != "/ask":
            self._send(404, {"error": "not found"})
            return
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._send(401, {"ok": False, "error": "unauthorized"})
            return
        mode = type(self).mode
        if mode == "ok":
            body = type(self).last["body"]
            sid = body.get("session_id") or "sess-new-1"
            self._send(200, {"ok": True, "answer": f"echo:{body.get('query')}", "session_id": sid})
        elif mode == "bot_error":
            self._send(200, {"ok": False, "error": "模型超时"})
        elif mode == "bad_json":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"not json")
        elif mode == "500":
            self._send(500, {"error": "boom"})
        elif mode == "slow":
            import time
            time.sleep(1.5)
            self._send(200, {"ok": True, "answer": "late"})


class _Server:
    def __enter__(self):
        socketserver.TCPServer.allow_reuse_address = True
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"


class ClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = _Server().__enter__()
        cls.tmp = Path(os.environ.get("TMPDIR", "/tmp")) / f"cua-hermes-test-{os.getpid()}.json"
        cls._old_env = {k: os.environ.get(k) for k in ("HERMES_BASE_URL", "HERMES_TOKEN", "HERMES_TIMEOUT", "HERMES_CONFIG")}
        os.environ["HERMES_CONFIG"] = str(cls.tmp)  # 不读用户真实配置
        os.environ["HERMES_BASE_URL"] = cls.srv.url
        os.environ["HERMES_TOKEN"] = TOKEN
        os.environ["HERMES_TIMEOUT"] = "5"

    @classmethod
    def tearDownClass(cls):
        cls.srv.__exit__()
        try:
            cls.tmp.unlink()
        except FileNotFoundError:
            pass
        for k, v in cls._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def setUp(self):
        _Stub.mode = "ok"
        _Stub.last = {}
        try:
            self.tmp.unlink()
        except FileNotFoundError:
            pass
        os.environ["HERMES_BASE_URL"] = self.srv.url
        os.environ["HERMES_TOKEN"] = TOKEN

    def test_health_ok(self):
        r = client.health()
        self.assertTrue(r["ok"])
        self.assertEqual(r["status"], 200)

    def test_ask_ok(self):
        r = client.ask("你好")
        self.assertTrue(r["ok"])
        self.assertEqual(r["answer"], "echo:你好")
        self.assertEqual(r["session_id"], "sess-new-1")
        self.assertEqual(_Stub.last["auth"], f"Bearer {TOKEN}")
        self.assertEqual(_Stub.last["body"], {"query": "你好"})

    def test_ask_with_session(self):
        r = client.ask("追问", session_id="sess-42")
        self.assertTrue(r["ok"])
        self.assertEqual(_Stub.last["body"], {"query": "追问", "session_id": "sess-42"})
        self.assertEqual(r["session_id"], "sess-42")

    def test_ask_bad_token(self):
        os.environ["HERMES_TOKEN"] = "wrong"
        r = client.ask("x")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "unauthorized")
        self.assertEqual(r["status"], 401)

    def test_ask_missing_token(self):
        os.environ.pop("HERMES_TOKEN", None)
        r = client.ask("x")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "config")

    def test_missing_base_url(self):
        os.environ.pop("HERMES_BASE_URL", None)
        r = client.health()
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "config")

    def test_bot_error(self):
        _Stub.mode = "bot_error"
        r = client.ask("x")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "bot_error")

    def test_bad_response(self):
        _Stub.mode = "bad_json"
        r = client.ask("x")
        self.assertEqual(r["error"], "bad_response")

    def test_http_500(self):
        _Stub.mode = "500"
        r = client.ask("x")
        self.assertEqual(r["error"], "http_error")
        self.assertEqual(r["status"], 500)

    def test_timeout(self):
        _Stub.mode = "slow"
        os.environ["HERMES_TIMEOUT"] = "0.3"
        r = client.ask("x")
        self.assertEqual(r["error"], "timeout")

    def test_connection_refused(self):
        os.environ["HERMES_BASE_URL"] = "http://127.0.0.1:1"
        r = client.ask("x")
        self.assertEqual(r["error"], "connection")

    def test_config_file(self):
        os.environ.pop("HERMES_BASE_URL", None)
        os.environ.pop("HERMES_TOKEN", None)
        self.tmp.write_text(json.dumps({"base_url": self.srv.url, "token": TOKEN}), encoding="utf-8")
        r = client.ask("来自配置")
        self.assertTrue(r["ok"])

    def test_empty_query(self):
        r = client.ask("  ")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "config")


class McpServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _Stub.mode = "ok"
        cls.srv = _Server().__enter__()
        env = dict(os.environ)
        env["HERMES_BASE_URL"] = cls.srv.url
        env["HERMES_TOKEN"] = TOKEN
        env["HERMES_CONFIG"] = str(Path(os.environ.get("TMPDIR", "/tmp")) / "cua-hermes-no-such-config.json")
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "hermes.mcp_server"],
            cwd=str(ROOT), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )

    @classmethod
    def tearDownClass(cls):
        cls.proc.stdin.close()
        cls.proc.wait(timeout=5)
        cls.srv.__exit__()

    def _rpc(self, msg):
        self.proc.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
        self.proc.stdin.flush()
        if "id" not in msg:
            return None
        line = self.proc.stdout.readline()
        return json.loads(line.decode("utf-8"))

    def test_flow(self):
        r = self._rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
        self.assertEqual(r["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(r["result"]["serverInfo"]["name"], "cua-hermes")
        self.assertIsNone(self._rpc({"jsonrpc": "2.0", "method": "notifications/initialized"}))

        r = self._rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in r["result"]["tools"]]
        self.assertEqual(names, ["hermes_health", "hermes_ask"])

        r = self._rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "hermes_health", "arguments": {}}})
        payload = json.loads(r["result"]["content"][0]["text"])
        self.assertTrue(payload["ok"])
        self.assertFalse(r["result"]["isError"])

        r = self._rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                       "params": {"name": "hermes_ask", "arguments": {"query": "介绍一下", "session_id": "abc"}}})
        payload = json.loads(r["result"]["content"][0]["text"])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["answer"], "echo:介绍一下")
        self.assertEqual(_Stub.last["body"], {"query": "介绍一下", "session_id": "abc"})

        r = self._rpc({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "hermes_ask", "arguments": {}}})
        self.assertTrue(r["result"]["isError"])

        r = self._rpc({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "nope", "arguments": {}}})
        self.assertEqual(r["error"]["code"], -32602)

        r = self._rpc({"jsonrpc": "2.0", "id": 7, "method": "nope"})
        self.assertEqual(r["error"]["code"], -32601)


if __name__ == "__main__":
    unittest.main()
