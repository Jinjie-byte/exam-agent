# -*- coding: utf-8 -*-
"""
真实运行验证：控制台隐藏 + 日志落地 + Ctrl+Alt+H 切换。

起一个子进程跑 exam_agent（带 --show-console 之外的默认路径），
从父进程观察它的控制台窗口可见性变化。
"""
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import exam_agent as ea  # noqa: E402

u = ctypes.WinDLL("user32", use_last_error=True)
u.GetWindowTextW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int]


def visible(hwnd):
    return bool(u.IsWindowVisible(ctypes.c_void_p(hwnd)))


print("=== 1. 子进程里验证隐藏 + 日志 ===")
code = r'''
import sys, os, time
sys.path.insert(0, r"%s")
import exam_agent as ea

log = ea.setup_logging()
print("这一行应该同时进日志文件")
ea.hide_console_permanently()
ea._PROBE = True
import ctypes
h = ea._console_hwnd()
print("hwnd=", hex(h) if h else None)
print("hidden_now=", not ea._console_is_visible(h) if h else None)
print("toggle->", ea.toggle_console())
print("visible_after_toggle=", ea._console_is_visible(h) if h else None)
print("toggle->", ea.toggle_console())
print("visible_after_toggle2=", ea._console_is_visible(h) if h else None)
print("LOGPATH=", log)
time.sleep(0.5)
''' % HERE

p = subprocess.Popen([sys.executable, "-c", code],
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                     text=True, encoding="utf-8", errors="replace")
out, _ = p.communicate(timeout=60)
print(out)
print("子进程退出码:", p.returncode)

logpath = None
for ln in out.splitlines():
    if ln.startswith("LOGPATH="):
        logpath = ln.split("=", 1)[1].strip()

print("=== 2. 日志文件内容 ===")
if logpath and os.path.exists(logpath):
    print("路径:", logpath, "大小:", os.path.getsize(logpath), "字节")
    with open(logpath, encoding="utf-8", errors="replace") as f:
        print(f.read())
else:
    print("[!] 日志文件没生成:", logpath)

print("=== 3. 本进程验证 check_display_setup ===")
ext, detail = ea.check_display_setup()
print("扩展屏:", ext, "|", detail)

print("\n=== 4. 验证日志目录 ===")
logdir = os.path.join(HERE, "logs")
if os.path.isdir(logdir):
    for fn in sorted(os.listdir(logdir))[-5:]:
        fp = os.path.join(logdir, fn)
        print("  %s  %d 字节" % (fn, os.path.getsize(fp)))
