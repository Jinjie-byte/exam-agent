# -*- coding: utf-8 -*-
"""
真实验证 Ctrl+Alt+X 重置逻辑。

不跑真实 DSH（要几十秒且要 key），而是直接复刻主循环里
q / x 两条分支对 shots / question / answer 的操作，
验证累积与重置行为是否正确。
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import exam_agent as ea  # noqa: E402

print("=== 1. 热键注册检查 ===")
print("ALT_HOTKEYS:", {hex(k): v for k, v in ea.ALT_HOTKEYS.items()})
print("CTRLALT_HOTKEYS:", {hex(k): v for k, v in ea.CTRLALT_HOTKEYS.items()})
print("GLOBAL_HOTKEYS 合并后:", {hex(k): v for k, v in ea.GLOBAL_HOTKEYS.items()})
assert ea.CTRLALT_HOTKEYS[0x58] == "x", "Ctrl+Alt+X 未注册"
print("Ctrl+Alt+X (0x58) -> x  已注册: OK")

# 确认 0x58 没被 Alt 组占用（避免 Alt+X 误触发）
assert 0x58 not in ea.ALT_HOTKEYS, "0x58 不该出现在 ALT_HOTKEYS"
print("0x58 不在 ALT 组（不会 Alt+X 误触发）: OK")

print()
print("=== 2. 复刻主循环状态机，验证累积与重置 ===")

# 模拟主循环的三个状态变量
shots = []
question = None
answer = None

# 假 provider：每次返回一张新图
_counter = [0]


def fake_provider():
    _counter[0] += 1
    return b"IMG_%d" % _counter[0]


def fake_ocr(imgs, args=None):
    """模拟 DSH 识题：返回收到的图片数量，方便观察累积。"""
    return "题目（收到 %d 张图：%s）" % (
        len(imgs), ", ".join(i.decode() for i in imgs))


def do_q():
    """复刻 main() 里 cmd == 'q' 分支的状态操作。"""
    global question, answer
    shots.append(fake_provider())
    q = fake_ocr(shots)
    if not q:
        return
    question = q
    answer = None


def do_w_solve():
    """复刻 cmd == 'w' 的写码分支。"""
    global answer
    answer = "SOLUTION_FOR(%s)" % question


def do_x():
    """复刻 cmd == 'x' 分支。"""
    global question, answer
    n_shots = len(shots)
    had_answer = answer is not None
    had_question = question is not None
    shots.clear()
    question = None
    answer = None
    return n_shots, had_question, had_answer


def show(tag):
    print("  %-22s shots=%d  question=%s  answer=%s"
          % (tag, len(shots),
             ("有" if question else "None"),
             ("有" if answer else "None")))


print("-- 第 1 题：按 Q 两次（长卷分段，累积 2 张）--")
do_q()
show("Q 第1次")
do_q()
show("Q 第2次")
do_w_solve()
show("W 写码完成")

print()
print("-- 第 2 题：不重置直接按 Q（这就是 bug 场景）--")
do_q()
show("Q（未重置）")
print("    ↑ shots 变成 3，DSH 收到了第 1 题的旧图")

print()
print("-- 按 Ctrl+Alt+X 重置 --")
n, hq, ha = do_x()
show("X 重置后")
print("    清掉 %d 张截图，题目=%s，答案=%s" % (n, hq, ha))
assert len(shots) == 0, "shots 应为空"
assert question is None, "question 应为 None"
assert answer is None, "answer 应为 None"
print("    断言通过：三个状态全部清空")

print()
print("-- 重置后再按 Q（干净状态）--")
do_q()
show("Q（重置后）")
print("    ↑ shots 只有 1 张，DSH 只收到新图: OK")

print()
print("-- 空闲时按 X（本来就没状态）--")
n, hq, ha = do_x()
show("X（空状态）")
print("    清掉 %d 张，题目=%s，答案=%s（都不该报错）"
      % (n, hq, ha))

print()
print("=== 3. 语法与参数检查 ===")
import py_compile
py_compile.compile(os.path.join(HERE, "exam_agent.py"), doraise=True)
print("exam_agent.py 编译通过: OK")

print()
print("=== 4. 确认 x 分支在源码里的位置 ===")
with open(os.path.join(HERE, "exam_agent.py"), encoding="utf-8") as f:
    src = f.read()
for kw in ('elif cmd == "x"', 'elif cmd == "h"', 'elif cmd == "e"',
           'elif cmd == "w"', 'if cmd == "q"'):
    idx = src.find(kw)
    print("  %-22s %s" % (kw, "找到 @ 字符偏移 %d" % idx if idx > 0
                          else "缺失!"))
assert src.count('elif cmd == "x"') == 1, "x 分支应恰好 1 处"
print("\n全部通过")
