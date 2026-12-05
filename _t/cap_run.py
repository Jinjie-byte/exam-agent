# -*- coding: utf-8 -*-
"""在真实 Chrome 里跑探测页，看纯网页能读到多少系统信息。"""
import json, os, sys, threading, time, subprocess
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

STATE = {}
class H(SimpleHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        STATE['last'] = self.rfile.read(n).decode('utf-8', 'replace')
        self.send_response(200); self.send_header('Content-Length', '2')
        self.end_headers(); self.wfile.write(b'ok')
    def log_message(self, *a): pass

srv = ThreadingHTTPServer(('127.0.0.1', 8791), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
print("服务器已起 http://127.0.0.1:8791")

PROFILE = os.path.abspath('_cap_profile')
p = subprocess.Popen([
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    '--user-data-dir=' + PROFILE, '--no-first-run', '--no-default-browser-check',
    '--window-size=1000,800', 'http://127.0.0.1:8791/cap.html'])
print("等待页面采集（8 秒）...")
time.sleep(8)

last = STATE.get('last')
if last:
    d = json.loads(last)
    print("\n" + "=" * 70)
    print("纯网页（无插件、无客户端）在你的 Chrome 里实际读到的东西：")
    print("=" * 70)
    for k, v in d.items():
        print("%-42s %s" % (k, v))
else:
    print("没收到回报")

p.kill(); srv.shutdown()
