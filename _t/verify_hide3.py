# -*- coding: utf-8 -*-
"""
真实控制台进程验证：窗口隐藏 + 切换（结果写文件，绕开 QuickEdit 阻塞）。

★ 第一次测试失败的根因：控制台进入 QuickEdit「选择」模式后，
  写 stdout 会阻塞，子进程卡在第一行 print 上，根本没执行到隐藏。
  所以这次子进程全程不写 stdout，结果直接落文件。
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

RESULT = os.path.join(HERE, "_t", "_hide_result.txt")
CHILD = os.path.join(HERE, "_t", "_child_hide2.py")

if os.path.exists(RESULT):
    os.remove(RESULT)

with open(CHILD, "w", encoding="utf-8") as f:
    f.write('''# -*- coding: utf-8 -*-
import sys, os, time
sys.path.insert(0, r"%s")
import exam_agent as ea

OUT = r"%s"
lines = []
def rec(s):
    lines.append(s)

h = ea._console_hwnd()
rec("CHILD_HWND=%%s" %% (hex(h) if h else None))
rec("VISIBLE_0_START=%%s" %% ea._console_is_visible(h))

ea.hide_console_permanently()
time.sleep(0.4)
rec("VISIBLE_1_AFTER_HIDE=%%s" %% ea._console_is_visible(h))

r = ea.toggle_console()
time.sleep(0.4)
rec("TOGGLE1_ret=%%s VISIBLE_2=%%s" %% (r, ea._console_is_visible(h)))

r = ea.toggle_console()
time.sleep(0.4)
rec("TOGGLE2_ret=%%s VISIBLE_3=%%s" %% (r, ea._console_is_visible(h)))

# 枚举：隐藏状态下，这个窗口还该不该出现在可见列表里
import ctypes as C
from ctypes import wintypes as W
u = C.WinDLL("user32", use_last_error=True)
u.GetWindowTextW.argtypes = [C.c_void_p, W.LPWSTR, C.c_int]
found = []
WNDENUM = C.WINFUNCTYPE(C.c_bool, C.c_void_p, C.c_ssize_t)
def cb(hw, l):
    if u.IsWindowVisible(C.c_void_p(hw)):
        b = C.create_unicode_buffer(256)
        u.GetWindowTextW(C.c_void_p(hw), b, 256)
        if b.value.strip() and (hw == h):
            found.append(b.value)
    return True
u.EnumWindows(WNDENUM(cb), 0)
rec("HIDDEN_WINDOW_IN_VISIBLE_LIST=%%s" %% (found if found else "不在（正确）"))

rec("DONE")
with open(OUT, "w", encoding="utf-8") as fp:
    fp.write("\\n".join(lines))
''' % (HERE, RESULT))

CREATE_NEW_CONSOLE = 0x00000010
p = subprocess.Popen([sys.executable, CHILD],
                     creationflags=CREATE_NEW_CONSOLE, cwd=HERE)

# 父进程独立观察：等隐藏生效后枚举可见窗口
time.sleep(4)


def visible_windows():
    res = []
    WNDENUM = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                 ctypes.c_ssize_t)

    def cb(h, l):
        if u.IsWindowVisible(ctypes.c_void_p(h)):
            b = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(ctypes.c_void_p(h), b, 256)
            if b.value.strip():
                res.append(b.value)
        return True

    u.EnumWindows(WNDENUM(cb), 0)
    return res


print("=== 父进程观察：子进程运行期间的可见窗口 ===")
wins = visible_windows()
for t in wins:
    print("  ", t[:60])
print()
suspect = [t for t in wins if "Exam Agent" in t or "python" in t.lower()]
print("含 Exam Agent / python 的可见窗口:",
      suspect if suspect else "无（已隐藏）")

p.terminate()
try:
    p.wait(timeout=5)
except Exception:
    p.kill()

print("\n=== 子进程自报结果 ===")
if os.path.exists(RESULT):
    with open(RESULT, encoding="utf-8", errors="replace") as f:
        print(f.read())
else:
    print("[!] 结果文件没生成")
