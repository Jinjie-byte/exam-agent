# -*- coding: utf-8 -*-
"""
真实控制台进程验证：窗口隐藏 + 切换。

用 CREATE_NEW_CONSOLE 起一个真实控制台子进程，
从父进程枚举它的窗口，观察可见性变化（真实路径，不是管道重定向）。
"""
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
u = ctypes.WinDLL("user32", use_last_error=True)
u.GetWindowTextW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int]

CHILD = os.path.join(HERE, "_t", "_child_hide.py")
with open(CHILD, "w", encoding="utf-8") as f:
    f.write('''# -*- coding: utf-8 -*-
import sys, os, time
sys.path.insert(0, r"%s")
import exam_agent as ea

h = ea._console_hwnd()
print("CHILD_HWND=%%s" %% (hex(h) if h else None), flush=True)
print("CHILD_VISIBLE_BEFORE=%%s" %% ea._console_is_visible(h), flush=True)
ea.hide_console_permanently()
print("CHILD_VISIBLE_AFTER_HIDE=%%s" %% ea._console_is_visible(h), flush=True)
r = ea.toggle_console()
print("CHILD_TOGGLE1=%%s VISIBLE=%%s" %% (r, ea._console_is_visible(h)), flush=True)
r = ea.toggle_console()
print("CHILD_TOGGLE2=%%s VISIBLE=%%s" %% (r, ea._console_is_visible(h)), flush=True)
print("CHILD_DONE", flush=True)
time.sleep(8)
''' % HERE)

# 用 CREATE_NEW_CONSOLE 起真实控制台
CREATE_NEW_CONSOLE = 0x00000010
p = subprocess.Popen([sys.executable, CHILD],
                     creationflags=CREATE_NEW_CONSOLE,
                     cwd=HERE)

# 找它的窗口：标题里带 python 或 exam
def find_child_windows():
    res = []
    WNDENUM = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                 ctypes.c_ssize_t)

    def cb(h, l):
        if u.IsWindowVisible(ctypes.c_void_p(h)):
            b = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(ctypes.c_void_p(h), b, 256)
            if b.value.strip():
                r = wintypes.RECT()
                u.GetWindowRect(ctypes.c_void_p(h), ctypes.byref(r))
                res.append((h, b.value, r.left, r.top, r.right, r.bottom))
        return True

    u.EnumWindows(WNDENUM(cb), 0)
    return res


time.sleep(3)
print("=== 子进程启动 3 秒后的可见窗口 ===")
for h, t, l, tp, r, b in find_child_windows():
    print("  %-50s (%d,%d)-(%d,%d)" % (t[:50], l, tp, r, b))

time.sleep(8)
print("\n=== 子进程跑完后的可见窗口 ===")
for h, t, l, tp, r, b in find_child_windows():
    print("  %-50s (%d,%d)-(%d,%d)" % (t[:50], l, tp, r, b))

p.terminate()
try:
    p.wait(timeout=5)
except Exception:
    p.kill()

print("\n=== 读子进程输出（从日志文件）===")
logdir = os.path.join(HERE, "logs")
if os.path.isdir(logdir):
    files = sorted(os.listdir(logdir))
    if files:
        latest = os.path.join(logdir, files[-1])
        print("最新日志:", latest)
        with open(latest, encoding="utf-8", errors="replace") as f:
            print(f.read())
