"""本地预览：python tools/serve.py [端口=8730]，在 web/ 目录起一个静态服务，打印地址，PID 写到 web/.serve.pid。
停止：kill $(cat web/.serve.pid)。不能直接双击打开 index.html（浏览器不让 file:// 页面 fetch 帧数据）。"""
import http.server, os, pathlib, socketserver, sys
root = pathlib.Path(__file__).resolve().parents[1] / "web"
port = int(sys.argv[1]) if len(sys.argv) > 1 else 8730
os.chdir(root)
class S(http.server.ThreadingHTTPServer):
    request_queue_size = 128   # 默认 5：几个帧包同时拉时会被重置
    daemon_threads = True
class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def end_headers(self):
        self.send_header("Cache-Control", "no-store"); super().end_headers()
with S(("127.0.0.1", port), H) as server:
    (root / ".serve.pid").write_text(str(os.getpid()), encoding="utf-8")
    port = server.server_port
    print(f"打开 http://127.0.0.1:{port}/        （调试面板：http://127.0.0.1:{port}/?debug=1）", flush=True)
    server.serve_forever()
