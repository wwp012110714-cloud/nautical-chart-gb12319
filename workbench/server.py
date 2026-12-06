# -*- coding: utf-8 -*-
"""AI 工作台 HTTP 服务(标准库, 无第三方依赖)。

端点:
  GET  /                 工作台 UI
  GET  /api/state        当前完整状态(JSON)
  GET  /api/events       Server-Sent Events 实时流
  POST /api/start        启动流程 {"incremental": bool}
  POST /api/stop         停止
  POST /api/decision     检查点决策 {"action","changes","feedback"}
  GET  /api/report       阶段成果汇总(JSON)

启动:  python workbench/server.py --port 8765
"""
from __future__ import print_function

import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from runner import wb


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, bytes):
            data = body
        else:
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False)
            data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:                            # noqa: BLE001
            return {}

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            p = os.path.join(HERE, "index.html")
            with open(p, "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif path == "/api/state":
            self._send(200, wb.snapshot())
        elif path == "/api/report":
            st = wb.snapshot()
            self._send(200, {"run_id": st["run_id"], "status": st["status"],
                             "stages": st["stages"], "feedback": st["feedback"],
                             "alerts": st["alerts"]})
        elif path == "/api/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = wb.subscribe()
            try:
                self.wfile.write(b"data: {\"event\":\"hello\"}\n\n")
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=15)
                        self.wfile.write(("data: " + msg + "\n\n").encode("utf-8"))
                    except Exception:                # queue.Empty
                        self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                wb.unsubscribe(q)
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        data = self._body()
        if path == "/api/start":
            ok, msg = wb.start(incremental=bool(data.get("incremental")))
            self._send(200, {"ok": ok, "message": msg})
        elif path == "/api/stop":
            self._send(200, {"ok": wb.stop(), "message": "已请求停止"})
        elif path == "/api/decision":
            ok, applied = wb.decide(data.get("action", "confirm"),
                                    data.get("changes"), data.get("feedback"))
            self._send(200, {"ok": ok, "applied": applied})
        else:
            self._send(404, {"error": "not found"})


def main():
    ap = argparse.ArgumentParser(description="海图制图工作流 AI 工作台")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://{args.host}:{args.port}/"
    print("[workbench] " + url)
    print("[workbench] Ctrl+C 退出")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[workbench] 已停止")
        srv.shutdown()


if __name__ == "__main__":
    main()
