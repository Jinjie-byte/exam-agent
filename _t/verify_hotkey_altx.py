# -*- coding: utf-8 -*-
"""
验证 Alt+X（两键）重置热键：真实按键触发 + 与其他组合不冲突。
"""
import ctypes
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import exam_agent as ea  # noqa: E402
import typer             # noqa: E402

VK_CONTROL = 0x11
VK_MENU = 0x12
VK_Q = 0x51
VK_W = 0x57
VK_X = 0x58
VK_E = 0x45
VK_R = 0x52
VK_H = 0x48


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
    for m in mods:
        key_down(m)
        time.sleep(0.05)
    key_down(key)
    time.sleep(hold)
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


def check(w, name, mods, key, expect):
    w.discard_queued()
    time.sleep(0.3)
    press_combo(mods, key)
    time.sleep(0.6)
    got = drain(w)
    ok = got == expect
    print("  %-30s 收到=%-12s 期望=%-10s %s"
          % (name, repr(got), repr(expect), "[PASS]" if ok else "[FAIL]"))
    return ok


print("=== 热键注册表 ===")
print("  ALT_HOTKEYS    :", {hex(k): v for k, v in ea.ALT_HOTKEYS.items()})
print("  CTRLALT_HOTKEYS:", {hex(k): v for k, v in ea.CTRLALT_HOTKEYS.items()})
assert ea.ALT_HOTKEYS.get(0x58) == "x", "Alt+X 未注册"
assert 0x58 not in ea.CTRLALT_HOTKEYS, "0x58 不该留在 Ctrl+Alt 组"
print("  Alt+X (0x58) 在 ALT 组: OK")

w = ea.CommandWatcher()
w.start()
time.sleep(0.5)

print("\n=== 真实按键触发（三个日常键都是两键）===")
rs = []
rs.append(check(w, "Alt+Q      → q", [VK_MENU], VK_Q, ["q"]))
rs.append(check(w, "Alt+W      → w", [VK_MENU], VK_W, ["w"]))
rs.append(check(w, "Alt+X      → x", [VK_MENU], VK_X, ["x"]))

print("\n=== 应急键（三键，仍应可用）===")
rs.append(check(w, "Ctrl+Alt+E → e", [VK_CONTROL, VK_MENU], VK_E, ["e"]))
rs.append(check(w, "Ctrl+Alt+R → r", [VK_CONTROL, VK_MENU], VK_R, ["r"]))
rs.append(check(w, "Ctrl+Alt+H → h", [VK_CONTROL, VK_MENU], VK_H, ["h"]))

print("\n=== 冲突检查（不该触发的组合）===")
rs.append(check(w, "裸 X       → 不触发", [], VK_X, []))
rs.append(check(w, "Ctrl+X     → 不触发", [VK_CONTROL], VK_X, []))
rs.append(check(w, "裸 Q       → 不触发", [], VK_Q, []))
rs.append(check(w, "裸 W       → 不触发", [], VK_W, []))

w.stop()

print("\n=== 汇总 ===")
print("  %d/%d 通过" % (sum(rs), len(rs)))
if all(rs):
    print("  全部通过：Alt+X 两键生效，与 Alt+Q / Alt+W / 应急键均无冲突")
else:
    print("  有失败项，见上")
