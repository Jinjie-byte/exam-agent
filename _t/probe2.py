# -*- coding: utf-8 -*-
import json, os, sys, threading, time, subprocess
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, r"D:/生活/ccdd/exam-agent")
import typer

STATE = {}
class H(SimpleHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        STATE['last'] = self.rfile.read(n).decode('utf-8','replace')
        self.send_response(200); self.send_header('Content-Length','2')
        self.end_headers(); self.wfile.write(b'ok')
    def log_message(self, *a): pass

srv = ThreadingHTTPServer(('127.0.0.1', 8766), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

PROFILE = os.path.abspath('_probe_profile2')
p = subprocess.Popen([
    r"C:/Program Files/Google/Chrome/Application/chrome.exe",
    '--user-data-dir=' + PROFILE, '--no-first-run', '--no-default-browser-check',
    '--window-size=900,600', 'http://127.0.0.1:8766/probe.html'])
time.sleep(6)
hwnd = typer.foreground_hwnd()
print("前台:", repr(typer.foreground_title()))

# 先用鼠标点进 textarea（真实点击）
import ctypes
from ctypes import wintypes
user32 = ctypes.WinDLL('user32', use_last_error=True)
class RECT(ctypes.Structure):
    _fields_=[("l",ctypes.c_long),("t",ctypes.c_long),("r",ctypes.c_long),("b",ctypes.c_long)]
user32.GetWindowRect.argtypes=[ctypes.c_void_p, ctypes.POINTER(RECT)]
rc = RECT(); user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rc))
# textarea 大致在窗口左上 + (300, 200)
cx, cy = rc.l + 300, rc.t + 180
user32.SetCursorPos(cx, cy)
time.sleep(0.3)
user32.mouse_event(0x0002, 0,0,0,0)  # LEFTDOWN
user32.mouse_event(0x0004, 0,0,0,0)  # LEFTUP
time.sleep(1.0)
print("点击完成，位置", cx, cy)

print("键入 'int a=1;' ...")
typer.type_text("int a=1;", delay_ms=80, jitter_ms=0, strip=False,
                expect_hwnd=hwnd, humanize=False, newline_delay_ms=50)
time.sleep(1.5)

last = STATE.get('last')
if last:
    d = json.loads(last); lg = d['log']
    print("=== 事件统计 ===")
    print("keydown=%d keypress=%d keyup=%d input=%d" % (lg['keydown'],lg['keypress'],lg['keyup'],lg['input']))
    print("untrusted=%d keyCode229=%d code空=%d" % (lg['untrusted'],lg['keyCode229'],lg['codeEmpty']))
    print("codes:", lg['codes'][:12])
    print("keys :", lg['keys'][:12])
    print("输入框内容:", repr(d['value']))
    print("hasFocus:", d['focus'], "active:", repr(d['active']))
p.kill(); srv.shutdown()
