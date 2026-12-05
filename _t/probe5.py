# -*- coding: utf-8 -*-
"""对照：typer 的 send_vk（虚拟键码通道）能否产生正确的 code 字段。"""
import json, os, sys, threading, time, subprocess, ctypes
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, r"D:/生活/ccdd/exam-agent")
import typer

STATE = {}
class H(SimpleHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get('Content-Length',0))
        STATE['last'] = self.rfile.read(n).decode('utf-8','replace')
        self.send_response(200); self.send_header('Content-Length','2')
        self.end_headers(); self.wfile.write(b'ok')
    def log_message(self,*a): pass

srv = ThreadingHTTPServer(('127.0.0.1', 8769), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

PROFILE = os.path.abspath('_probe_profile5')
p = subprocess.Popen([
    r"C:/Program Files/Google/Chrome/Application/chrome.exe",
    '--user-data-dir='+PROFILE,'--no-first-run','--no-default-browser-check',
    '--window-size=900,600','http://127.0.0.1:8769/probe.html'])
time.sleep(6)
hwnd = typer.foreground_hwnd()

user32 = ctypes.WinDLL('user32', use_last_error=True)
class RECT(ctypes.Structure):
    _fields_=[("l",ctypes.c_long),("t",ctypes.c_long),("r",ctypes.c_long),("b",ctypes.c_long)]
user32.GetWindowRect.argtypes=[ctypes.c_void_p, ctypes.POINTER(RECT)]
rc = RECT(); user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rc))
user32.SetCursorPos(rc.l+300, rc.t+180); time.sleep(0.4)
user32.mouse_event(0x0002,0,0,0,0); time.sleep(0.05); user32.mouse_event(0x0004,0,0,0,0)
time.sleep(1.2)

print("用 typer.send_vk 敲 A(0x41) B(0x42) ...")
print("A:", typer.send_vk(0x41)); time.sleep(0.2)
print("B:", typer.send_vk(0x42)); time.sleep(0.2)
time.sleep(1.6)

last = STATE.get('last')
if last:
    d = json.loads(last); lg = d['log']
    print("=== send_vk 虚拟键码通道 ===")
    print("keydown=%d keyup=%d code空=%d untrusted=%d" % (lg['keydown'],lg['keyup'],lg['codeEmpty'],lg['untrusted']))
    print("codes:", lg['codes'])
    print("keys :", lg['keys'])
    print("输入框:", repr(d['value']))
p.kill(); srv.shutdown()
