# -*- coding: utf-8 -*-
import sys, os, time
sys.path.insert(0, r"D:\生活\ccdd\exam-agent")
import exam_agent as ea

OUT = r"D:\生活\ccdd\exam-agent\_t\_hide_result.txt"
lines = []
def rec(s):
    lines.append(s)

h = ea._console_hwnd()
rec("CHILD_HWND=%s" % (hex(h) if h else None))
rec("VISIBLE_0_START=%s" % ea._console_is_visible(h))

ea.hide_console_permanently()
time.sleep(0.4)
rec("VISIBLE_1_AFTER_HIDE=%s" % ea._console_is_visible(h))

r = ea.toggle_console()
time.sleep(0.4)
rec("TOGGLE1_ret=%s VISIBLE_2=%s" % (r, ea._console_is_visible(h)))

r = ea.toggle_console()
time.sleep(0.4)
rec("TOGGLE2_ret=%s VISIBLE_3=%s" % (r, ea._console_is_visible(h)))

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
rec("HIDDEN_WINDOW_IN_VISIBLE_LIST=%s" % (found if found else "不在（正确）"))

rec("DONE")
with open(OUT, "w", encoding="utf-8") as fp:
    fp.write("\n".join(lines))
