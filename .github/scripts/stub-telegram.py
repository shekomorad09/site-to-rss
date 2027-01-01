#!/usr/bin/env python3
"""Trial-only stub Telegram Bot API server (chained loop trial, 9 Dec 2026).

Loopback only, stdlib only. Answers getUpdates with ONE canned update
(a /list message from chat 111) on the first call and [] afterwards,
records sendMessage calls, and sleeps up to 5 s on empty long-polls so
the trial loop paces like a real long-poll instead of spinning.

Usage: stub-telegram.py [port]   (default 18099)
GET / is a readiness probe. Never used outside trial mode; the loop
points at it via TELEGRAM_API_BASE_URL with a dummy token.
"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CANNED = [{"update_id": 9000001,
           "message": {"chat": {"id": 111}, "text": "/list"}}]


class StubState:
    def __init__(self):
        self.lock = threading.Lock()
        self.get_updates_calls = 0
        self.sent = []


STATE = StubState()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send_json(self, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send_json({"ok": True, "result": "stub-telegram ready"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            params = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            params = {}
        method = self.path.rsplit("/", 1)[-1]
        if method == "getUpdates":
            with STATE.lock:
                STATE.get_updates_calls += 1
                call_no = STATE.get_updates_calls
            if call_no == 1:
                print("stub: getUpdates #1 -> canned update 9000001",
                      flush=True)
                self._send_json({"ok": True, "result": list(CANNED)})
                return
            timeout = params.get("timeout") or 0
            try:
                timeout = float(timeout)
            except (TypeError, ValueError):
                timeout = 0
            time.sleep(min(timeout, 5))
            self._send_json({"ok": True, "result": []})
            return
        if method == "sendMessage":
            with STATE.lock:
                STATE.sent.append(params)
            # Public log: never print chat id or message/card text.
            print(f"stub: sendMessage recorded "
                  f"(text {len(str(params.get('text') or ''))} chars)",
                  flush=True)
            self._send_json({"ok": True,
                             "result": {"message_id": len(STATE.sent)}})
            return
        if method in ("answerCallbackQuery", "sendPhoto"):
            self._send_json({"ok": True, "result": True})
            return
        self._send_json({"ok": False, "error_code": 404,
                         "description": "stub: unknown method " + method})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18099
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"stub-telegram: listening on 127.0.0.1:{port}", flush=True)
    server.serve_forever()
