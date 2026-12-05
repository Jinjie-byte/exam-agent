# -*- coding: utf-8 -*-
"""
真实热键触发验证：用 SendInput 发物理 Ctrl+Alt+X，
确认 CommandWatcher 的轮询能抓到并入队 "x"。

这验证的是真实按键路径（GetAsyncKeyState 轮询 + 边沿触发），
不是直接往队列里塞。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import exam_agent as ea  # noqa: E402
import typer             # noqa: E402

print("=== 起 CommandWatcher（真实轮询线程）===")
w = ea.CommandWatcher()
w.start()
time.sleep(0.5)

print("=== 用 SendInput 发真实 Ctrl+Alt+X ===")
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_X = 0x58

# 按下 Ctrl + Alt + X，再逆序松开
print("  按下 Ctrl:", typer.send_vk(VK_CONTROL))
time.sleep(0.06)
print("  按下 Alt :", typer.send_vk(VK_MENU))
time.sleep(0.06)
print("  按下 X   :", typer.send_vk(VK_X))
time.sleep(0.15)
print("  松开 X   :", typer.send_vk(VK_X))
time.sleep(0.06)
print("  松开 Alt :", typer.send_vk(VK_MENU))
time.sleep(0.06)
print("  松开 Ctrl:", typer.send_vk(VK_CONTROL))

time.sleep(0.6)

print("\n=== 队列里收到了什么 ===")
got = []
while True:
    try:
        got.append(w.q.get_nowait())
    except Exception:
        break
print("  收到:", got)
print("  期望: ['x']")

if got == ["x"]:
    print("\n  [PASS] Ctrl+Alt+X 物理按键被正确识别为 'x'")
else:
    print("\n  [FAIL] 收到 %r，期望 ['x']" % got)

print("\n=== 对照：单按 X（不带修饰键）不该触发 ===")
w.discard_queued()
time.sleep(0.3)
typer.send_vk(VK_X)
time.sleep(0.15)
typer.send_vk(VK_X)
time.sleep(0.6)
got2 = []
while True:
    try:
        got2.append(w.q.get_nowait())
    except Exception:
        break
print("  收到:", got2 if got2 else "无（正确）")
if not got2:
    print("  [PASS] 裸 X 不触发")
else:
    print("  [FAIL] 裸 X 不该触发，却收到 %r" % got2)

print("\n=== 对照：Alt+X（只有 Alt）不该触发 ===")
w.discard_queued()
time.sleep(0.3)
typer.send_vk(VK_MENU)
time.sleep(0.06)
typer.send_vk(VK_X)
time.sleep(0.15)
typer.send_vk(VK_X)
time.sleep(0.06)
typer.send_vk(VK_MENU)
time.sleep(0.6)
got3 = []
while True:
    try:
        got3.append(w.q.get_nowait())
    except Exception:
        break
print("  收到:", got3 if got3 else "无（正确）")
if not got3:
    print("  [PASS] Alt+X 不触发（X 只认 Ctrl+Alt 组合）")
else:
    print("  [FAIL] Alt+X 不该触发，却收到 %r" % got3)

w.stop()
print("\n验证结束")
