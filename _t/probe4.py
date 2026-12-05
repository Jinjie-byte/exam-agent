# -*- coding: utf-8 -*-
"""对照：真实虚拟键码通道的 code 字段是否正常。"""
import json, os, sys, threading, time, subprocess, ctypes
from ctypes import wintypes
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

srv = ThreadingHTTPServer(('127.0.0.1', 8768), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

PROFILE = os.path.abspath('_probe_profile4')
p = subprocess.Popen([
    r"C:/Program Files/Google/Chrome/Application/chrome.exe",
    '--user-data-dir='+PROFILE,'--no-first-run','--no-default-browser-check',
    '--window-size=900,600','http://127.0.0.1:8768/probe.html'])
time.sleep(6)
hwnd = typer.foreground_hwnd()
print("前台:", repr(typer.foreground_title()), hwnd)

user32 = ctypes.WinDLL('user32', use_last_error=True)
class RECT(ctypes.Structure):
    _fields_=[("l",ctypes.c_long),("t",ctypes.c_long),("r",ctypes.c_long),("b",ctypes.c_long)]
user32.GetWindowRect.argtypes=[ctypes.c_void_p, ctypes.POINTER(RECT)]
rc = RECT(); user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rc))
user32.SetCursorPos(rc.l+300, rc.t+180); time.sleep(0.4)
user32.mouse_event(0x0002,0,0,0,0); time.sleep(0.05); user32.mouse_event(0x0004,0,0,0,0)
time.sleep(1.2)
print("聚焦后前台:", typer.foreground_hwnd() == hwnd)

class KI(ctypes.Structure):
    _fields_=[("wVk",wintypes.WORD),("wScan",wintypes.WORD),
              ("dwFlags",wintypes.DWORD),("time",wintypes.DWORD),
              ("dwExtraInfo",ctypes.c_ulonglong)]
class IU(ctypes.Union): _fields_=[("ki",KI)]
class IN(ctypes.Structure): _fields_=[("type",wintypes.DWORD),("u",IU)]
user32.SendInput.argtypes=[wintypes.UINT, ctypes.POINTER(IN), ctypes.c_int]

def real_key(vk, scan):
    down = IN(1, IU(ki=KI(vk, scan, 0, 0, 0)))
    up   = IN(1, IU(ki=KI(vk, scan, 0x0002, 0, 0)))
    arr = (IN*2)(down, up)
    return user32.SendInput(2, arr, ctypes.sizeof(IN))

print("敲真实键码 'a','b' ...")
print("send a:", real_key(0x41, 0x1E)); time.sleep(0.15)
print("send b:", real_key(0x42, 0x30)); time.sleep(0.15)
time.sleep(1.6)

last = STATE.get('last')
if last:
    d = json.loads(last); lg = d['log']
    print("=== 真实键码通道 ===")
    print("keydown=%d keyup=%d code空=%d untrusted=%d" % (lg['keydown'],lg['keyup'],lg['codeEmpty'],lg['untrusted']))
    print("codes:", lg['codes'])
    print("keys :", lg['keys'])
    print("输入框:", repr(d['value']))
    print("hasFocus:", d['focus'], "active:", repr(d['active']))
else:
    print("无回报")
p.kill(); srv.shutdown()
