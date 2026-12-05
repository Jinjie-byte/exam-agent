# -*- coding: utf-8 -*-
"""
真实热键触发验证：用显式 keydown/keyup 分开发送，
保持修饰键按住状态，模拟真人按 Ctrl+Alt+X。

★ 第一次测试失败的根因：用了 typer.send_vk，它是「按下+松开」成对的，
  Ctrl 在 Alt 按下之前就已经松开了，组合键根本没凑齐。
  这次用 INPUT 结构体显式分开发 down / up，中间留足按住时间。
"""
import ctypes
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import exam_agent as ea  # noqa: E402
import typer             # noqa: E402
from ctypes import wintypes  # noqa: E402

VK_CONTROL = 0x11
VK_MENU = 0x12
VK_Q = 0x51
VK_X = 0x58


def key_down(vk):
    inp = typer.INPUT(typer.INPUT_KEYBOARD,
                      typer._InputUnion(ki=typer.KEYBDINPUT(vk, 0, 0, 0, 0)))
    return typer._send([inp])


def key_up(vk):
    inp = typer.INPUT(typer.INPUT_KEYBOARD,
                      typer._InputUnion(ki=typer.KEYBDINPUT(
                          vk, 0, typer.KEYEVENTF_KEYUP, 0, 0)))
    return typer._send([inp])


def press_combo(mods, key, hold=0.12):
    """按住所有修饰键 → 敲目标键 → 逆序松开。全程保持住状态。"""
    for m in mods:
        key_down(m)
        time.sleep(0.05)
    key_down(key)
    time.sleep(hold)          # 按住，模拟真人 dwell time
    key_up(key)
    time.sleep(0.05)
    for m in reversed(mods):
        key_up(m)
        time.sleep(0.05)


def drain(w):
    got = []
    while True:
        try:
            got.append(w.q.get_nowait())
        except Exception:
            break
    return got


def check(name, mods, key, expect):
    w.discard_queued()
    time.sleep(0.3)
    press_combo(mods, key)
    time.sleep(0.6)
    got = drain(w)
    ok = got == expect
    print("  %-28s 收到=%-12s 期望=%-10s %s"
          % (name, repr(got), repr(expect), "[PASS]" if ok else "[FAIL]"))
    return ok


w = ea.CommandWatcher()
w.start()
time.sleep(0.5)

print("=== 真实按键触发验证 ===")
r1 = check("Ctrl+Alt+X  → x", [VK_CONTROL, VK_MENU], VK_X, ["x"])
r2 = check("Alt+Q      → q", [VK_MENU], VK_Q, ["q"])
r3 = check("Ctrl+Alt+Q → 不该触发", [VK_CONTROL, VK_MENU], VK_Q, [])
r4 = check("裸 X       → 不该触发", [], VK_X, [])
r5 = check("Alt+X      → 不该触发", [VK_MENU], VK_X, [])
r6 = check("Ctrl+X     → 不该触发", [VK_CONTROL], VK_X, [])

w.stop()

print()
print("=== 汇总 ===")
results = [r1, r2, r3, r4, r5, r6]
print("  %d/%d 通过" % (sum(results), len(results)))
if all(results):
    print("  全部通过：Ctrl+Alt+X 正确识别，且不与其他组合冲突")
else:
    print("  有失败项，见上")
