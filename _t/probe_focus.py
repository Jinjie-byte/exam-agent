# -*- coding: utf-8 -*-
"""
实测：完整链路（截图 → 真实 DSH 运行 → 键入）会不会触发
「页面失去焦点 / 鼠标离开答题页」这类切屏判定。

监控三件事：
  1. 页面侧：blur / focus / visibilitychange / mouseleave / hasFocus 轮询
  2. 系统侧：前台窗口句柄是否变化（50ms 轮询）
  3. 系统侧：是否冒出新的可见窗口（DSH 是 Electron，可能弹窗）

结果落文件。
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import dsh_client     # noqa: E402
import exam_agent as ea  # noqa: E402
import typer          # noqa: E402

OUT = []
def log(s):
    OUT.append(s)

STATE = {}

os.chdir(HERE)          # 让 SimpleHTTPRequestHandler 从 _t/ 提供 focus.html


class H(SimpleHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        STATE['last'] = self.rfile.read(n).decode('utf-8', 'replace')
        self.send_response(200)
        self.send_header('Content-Length', '2')
        self.end_headers()
        self.wfile.write(b'ok')

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(('127.0.0.1', 8771), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

user32 = ctypes.WinDLL('user32', use_last_error=True)
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetWindowTextW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p,
                                            ctypes.POINTER(wintypes.DWORD)]
user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]

# ---- 系统侧监控线程 ----
MON = {'fg_changes': [], 'new_windows': [], 'stop': False, 'fg0': None}
WNDENUM = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)


def visible_windows():
    res = []

    def cb(h, l):
        if user32.IsWindowVisible(ctypes.c_void_p(h)):
            b = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(ctypes.c_void_p(h), b, 256)
            if b.value.strip():
                res.append((h, b.value))
        return True

    user32.EnumWindows(WNDENUM(cb), 0)
    return res


def monitor():
    prev_fg = user32.GetForegroundWindow()
    MON['fg0'] = prev_fg
    known = {h for h, _ in visible_windows()}
    while not MON['stop']:
        fg = user32.GetForegroundWindow()
        if fg != prev_fg:
            b = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(ctypes.c_void_p(fg), b, 256)
            MON['fg_changes'].append((round(time.time() - T0, 2),
                                      hex(fg) if fg else None, b.value))
            prev_fg = fg
        cur = visible_windows()
        for h, t in cur:
            if h not in known:
                MON['new_windows'].append((round(time.time() - T0, 2),
                                           hex(h), t))
                known.add(h)
        time.sleep(0.05)


# ---- 起 Chrome ----
PROFILE = os.path.abspath(os.path.join(HERE, '_focus_profile'))
p = subprocess.Popen([
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    '--user-data-dir=' + PROFILE, '--no-first-run',
    '--no-default-browser-check', '--window-size=1000,700',
    'http://127.0.0.1:8771/focus.html'])
time.sleep(6)

hwnd = typer.foreground_hwnd()
log("前台窗口: %r  hwnd=%s" % (typer.foreground_title(), hex(hwnd) if hwnd else None))
if not hwnd:
    log("拿不到前台窗口，中止")
    with open(os.path.join(HERE, '_focus_result.txt'), 'w', encoding='utf-8') as f:
        f.write("\n".join(OUT))
    p.kill()
    sys.exit(1)

# 鼠标移到页面里并点进 textarea（这是测试准备，不算被测行为）
rc = wintypes.RECT()
user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rc))
user32.SetCursorPos(rc.left + 400, rc.top + 300)
time.sleep(0.4)
user32.mouse_event(0x0002, 0, 0, 0, 0)
time.sleep(0.05)
user32.mouse_event(0x0004, 0, 0, 0, 0)
time.sleep(1.2)

T0 = time.time()
threading.Thread(target=monitor, daemon=True).start()
time.sleep(3.0)          # 基线
log("[%.1fs] 基线结束，开始被测动作" % (time.time() - T0))

# ---- 动作 1：截图 ----
t = time.time()
png = ea.capture_screen_hidden()
log("[%.1fs] 截图完成 %d 字节，耗时 %.2fs" % (time.time() - T0, len(png),
                                              time.time() - t))
time.sleep(1.5)

# ---- 动作 2：真实 DSH 运行 ----
# PROBE_MODE=solve 时走真实写码路径：workspace-write 权限 + 调 cjc 编译，
# 这条路径会 spawn cmd/cjc 子进程，最有可能弹窗口抢焦点。
MODE = os.environ.get('PROBE_MODE', 'quick')
t = time.time()
try:
    if MODE == 'solve':
        task = ("在当前目录写一个 solution.cj，内容是：\n"
                "main(): Int64 {\n    println(\"hi\")\n    return 0\n}\n"
                "然后用 cjc 编译成 solution.exe 并运行，把运行输出告诉我。")
        ans, el = dsh_client.run(task, timeout=240, write=True, label="写码探针")
    else:
        task = "只回复 OK 两个字符，不要调用任何工具，不要解释。"
        ans, el = dsh_client.run(task, timeout=150, write=False, label="探针")
    log("[%.1fs] DSH(%s) 返回 %r，耗时 %.1fs"
        % (time.time() - T0, MODE, ans[:60].replace("\n", " "), el))
except Exception as e:
    log("[%.1fs] DSH(%s) 异常：%s" % (time.time() - T0, MODE, e))
time.sleep(1.5)

# ---- 动作 3：键入 ----
t = time.time()
try:
    ok, cnt = typer.type_text("int a = 1;", delay_ms=60, jitter_ms=0, strip=False,
                              expect_hwnd=hwnd, humanize=False,
                              newline_delay_ms=60)
    log("[%.1fs] 键入完成 ok=%s cnt=%s，耗时 %.2fs" % (time.time() - T0, ok, cnt,
                                                      time.time() - t))
except Exception as e:
    log("[%.1fs] 键入异常：%s" % (time.time() - T0, e))
time.sleep(2.0)

MON['stop'] = True
time.sleep(0.3)

# ---- 汇总 ----
log("")
log("=== 系统侧 ===")
log("前台窗口变化次数: %d" % len(MON['fg_changes']))
for c in MON['fg_changes']:
    log("   t=%s  hwnd=%s  标题=%r" % c)
log("新出现的可见窗口: %d" % len(MON['new_windows']))
for c in MON['new_windows']:
    log("   t=%s  hwnd=%s  标题=%r" % c)

log("")
log("=== 页面侧 ===")
last = STATE.get('last')
if last:
    d = json.loads(last)
    L = d['L']
    log("blur=%d  focus=%d  visibilitychange=%d" % (L['blur'], L['focus'], L['vis']))
    log("mouseleave=%d  mouseenter=%d" % (L['mouseleave'], L['mouseenter']))
    log("hasFocus=%s  visibilityState=%s" % (d['hasFocus'], d['vis']))
    log("输入框内容: %r" % d['value'])
    log("事件明细（相对 T0 的秒数）:")
    for name, ts in L['events']:
        log("   t=%.2f  %s" % ((ts / 1000.0) - T0, name))
else:
    log("没收到页面回报")

with open(os.path.join(HERE, '_focus_result.txt'), 'w', encoding='utf-8') as f:
    f.write("\n".join(OUT))

p.kill()
srv.shutdown()
