# -*- coding: utf-8 -*-
import sys, os, time
sys.path.insert(0, r"D:\生活\ccdd\exam-agent")
import exam_agent as ea

OUT = r"D:\生活\ccdd\exam-agent\_t\_hide_result2.txt"
lines = []
h = ea._console_hwnd()
lines.append("CHILD_HWND=%s" % (hex(h) if h else None))
lines.append("CHILD_PID=%d" % os.getpid())
lines.append("TITLE=%r" % ea._console_title())
lines.append("VISIBLE_0_START=%s" % ea._console_is_visible(h))
ea.hide_console_permanently()
time.sleep(0.5)
lines.append("VISIBLE_1_AFTER_HIDE=%s" % ea._console_is_visible(h))
time.sleep(3)
lines.append("VISIBLE_2_STILL_HIDDEN=%s" % ea._console_is_visible(h))
lines.append("DONE")
with open(OUT, "w", encoding="utf-8") as fp:
    fp.write("\n".join(lines))
time.sleep(4)
