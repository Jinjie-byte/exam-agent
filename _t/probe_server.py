# -*- coding: utf-8 -*-
import json, os, sys, threading, time, subprocess
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, r"D:/生活/ccdd/exam-agent")
import typer

STATE = {}
class H(SimpleHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        STATE['last'] = self.rfile.read(n).decode('utf-8', 'replace')
        self.send_response(200); self.send_header('Content-Length','2')
        self.end_headers(); self.wfile.write(b'ok')
    def log_message(self, *a): pass

srv = ThreadingHTTPServer(('127.0.0.1', 8765), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
print("服务器已起")

PROFILE = os.path.abspath('_probe_profile')
url = 'http://127.0.0.1:8765/probe.html'
p = subprocess.Popen([
    r"C:/Program Files/Google/Chrome/Application/chrome.exe",
    '--user-data-dir=' + PROFILE, '--no-first-run', '--no-default-browser-check',
    '--window-size=900,600', url])
time.sleep(6)
hwnd = typer.foreground_hwnd()
print("前台:", repr(typer.foreground_title()))
if not hwnd:
    print("无前台窗口"); p.kill(); srv.shutdown(); sys.exit(1)

print("键入 'int a=1;' ...")
typer.type_text("int a=1;", delay_ms=80, jitter_ms=0, strip=False,
                expect_hwnd=hwnd, humanize=False, newline_delay_ms=50)
time.sleep(1.5)

last = STATE.get('last')
if last:
    d = json.loads(last)
    lg = d['log']
    print("=== 事件统计 ===")
    print("keydown=%d keypress=%d keyup=%d beforeinput=%d input=%d"
          % (lg['keydown'], lg['keypress'], lg['keyup'], lg['beforeinput'], lg['input']))
    print("untrusted=%d keyCode229=%d code空=%d key空=%d"
          % (lg['untrusted'], lg['keyCode229'], lg['codeEmpty'], lg['keyEmpty']))
    print("codes:", lg['codes'][:20])
    print("keys :", lg['keys'][:20])
    print("时间戳间隔:", [lg['dts'][i+1]-lg['dts'][i] for i in range(len(lg['dts'])-1)][:20])
    print("输入框内容:", repr(d['value']))
    print("hasFocus:", d['focus'], "active:", d['active'])
else:
    print("没收到回报")

p.kill(); srv.shutdown()
