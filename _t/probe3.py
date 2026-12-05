# -*- coding: utf-8 -*-
"""对照实验：SendInput 虚拟键码通道 vs Unicode 通道，看 code 字段差异。"""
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

srv = ThreadingHTTPServer(('127.0.0.1', 8767), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

PROFILE = os.path.abspath('_probe_profile3')
p = subprocess.Popen([
    r"C:/Program Files/Google/Chrome/Application/chrome.exe",
    '--user-data-dir='+PROFILE,'--no-first-run','--no-default-browser-check',
    '--window-size=900,600','http://127.0.0.1:8767/probe.html'])
time.sleep(6)
hwnd = typer.foreground_hwnd()

user32 = ctypes.WinDLL('user32', use_last_error=True)
class RECT(ctypes.Structure):
    _fields_=[("l",ctypes.c_long),("t",ctypes.c_long),("r",ctypes.c_long),("b",ctypes.c_long)]
user32.GetWindowRect.argtypes=[ctypes.c_void_p, ctypes.POINTER(RECT)]
rc = RECT(); user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rc))
user32.SetCursorPos(rc.l+300, rc.t+180); time.sleep(0.3)
user32.mouse_event(0x0002,0,0,0,0); user32.mouse_event(0x0004,0,0,0,0)
time.sleep(1.0)

# 方案B：用真实虚拟键码敲 "ab"（带 scan code，模拟物理键盘）
VK = {'a': 0x41, 'b': 0x42}
SCAN = {'a': 0x1E, 'b': 0x30}
import ctypes as C
from ctypes import wintypes
def send_real_key(vk, scan):
    class KI(C.Structure):
        _fields_=[("wVk",wintypes.WORD),("wScan",wintypes.WORD),
                  ("dwFlags",wintypes.DWORD),("time",wintypes.DWORD),
                  ("dwExtraInfo",C.c_ulonglong)]
    class IU(C.Union): _fields_=[("ki",KI)]
    class IN(C.Structure): _fields_=[("type",wintypes.DWORD),("u",IU)]
    down = IN(1, IU(ki=KI(vk, scan, 0, 0, 0)))
    up   = IN(1, IU(ki=KI(vk, scan, 0x0002, 0, 0)))
    arr = (IN*2)(down, up)
    user32.SendInput(2, arr, C.sizeof(IN))

print("方案B：真实虚拟键码 + scan code 敲 'ab'")
time.sleep(1.2)  # 等上一轮回报清空
send_real_key(VK['a'], SCAN['a']); time.sleep(0.12)
send_real_key(VK['b'], SCAN['b']); time.sleep(0.12)
time.sleep(1.5)

last = STATE.get('last')
if last:
    d = json.loads(last); lg = d['log']
    print("=== 方案B（真实键码）===")
    print("keydown=%d keyup=%d code空=%d untrusted=%d" % (lg['keydown'],lg['keyup'],lg['codeEmpty'],lg['untrusted']))
    print("codes:", lg['codes'])
    print("keys :", lg['keys'])
    print("输入框:", repr(d['value']))
p.kill(); srv.shutdown()
