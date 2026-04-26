#!/usr/bin/env python3
"""中国象棋 AI 服务器 - Pikafish NNUE（每个请求独立进程，防止状态污染）"""
import http.server
import json
import os
import signal
import subprocess
import sys
import time

DIR = os.path.dirname(os.path.abspath(__file__))
ENG = os.path.join(DIR, "pikafish")
NNUE = os.path.join(DIR, "pikafish.nnue")
HTML = os.path.join(DIR, "象棋.html")
PORT = 8101


def best_move(fen=None, depth=20, movetime_ms=4000):
    """每次调用启动独立引擎进程，彻底避免状态污染"""
    try:
        proc = subprocess.Popen(
            [ENG],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1
        )

        def cmd(text):
            proc.stdin.write(text + "\n")
            proc.stdin.flush()

        def read_until(pattern, timeout_ms=5000):
            start = time.time()
            while (time.time() - start) * 1000 < timeout_ms:
                try:
                    line = proc.stdout.readline()
                except:
                    break
                if not line:
                    continue
                line = line.strip()
                if pattern in line:
                    return True
            return False

        # 初始化
        cmd("uci")
        if not read_until("uciok"):
            proc.kill()
            return ""

        cmd(f"setoption name EvalFile value {NNUE}")
        cmd("isready")
        if not read_until("readyok"):
            proc.kill()
            return ""

        # 设置局面
        if fen:
            cmd(f"position fen {fen}")
        else:
            cmd("position startpos")

        # 搜索
        cmd(f"go depth {depth} movetime {movetime_ms}")

        best = ""
        start = time.time()
        timeout = max(movetime_ms / 1000 + 3, 10)

        while (time.time() - start) < timeout:
            try:
                line = proc.stdout.readline()
            except:
                break
            if not line:
                continue
            line = line.strip()
            if line.startswith("bestmove"):
                parts = line.split()
                if len(parts) >= 2 and parts[1] != "(none)":
                    best = parts[1]
                break

        # 清理
        try:
            cmd("quit")
            proc.wait(2)
        except:
            proc.kill()
        return best

    except Exception as e:
        print(f"  Error in best_move: {e}")
        try:
            proc.kill()
        except:
            pass
        return ""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            with open(HTML, "r", encoding="utf-8") as f:
                self.wfile.write(f.read().encode("utf-8"))
        elif self.path == "/ai":
            self._handle_ai()
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        return self.do_GET()

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

    def _handle_ai(self):
        try:
            content_len = int(self.headers.get("Content-Length", 0))
            fen = ""
            if content_len > 0:
                raw = self.rfile.read(content_len).decode("utf-8").strip()
                data = json.loads(raw)
                fen = data.get("fen", "")

            best = best_move(fen if fen else None, depth=16, movetime_ms=3000)

            if best:
                print(f"  AI: {best}")
            else:
                print("  AI: none")

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps({"best": best or ""}).encode("utf-8"))
        except Exception as e:
            print(f"  Error: {e}")
            import traceback
            traceback.print_exc()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps({"best": ""}).encode("utf-8"))

    def log_message(self, fmt, *args):
        print(f"[{self.address_string()}] {fmt % args}")


def cleanup(sig, frame):
    sys.exit(0)


if __name__ == "__main__":
    print(f"\n  🀄️ 中国象棋 AI 服务器 (按需启动)")
    print(f"  🔗 http://localhost:{PORT}")
    print(f"  🧠 引擎: Pikafish NNUE (独立进程，深度16)")
    print(f"  ⚡ Ctrl+C 停止\n")

    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)

    server = http.server.HTTPServer(("0.0.0.0", PORT), Handler)
    server.serve_forever()
