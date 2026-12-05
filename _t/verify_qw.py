# -*- coding: utf-8 -*-
"""
真实运行验证：走 exam_agent.main() 的真实主循环，
只把 DSH 相关的三个阶段（识题/写码/键入）打桩，
验证「Alt+Q 只累积截图、Alt+W 才一次性识题」的三段状态机。

★ 关键：命令必须**逐条投喂**。q 分支里有 watcher.discard_queued()，
  用来丢弃截图期间按下的键 —— 如果一次性把 11 条命令全塞进队列，
  第一条 q 处理完就把剩下 10 条全清了（这正是它该干的事）。

结果直接落文件，避免控制台 QuickEdit 阻塞。
"""
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import exam_agent as ea  # noqa: E402

EVENTS = []
# w  无截图 → 拒绝
# q  第 1 张（不识题）
# q  第 2 张（不识题）
# w  一次性识 2 张 + 写码 → 剪贴板
# w  键入
# q  第 3 张 → 旧题目/旧答案作废
# w  识 3 张 + 写码 → 剪贴板
# w  键入
# x  重置
# w  没截图 → 拒绝
# r  退出
CMDS = ["w", "q", "q", "w", "w", "q", "w", "w", "x", "w", "r"]


def fake_available():
    return True, "mock dsh"


def fake_keys():
    return ["mock-key"]


def fake_ocr(images, args):
    EVENTS.append(("ocr", len(images)))
    return "题目：鸡兔同笼 35 头 94 脚"


def fake_solve(question, args):
    EVENTS.append(("solve", question))
    return "main(): Int64 {\n    return 0\n}", "已自编译通过"


def fake_type(content, args, watcher=None):
    EVENTS.append(("type", content))


def fake_clip(text, retries=6):
    EVENTS.append(("clipboard", len(text)))
    return True


class DrivingWatcher(ea.CommandWatcher):
    """真实 CommandWatcher，但命令由测试线程逐条投喂，不读 stdin、不抢热键。"""

    def start(self):
        threading.Thread(target=self._drive, daemon=True).start()

    def _drive(self):
        for c in CMDS:
            self.q.put(c)
            t0 = time.time()
            while self.q.qsize() > 0 and time.time() - t0 < 10:
                time.sleep(0.02)
            time.sleep(0.35)      # 等主循环处理完（含 discard_queued）


ea.dsh_client.available = fake_available
ea.dsh_client.api_keys = fake_keys
ea.dsh_client.cangjie_ok = lambda: True
ea.dsh_client.clean_workdir = lambda: None
ea.stage_ocr = fake_ocr
ea.stage_solve = fake_solve
ea.stage_type = fake_type
ea.write_clipboard = fake_clip
ea.beep = lambda kind: EVENTS.append(("beep", kind))
ea.CommandWatcher = DrivingWatcher

img = os.path.join(HERE, "_fake.png")
with open(img, "wb") as f:
    f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 32)

sys.argv = ["exam_agent.py", "--image", img, "--show-console"]
rc = ea.main()

EXPECT = [
    ("beep", "err"),      # 第一次 w：没截图
    ("beep", "go"),       # q 第 1 张
    ("beep", "go"),       # q 第 2 张
    ("ocr", 2),           # w：一次性识 2 张
    ("beep", "go"),       # 识题成功，直接接着写码
    ("solve", "题目：鸡兔同笼 35 头 94 脚"),
    ("beep", "done"),
    ("clipboard", 30),
    ("type", "main(): Int64 {\n    return 0\n}"),   # 第二次 w：键入
    ("beep", "go"),       # q 第 3 张（旧题目/旧答案作废）
    ("ocr", 3),           # w：识 3 张
    ("beep", "go"),
    ("solve", "题目：鸡兔同笼 35 头 94 脚"),
    ("beep", "done"),
    ("clipboard", 30),
    ("type", "main(): Int64 {\n    return 0\n}"),
    ("beep", "go"),       # x 重置
    ("beep", "err"),      # 最后一次 w：没截图
]

lines = []
lines.append("退出码: %s" % rc)
lines.append("命令序列: %s" % " ".join(CMDS))
lines.append("")
lines.append("=== 实际事件序列 ===")
for i, e in enumerate(EVENTS):
    lines.append("%2d  %s" % (i, e))
lines.append("")
lines.append("=== 期望事件序列 ===")
for i, e in enumerate(EXPECT):
    lines.append("%2d  %s" % (i, e))
lines.append("")

ok = True


def check(name, cond):
    global ok
    lines.append("%-44s %s" % (name, "PASS" if cond else "FAIL"))
    if not cond:
        ok = False


ocrs = [e for e in EVENTS if e[0] == "ocr"]
solves = [e for e in EVENTS if e[0] == "solve"]
clips = [e for e in EVENTS if e[0] == "clipboard"]
types = [e for e in EVENTS if e[0] == "type"]
check("Q 只截图不识题（前两次 q 无 ocr）",
      not any(e[0] == "ocr" for e in EVENTS[:3]))
check("第 1 次 W 一次性识 2 张", bool(ocrs) and ocrs[0][1] == 2)
check("W 一次完成识图+写码（ocr 后紧跟 solve）",
      len(solves) == 2 and all(
          EVENTS[i + 2][0] == "solve"
          for i, e in enumerate(EVENTS) if e[0] == "ocr"))
check("补图后 W 重新识 3 张", len(ocrs) > 1 and ocrs[1][1] == 3)
check("每次写码都进剪贴板（2 次）", len(clips) == 2)
check("有答案后再按 W 键入（2 次）", len(types) == 2)
check("无截图时 W 被拒绝", EVENTS[0] == ("beep", "err"))
check("重置后无截图时 W 被拒绝", EVENTS[-1] == ("beep", "err"))
check("事件序列与期望完全一致", EVENTS == EXPECT)
check("正常退出 rc=0", rc == 0)

lines.append("")
lines.append("总计: %s" % ("全部 PASS" if ok else "有 FAIL"))

out = os.path.join(HERE, "_result_state.txt")
with open(out, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
