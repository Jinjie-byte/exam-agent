# -*- coding: utf-8 -*-
"""
干净验证：先清掉残留控制台窗口，再起新子进程，
用 hwnd 精确对照「父进程看到的可见窗口」和「子进程自己的 hwnd」。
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
u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p,
                                       ctypes.POINTER(wintypes.DWORD)]

RESULT = os.path.join(HERE, "_t", "_hide_result2.txt")
CHILD = os.path.join(HERE, "_t", "_child_hide3.py")
for fp in (RESULT, CHILD):
    if os.path.exists(fp):
        os.remove(fp)

with open(CHILD, "w", encoding="utf-8") as f:
    f.write('''# -*- coding: utf-8 -*-
import sys, os, time
sys.path.insert(0, r"%s")
import exam_agent as ea

OUT = r"%s"
lines = []
h = ea._console_hwnd()
lines.append("CHILD_HWND=%%s" %% (hex(h) if h else None))
lines.append("CHILD_PID=%%d" %% os.getpid())
lines.append("TITLE=%%r" %% ea._console_title())
lines.append("VISIBLE_0_START=%%s" %% ea._console_is_visible(h))
ea.hide_console_permanently()
time.sleep(0.5)
lines.append("VISIBLE_1_AFTER_HIDE=%%s" %% ea._console_is_visible(h))
time.sleep(6)
lines.append("VISIBLE_2_STILL_HIDDEN=%%s" %% ea._console_is_visible(h))
lines.append("DONE")
with open(OUT, "w", encoding="utf-8") as fp:
    fp.write("\\n".join(lines))
time.sleep(4)
''' % (HERE, RESULT))

CREATE_NEW_CONSOLE = 0x00000010
p = subprocess.Popen([sys.executable, CHILD],
                     creationflags=CREATE_NEW_CONSOLE, cwd=HERE)
print("新子进程 PID:", p.pid)

time.sleep(6)


def visible_windows_with_pid():
    res = []
    WNDENUM = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                 ctypes.c_ssize_t)

    def cb(h, l):
        if u.IsWindowVisible(ctypes.c_void_p(h)):
            b = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(ctypes.c_void_p(h), b, 256)
            pid = wintypes.DWORD(0)
            u.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(pid))
            if b.value.strip():
                res.append((h, pid.value, b.value))
        return True

    u.EnumWindows(WNDENUM(cb), 0)
    return res


wins = visible_windows_with_pid()
print("\n=== 全部可见窗口（hwnd / PID / 标题）===")
for h, pid, t in wins:
    mark = "  <<< 新子进程" if pid == p.pid else ""
    print("  %-12s %-8d %s%s" % (hex(h), pid, t[:46], mark))

mine = [w for w in wins if w[1] == p.pid]
print("\n属于新子进程(PID %d)的可见窗口: %s"
      % (p.pid, mine if mine else "无 —— 已彻底隐藏"))

print("\n=== 残留的旧 Exam Agent 控制台窗口（与本次测试无关）===")
old = [w for w in wins if "Exam Agent" in w[2] and w[1] != p.pid]
for h, pid, t in old:
    print("  %s PID=%d %s" % (hex(h), pid, t))
if not old:
    print("  无")

p.terminate()
try:
    p.wait(timeout=5)
except Exception:
    p.kill()

print("\n=== 子进程自报 ===")
if os.path.exists(RESULT):
    with open(RESULT, encoding="utf-8", errors="replace") as f:
        print(f.read())
else:
    print("[!] 结果文件没生成")
