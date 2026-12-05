# -*- coding: utf-8 -*-
import sys, os, time
sys.path.insert(0, r"D:\生活\ccdd\exam-agent")
import exam_agent as ea

h = ea._console_hwnd()
print("CHILD_HWND=%s" % (hex(h) if h else None), flush=True)
print("CHILD_VISIBLE_BEFORE=%s" % ea._console_is_visible(h), flush=True)
ea.hide_console_permanently()
print("CHILD_VISIBLE_AFTER_HIDE=%s" % ea._console_is_visible(h), flush=True)
r = ea.toggle_console()
print("CHILD_TOGGLE1=%s VISIBLE=%s" % (r, ea._console_is_visible(h)), flush=True)
r = ea.toggle_console()
print("CHILD_TOGGLE2=%s VISIBLE=%s" % (r, ea._console_is_visible(h)), flush=True)
print("CHILD_DONE", flush=True)
time.sleep(8)
