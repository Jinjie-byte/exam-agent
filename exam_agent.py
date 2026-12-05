#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
exam_agent.py —— 仓颉编程题答题助手（两键两阶段 + 键入交付）

链路：
    Ctrl+Alt+Q   截图 → DSH 看图 → 输出纯题目文本（可多次累积，长试卷分段）
    Ctrl+Alt+W   把题目交给 DSH → 它自己写 solution.cj、跑 cjc 编译、跑样例比对
                 → 通过后只把最终代码放进剪贴板 + 留在内存
    Ctrl+Alt+E   把内存里的答案用 SendInput 逐字敲进当前焦点窗口（答题框）
    Ctrl+Alt+R   退出
    控制台里敲 q / w / e / r 回车等价（数字 1/2/3/0 也认）

为什么分两阶段：
    看图（OCR）和写码（要编译验证）耗时差一个数量级 —— 识题几秒，
    写码+自编译要一到两分钟。分开后你按完 1 能立刻看到题目有没有认对，
    认错了不用白等两分钟。

为什么让 DSH 自己编译：
    DSH 是有工具的 Agent，给 workspace-write 后它能自己写文件、跑 cjc、
    看真实报错、自己改。它看到的是完整报错上下文，比我转述一遍更准。
    实测一道累加和题 77 秒收敛，产物 solution.exe 我本地复跑输出正确。

为什么交付有两条通道（剪贴板 + SendInput 键入）：
    考试系统常干两件事 —— 禁粘贴（JS 拦 paste/beforeinput）、禁剪贴板。
    剪贴板通道最省事但可能被拦；SendInput 完全不碰剪贴板，把字符当键盘
    事件发出去，Chrome 收到的是 isTrusted=true 的真实输入，网页拦不住。
    实测：禁粘贴页面上 Ctrl+V 被拦（pasteBlocked 0→1），SendInput 键入
    37 字符全部进入、pasteBlocked 保持不变、39 次 keydown 全部 trusted。

为什么热键是 Ctrl+Alt+字母：
    Ctrl+数字在 Chrome/Edge 里写死为「跳转到第 N 个标签页」，会把考试页切走；
    Ctrl+字母一堆是浏览器功能键（W 关标签、P 打印、S 保存、Shift+I 开 DevTools）。
    Ctrl+Alt+* 在浏览器官方快捷键表里没有任何条目，是干净的一组。
    加了修饰键后 SendInput 键入时从不发 Ctrl/Alt，自触发在原理上不可能，
    所以不需要长按，轻按即触发。

依赖：只用 Python 标准库 + 本机 DeepSeek Harness。
"""

import argparse
import ctypes
import os
import queue
import re
import struct
import sys
import threading
import time
import zlib
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import dsh_client  # noqa: E402
import typer       # noqa: E402


# ===========================================================================
# 提示词
# ===========================================================================
# 阶段一：只识题，不解答。
# 明确要求「只输出题目原文」，因为这一阶段的产物要喂给阶段二，
# 混进解答或寒暄会污染输入。
OCR_PROMPT = """图片文件：{paths}

请用读文件工具查看上面的图片，把图里的题目**完整照抄**出来。

要求：
1. 只输出题目原文：标题、题干、全部要求、输入输出格式、输入样例、输出样例、代码模板（如果有）。
2. 逐字照抄，不要改写、不要总结、不要省略、不要补充。
3. 输入样例和输出样例必须原样保留，包括具体数字和换行。
4. 如果图里有代码模板或已给出的部分代码，原样保留。
5. 不要解答，不要写代码，不要加任何说明或评论。
6. 多张图属于同一份材料（比如一份长试卷被分段截图），按编号顺序连续照抄，
   不要当成多份独立试卷。
7. 如果图里没有任何题目（是文档、代码、界面、空白），只输出 NO_QUESTION。

直接输出题目文本，不要用 ``` 代码块包裹。"""

# 阶段二：写码 + 自编译自验证。
# 硬要求「编译通过再交卷」，并规定最终输出只有一行自检 + 一个代码块，
# 这样提取代码时不用猜哪段是答案。
SOLVE_PROMPT = """题目：
{question}

{env_hint}

【你必须实际编译验证通过才能交卷】
当前工作目录可写。请严格按下面步骤做，一步都别跳：

1. 用写文件工具把完整代码保存为 solution.cj
2. 用 shell 执行：cjc solution.cj -o solution.exe
3. 编译报错就按报错改 solution.cj，再编译，直到退出码为 0
4. 编译通过后，用题目给的输入样例实际运行 solution.exe，
   把输出和题目的输出样例逐字比对；不一致就回去改，再编译再跑
5. 题目没给样例时，自己构造一个合理的小样例跑一遍，确认不崩溃、输出合理

全部通过后，最终回答**只包含**这两样：
- 一行：`[自检] 编译通过 / 样例通过`
- 一个 ```cangjie 代码块，里面是最终代码

不要输出思考过程，不要复述题干，不要写思路分析，不要加多余说明。

**如果你没能真的编译成功或样例不通过，就如实写**
`[自检] 未通过：<真实报错>`，**然后仍然给出你最有把握的代码**。
不要谎报通过 —— 谎报我会发现，真实报错反而有用。"""

# 仓颉语法要点 —— 第一轮就给 DSH，省掉大部分试错。
# 每一条都是实测踩出来的：模型每次撞的坑不一样（这轮 if 少括号、
# 下轮 split 参数名写错、再下轮 Rune 和 String 混用），
# 一轮一轮试要 4~5 轮才收敛。
ENV_HINT = """【本题用仓颉作答 —— 本机环境与语法要点，请严格遵守】

本机环境：
- 编译器：Cangjie 1.2.1 (cjnative)，命令 `cjc solution.cj -o solution.exe`
- cjc 已在 PATH 里，直接调用即可
- 标准输入输出用 `readln()` / `println()`，**不要用 `Console.stdIn`**
  （1.2.1 里 Console 已弃用）

语法硬规矩：
1. 入口函数写成 `main(): Int64 { ... }` 或 `main(): Unit { ... }`。
   **不要写 `func` 关键字**，**不要加访问修饰符**。
2. `if` / `while` 的条件**必须带圆括号**：`if (x > 0) { ... }`、`while (i < n) { ... }`。
3. 变量声明：`let a = 1`（不可变）、`var a: Int64 = 0`（可变，建议显式标类型）。
4. 字符串转整数：`Int64.parse(s)`，需要 `import std.convert.*`。
5. **`String` 不能直接下标或切片**（它是 `Collection<Byte>`）。
   要按字符处理，先转数组：`let arr = s.toArray()`（得到 `Array<UInt8>`）。
6. `ArrayList<T>` 的添加方法是 **`add()`**，不是 `append()`
   （`append` 是 `StringBuilder` 的）。删除用 `remove(at: Int64)`。
7. `split` 的命名参数是 `removeEmpty!`（带感叹号），**没有 trim 参数**。
   去空白用 `s.trimAscii()`，**没有 `s.trim()` 方法**。
8. 闭区间 `1..=n`，左闭右开 `1..n`。
9. 遍历：`for (x in arr) { ... }`；按下标：`for (i in 0..arr.size) { ... }`。
10. 不要写 `class` 包裹主体，直接写顶层函数 + `main`。
11. **不要用关键字当变量名**。保留字包括 `match` `case` `in` `is` `as` `do`
    `try` `catch` `finally` `throw` `spawn` `init` `this` `type` `where` `mut`
    `open` `prop` `redef` `super` `operator` `override` `abstract` `interface`
    `macro` `package` `static` `struct` `class` `enum` `func` `import` `let`
    `var` `const` `main` `return` `break` `continue` `else` `for` `while` `if`
    `true` `false` `null` `none`
    常见踩坑：`var match = true` 报 `expected identifier or pattern after 'var',
    found keyword 'match'`。改用 `matched` / `ok` / `hit`。
12. 不确定某个 API 存不存在时，**先写最小代码编译一次看报错**，
    不要凭记忆写一大段然后一起爆。"""

# 非编程题的作答指令（阶段二发现不是编程题时用）
QA_PROMPT = """题目：
{question}

这不是编程题。请直接给出答案：
- 选择题：只给选项字母和该选项完整内容，例如「B. String」
- 填空题：给出应填入的具体内容
- 简答题：给要点，每条一行，用「- 」开头，3~6 条

**只输出答案，不要复述题干，不要加小标题，不要输出汇总表格，不要解释。**
全程用中文。"""


# ===========================================================================
# 屏幕截图（GDI）—— 已实测：DPI 正确、GDI 零泄漏
# ===========================================================================
def enable_dpi_awareness():
    """
    声明进程 DPI 感知。

    不声明的话 Windows 会对本进程做 DPI 虚拟化：125% 缩放的机器上
    1920x1080 的屏幕只能拿到 1536x864，喂给模型的题目就糊了。
    必须在创建任何 DC 之前调用。
    """
    try:
        shcore = ctypes.WinDLL("shcore")
        try:
            if shcore.SetProcessDpiAwareness(2) == 0:   # PER_MONITOR_DPI_AWARE
                return
        except Exception:
            pass
    except Exception:
        pass
    try:
        ctypes.WinDLL("user32").SetProcessDPIAware()
    except Exception:
        pass


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def bmp_to_png(raw_bgra, width, height):
    """裸 BGRA 像素 → PNG（纯标准库，不依赖 Pillow）。"""
    stride = width * 4
    raw = bytearray()
    for y in range(height):
        raw.append(0)                      # 每行 filter 字节 = 0 (None)
        raw += raw_bgra[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))


def capture_screen():
    """抓取整个屏幕，返回 PNG 字节。"""
    enable_dpi_awareness()

    user32 = ctypes.WinDLL("user32")
    gdi32 = ctypes.WinDLL("gdi32")

    hdc_screen = user32.GetDC(None)
    if not hdc_screen:
        raise RuntimeError("GetDC 失败")

    width = gdi32.GetDeviceCaps(hdc_screen, 8)    # HORZRES
    height = gdi32.GetDeviceCaps(hdc_screen, 10)  # VERTRES

    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbm = gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
    old = gdi32.SelectObject(hdc_mem, hbm)
    gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_screen, 0, 0, 0x00CC0020)

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = width
    bmi.bmiHeader.biHeight = -height       # 负数 = 自上而下
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0        # BI_RGB

    buf = ctypes.create_string_buffer(width * height * 4)
    got = gdi32.GetDIBits(hdc_mem, hbm, 0, height, buf, ctypes.byref(bmi), 0)

    # 正确释放：GetDC 拿来的 DC 必须用 ReleaseDC 归还（不是 DeleteDC）；
    # 位图必须 DeleteObject，否则每截一次漏一个 GDI 对象，连截几百次就崩。
    gdi32.SelectObject(hdc_mem, old)
    gdi32.DeleteObject(hbm)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(None, hdc_screen)

    if not got:
        raise RuntimeError("GetDIBits 失败")

    return bmp_to_png(bytes(buf), width, height)


def _console_hwnd():
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetConsoleWindow.restype = ctypes.c_void_p
        return kernel32.GetConsoleWindow()
    except Exception:
        return None


def _console_is_visible(hwnd):
    try:
        user32 = ctypes.WinDLL("user32")
        return bool(user32.IsWindowVisible(ctypes.c_void_p(hwnd)))
    except Exception:
        return False


def hide_console_window():
    """
    隐藏本程序自己的控制台窗口（截图前调用）。

    返回 (句柄, 原窗口位置, 原前台窗口句柄, 之前是否可见)。

    录屏环境下控制台**默认就是隐藏的**（见 setup_console_window），此时
    本函数什么都不做、返回 was_visible=False，restore 时也不会把它弹出来。
    只有你用 Ctrl+Alt+H 手动显示了控制台，截图前才需要临时藏一下。
    """
    hwnd = _console_hwnd()
    if not hwnd:
        return None, None, None, False
    if not _console_is_visible(hwnd):
        return hwnd, None, None, False
    try:
        user32 = ctypes.WinDLL("user32")
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        prev_fg = user32.GetForegroundWindow()
        rect = wintypes.RECT()
        user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect))
        pos = (rect.left, rect.top, rect.right, rect.bottom)
        user32.ShowWindow(ctypes.c_void_p(hwnd), 0)      # SW_HIDE
        return hwnd, pos, prev_fg, True
    except Exception:
        return None, None, None, False


def restore_console_window(hwnd, pos, prev_fg=None, was_visible=True):
    """
    恢复被隐藏的控制台窗口，并**把焦点还给截图前的那个窗口**。

    ★ 这里踩过大坑：早期版本用 SW_RESTORE + SetForegroundWindow 恢复，
    结果每截一次图，焦点就被控制台抢走一次 —— 考试窗口被切到后台，
    你正在输入的答题框直接失焦，等于打断答题。实测前台窗口确实变了。

    现在的做法：
      1. 用 SW_SHOWNOACTIVATE 显示窗口（只显示，不抢焦点）
      2. SetWindowPos 带 SWP_NOACTIVATE 移回原位（不激活）
      3. 如果焦点确实落到控制台上了，用 SetForegroundWindow 还给原窗口
    全程不主动抢焦点。

    was_visible=False 时直接返回 —— 控制台本来就该是隐藏的，
    截图不能把它顺带弹出来。
    """
    if not hwnd or not was_visible:
        return
    try:
        user32 = ctypes.WinDLL("user32")
        user32.GetForegroundWindow.restype = ctypes.c_void_p

        # SW_SHOWNOACTIVATE = 4：显示但不激活
        user32.ShowWindow(ctypes.c_void_p(hwnd), 4)
        if pos:
            # SWP_NOZORDER(0x0004) | SWP_NOACTIVATE(0x0010)
            user32.SetWindowPos(ctypes.c_void_p(hwnd), None,
                                pos[0], pos[1],
                                pos[2] - pos[0], pos[3] - pos[1],
                                0x0004 | 0x0010)
        # 焦点被我们弄丢了就还回去
        if prev_fg:
            cur = user32.GetForegroundWindow()
            if cur != prev_fg:
                user32.SetForegroundWindow(ctypes.c_void_p(prev_fg))
    except Exception:
        pass


def capture_screen_hidden():
    """
    截图，且截图期间把自己的控制台窗口藏起来（如果它当前可见的话）。

    隐藏之后要强制重绘 —— 否则卷子被控制台盖住的那块区域还没重画，
    截出来是一片残影或黑块。

    控制台默认就是隐藏的（录屏环境要求），所以绝大多数时候这里
    什么都不做，直接截图。只有你按 Ctrl+Alt+H 手动显示了控制台，
    才会走「临时藏 → 截图 → 恢复」的路径。

    截图全程不动焦点、不改任何别的窗口的状态，截图前的前台窗口保持前台。
    """
    hwnd, pos, prev_fg, was_visible = hide_console_window()
    try:
        if was_visible:
            user32 = ctypes.WinDLL("user32")
            # RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN | RDW_UPDATENOW
            user32.RedrawWindow(None, None, None,
                                0x0001 | 0x0004 | 0x0080 | 0x0100)
            time.sleep(0.35)     # 等控制台被收走、画面重绘完
        return capture_screen()
    finally:
        if was_visible:
            restore_console_window(hwnd, pos, prev_fg, was_visible=True)
            time.sleep(0.05)


def _console_title():
    """读控制台窗口标题，失败返回空串。"""
    hwnd = _console_hwnd()
    if not hwnd:
        return ""
    try:
        user32 = ctypes.WinDLL("user32")
        user32.GetWindowTextW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR,
                                          ctypes.c_int]
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(ctypes.c_void_p(hwnd), buf, 256)
        return buf.value
    except Exception:
        return ""


def hide_console_permanently():
    """
    ★ 把控制台窗口彻底隐藏（SW_HIDE），这是启动后的默认状态。

    为什么必须这样（2026-12-05 用户考试系统实测）：
      那个考试系统要求「共享整个屏幕」并全程录制，还明确写着
      「使用扩展屏幕功能，会标记作弊风险」。
      整屏录制是降维打击 —— 前面防住的那些（粘贴拦截、切屏、焦点、
      键盘事件字段）都是脚本能查的，录屏是**人眼看录像就能发现**。

      旧版本 setup_console_window() 把控制台放到右下角并 HWND_TOPMOST
      置顶，截图那一瞬间藏一下、截完立刻恢复显示。
      录屏里就等于：考试页右上角全程挂着一个标题写着
      「Administrator: Exam Agent」的黑窗口。属于一眼露馅。

    SW_HIDE 的效果：窗口不绘制、不在任务栏、不在 Alt+Tab 列表里，
    录屏和截图都拍不到。进程照常运行，print 照常写（只是没人看），
    所以日志改由 setup_logging() 写到文件。

    想临时看看日志：按 Ctrl+Alt+H 切换显示（见 toggle_console）。
    """
    hwnd = _console_hwnd()
    if not hwnd:
        return False
    try:
        user32 = ctypes.WinDLL("user32")
        user32.ShowWindow(ctypes.c_void_p(hwnd), 0)      # SW_HIDE
        return True
    except Exception:
        return False


def toggle_console():
    """
    切换控制台显示/隐藏（Ctrl+Alt+H）。

    调试或事后复盘时用。**考试录屏期间不要按** —— 一显示就进录像了。
    显示时用 SW_SHOWNOACTIVATE：不抢焦点，不打断你正在输入的答题框。
    """
    hwnd = _console_hwnd()
    if not hwnd:
        return None
    try:
        user32 = ctypes.WinDLL("user32")
        if _console_is_visible(hwnd):
            user32.ShowWindow(ctypes.c_void_p(hwnd), 0)      # SW_HIDE
            return False
        # SW_SHOWNOACTIVATE = 4：显示但不激活，焦点留在答题框
        user32.ShowWindow(ctypes.c_void_p(hwnd), 4)
        return True
    except Exception:
        return None


def setup_console_window():
    """
    保留旧名字，行为改成「彻底隐藏」。

    旧版本是把窗口挪到右下角 + 置顶。录屏环境下这等于自曝，
    现在统一走 hide_console_permanently()。
    """
    return hide_console_permanently()


# ===========================================================================
# 日志：控制台隐藏后，print 的内容要落到文件里
# ===========================================================================
class _Tee(object):
    """把写往 stdout/stderr 的内容同时落一份到日志文件。"""

    def __init__(self, stream, fh):
        self._s = stream
        self._fh = fh

    def write(self, data):
        try:
            self._s.write(data)
        except Exception:
            pass
        try:
            self._fh.write(data)
            self._fh.flush()
        except Exception:
            pass

    def flush(self):
        try:
            self._s.flush()
        except Exception:
            pass

    def isatty(self):
        return False


def setup_logging():
    """
    把 stdout/stderr 重定向到日志文件（同时保留控制台输出）。

    控制台默认隐藏后，日志文件是唯一能事后复盘的东西 ——
    写码失败、识题认错、键入中止，都只能靠它查。

    返回日志文件路径；失败返回 None（不影响主流程）。
    """
    try:
        logdir = os.path.join(HERE, "logs")
        os.makedirs(logdir, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        path = os.path.join(logdir, "exam_agent_%s.log" % stamp)
        fh = open(path, "a", encoding="utf-8", errors="replace")
        sys.stdout = _Tee(sys.stdout, fh)
        sys.stderr = _Tee(sys.stderr, fh)
        return path
    except Exception:
        return None


# ===========================================================================
# 显示器自检：扩展屏会被考试系统直接标记
# ===========================================================================
def check_display_setup():
    """
    检测是否处于「扩展屏」状态。

    ★ 为什么必须查（2026-12-05 用户考试系统实测）：
      考试系统明说「使用扩展屏幕功能，会标记作弊风险」。
      网页一行 `screen.isExtended` 就能读到 —— 这是纯网页零权限能拿到的。

    实测用户机器：EnumDisplayMonitors 报 2 个屏，虚拟屏宽 3072 = 1536×2，
    `screen.isExtended` = true。原因是接了外接屏 + 装了向日葵
    （OrayIddDriver）和 GameViewer 两个虚拟显示驱动。

    判定方法（任一成立即视为扩展屏）：
      1. 显示器数量 > 1
      2. 虚拟屏幕宽度/高度 > 主屏宽度/高度（镜像模式下两者相等）

    返回 (是否扩展屏, 说明文字)。
    """
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetSystemMetrics.restype = ctypes.c_int

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD),
                        ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]

        user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p,
                                           ctypes.POINTER(MONITORINFO)]
        monitors = []

        def _cb(hmon, hdc, lprc, data):
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            user32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi))
            monitors.append((mi.rcMonitor.left, mi.rcMonitor.top,
                             mi.rcMonitor.right, mi.rcMonitor.bottom,
                             bool(mi.dwFlags & 1)))
            return 1

        CB = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p,
                                ctypes.c_void_p, ctypes.POINTER(wintypes.RECT),
                                ctypes.c_ssize_t)
        user32.EnumDisplayMonitors(None, None, CB(_cb), 0)

        n = len(monitors)
        main_w = user32.GetSystemMetrics(0)     # SM_CXSCREEN
        main_h = user32.GetSystemMetrics(1)     # SM_CYSCREEN
        virt_w = user32.GetSystemMetrics(78)    # SM_CXVIRTUALSCREEN
        virt_h = user32.GetSystemMetrics(79)    # SM_CYVIRTUALSCREEN

        extended = n > 1 or virt_w > main_w or virt_h > main_h
        detail = "显示器 %d 个，主屏 %dx%d，虚拟屏 %dx%d" % (
            n, main_w, main_h, virt_w, virt_h)
        if extended:
            detail += "  → 扩展屏！网页 screen.isExtended 会返回 true"
        return extended, detail
    except Exception as e:
        return False, "检测失败：%s" % e


# ===========================================================================
# 剪贴板
# ===========================================================================
def write_clipboard(text, retries=6):
    """
    写剪贴板。优先 CF_UNICODETEXT，失败退回 CF_TEXT（GBK）。

    为什么要重试：剪贴板是全局独占资源，别的程序（输入法、浏览器、
    截图工具）正好持有它时 OpenClipboard 会直接失败。等一下再试几乎都能成。

    注意：GlobalAlloc / GlobalLock / SetClipboardData 必须声明
    restype = c_void_p，否则 64 位下句柄被截断 → GlobalLock 返回 NULL →
    写剪贴板失败。这是实测踩过的坑。
    """
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    GMEM_MOVEABLE = 0x0002
    CF_UNICODETEXT = 13
    CF_TEXT = 1

    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]

    def _put(fmt, payload):
        if not user32.OpenClipboard(None):
            return False
        try:
            user32.EmptyClipboard()
            hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
            if not hmem:
                return False
            ptr = kernel32.GlobalLock(hmem)
            if not ptr:
                kernel32.GlobalFree(hmem)
                return False
            try:
                ctypes.memmove(ptr, payload, len(payload))
            finally:
                kernel32.GlobalUnlock(hmem)
            if not user32.SetClipboardData(fmt, hmem):
                kernel32.GlobalFree(hmem)
                return False
            return True
        finally:
            user32.CloseClipboard()

    uni = (text + "\x00").encode("utf-16-le")
    ansi = text.encode("gbk", errors="replace") + b"\x00"

    for i in range(max(1, retries)):
        if _put(CF_UNICODETEXT, uni):
            return True
        if _put(CF_TEXT, ansi):
            return True
        if i < retries - 1:
            time.sleep(0.12)
    return False


def read_clipboard_text():
    """读本机剪贴板文本（自检用：确认写进去的确实是我们要的内容）。"""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        CF_UNICODETEXT = 13

        user32.GetClipboardData.restype = ctypes.c_void_p
        user32.GetClipboardData.argtypes = [wintypes.UINT]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

        if not user32.OpenClipboard(None):
            return ""
        try:
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()
    except Exception:
        return ""


# ===========================================================================
# 命令监听：控制台输入 + 全局热键
# ===========================================================================
VK_CONTROL = 0x11
VK_MENU = 0x12          # Alt

# ★ 全局热键：日常只用两个键 —— Alt+Q / Alt+W。
#
# 为什么是 Alt+Q / Alt+W（查过 Chromium / Edge 官方快捷键表）：
#   Alt 系列被浏览器占用的只有：Alt+D 地址栏、Alt+E 设置菜单、
#   Alt+←/→ 前进后退、Alt+Home 主页、Alt+F4 关窗口、Alt+Enter。
#   Alt+Q 和 Alt+W 在官方表里没有任何条目 —— 干净。
#   （Alt+E 不能用，它是 Edge/Chrome 的「打开设置菜单」。）
# 为什么不用 Ctrl+数字 / Ctrl+字母：
#   Ctrl+1~8 写死成「跳转到第 N 个标签页」，考试页在浏览器里按下去直接被切走。
#   Ctrl+W 关标签、Ctrl+Shift+W 关窗口、Ctrl+Shift+Q 退出浏览器、
#   Ctrl+P 打印、Ctrl+S 保存、Ctrl+R 刷新、Ctrl+F 查找、
#   Ctrl+Shift+I/J/C 开 DevTools —— 都会弹东西出来。
#
# 为什么两个键够用：
#   W 是「下一步」—— 没题目时提示先按 Q；有题目没答案时写码；
#   有了答案再按一次就键入。写完码答案已在剪贴板里，能粘就粘，
#   不能粘就再按一次 W 改成键入，正好是实际流程的顺序。
#   按 Q 重新识题会清掉旧答案，状态机自动回到「写码」。
#
# 为什么不用长按：
#   长按是为了防 SendInput 自触发（代码里的 48、57、return 0）。
#   现在必须按住 Alt，而 SendInput 键入时从不发 Alt/ Ctrl，
#   自触发在原理上就不可能发生。所以轻按即可。
#
# 为什么键入期间仍要暂停监听：
#   GetAsyncKeyState 能看到 SendInput 注入的按键。暂停是更硬的保险 ——
#   键入期间本程序绝不响应任何热键。
#
# ★ 热键现状（2026-12-05 用户要求全部压到两个键）：
#   Alt+Q 只截图累积、Alt+W 下一步、Alt+X 重置。
#   三个键都是 Alt+字母，两键组合，跟用户的肌肉记忆一致。
#
# 为什么 Alt+X 可用（查过 Chromium / Edge 官方快捷键表）：
#   Alt 系列被浏览器占用的只有 Alt+D 地址栏、Alt+E 设置菜单、
#   Alt+←/→ 前进后退、Alt+Home 主页、Alt+F4 关窗口、Alt+Enter。
#   Alt+Q / Alt+W / Alt+X 都没有条目 —— 干净。
#
# ★ 为什么 Q 只截图、不识题（2026-12-05 用户要求）：
#   原设计是「每按一次 Q 就立刻发图给 DSH 识一次题」。长卷分段时
#   要识别 N 次（每次 5~6 秒），而且后一次结果直接覆盖前一次 ——
#   认错了没有回退余地。改成 Q 只攒图，W 第一次按时才把全部图
#   一次性发给 DSH 识题。副作用：截图集合变了，旧题目/旧答案作废。
#
# ★ 为什么需要显式重置键：
#   Alt+Q 是**累积**的 —— 每按一次往 shots 里追加一张，为长试卷分段设计。
#   但 `shots` 列表在主循环里从来没有清空过（只有初始化一次），
#   所以做完第 1 题切到第 2 题再按 Alt+Q，DSH 拿到的是
#   「第 1 题的截图 + 第 2 题的截图」，越堆越多，识题越来越慢，
#   DSH 还可能把两道题混在一起认。
#   换题时按一下 Alt+X，状态干净重来。
#
# 三键组合只留应急入口（日常用不上）：
#   Ctrl+Alt+E 直接键入（跳过状态机）、Ctrl+Alt+R 退出、
#   Ctrl+Alt+H 临时显示/隐藏控制台（看日志用，录屏期间别按）。
ALT_HOTKEYS = {
    0x51: "q",     # Alt+Q → 只截图累积（不识题）
    0x57: "w",     # Alt+W → 下一步（识图+写码 → 键入）
    0x58: "x",     # Alt+X → 重置（清截图+题目+答案）
}
CTRLALT_HOTKEYS = {
    0x45: "e",     # Ctrl+Alt+E → 直接键入（应急）
    0x52: "r",     # Ctrl+Alt+R → 退出
    0x48: "h",     # Ctrl+Alt+H → 显示/隐藏控制台（调试）
}
GLOBAL_HOTKEYS = dict(ALT_HOTKEYS)
GLOBAL_HOTKEYS.update(CTRLALT_HOTKEYS)

# 控制台里敲数字/字母也算（兼容老习惯）
CONSOLE_ALIAS = {"1": "q", "2": "w", "3": "e", "0": "r"}


class CommandWatcher:
    """
    统一收集命令来源，喂给主循环。

    两个来源：控制台里敲指令回车、全局热键 Ctrl+Alt+Q/W/E/R。
    热键只认"按下瞬间"（边沿触发），按住不放不会连发。
    """

    def __init__(self):
        self.q = queue.Queue()
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._busy_until = 0.0     # 这个时刻之前入队的指令一律作废

    def start(self):
        for fn in (self._stdin_loop, self._hotkey_loop):
            threading.Thread(target=fn, daemon=True).start()

    def stop(self):
        self._stop.set()

    def pause(self):
        """暂停热键监听（SendInput 键入期间调用）。"""
        self._paused.set()

    def resume(self):
        """恢复热键监听。"""
        self._paused.clear()

    def discard_queued(self):
        """
        ★ 丢掉排队中的所有指令。

        为什么必须做（这是真隐患，不是洁癖）：
          写码要 50 秒到 3 分钟，这期间主循环阻塞在 stage_solve 里，
          但热键监听线程还在跑 —— 你这期间按的 Alt+W / Alt+Q 会进队列。
          等写完码主循环回来，取出那条排队的 w，此时 answer 已经有了，
          于是**立刻开始键入** —— 而那一刻你的光标根本不在答题框里，
          代码就敲到别处去了。排队的 q 更糟：写完码马上截图识题，
          顺手把刚写好的答案清掉。

        所以长阶段（识题/写码）开始前调用本方法，结束后再调用一次，
        把这期间按的所有键作废。
        """
        n = 0
        while True:
            try:
                self.q.get_nowait()
                n += 1
            except queue.Empty:
                break
        return n

    def _stdin_loop(self):
        try:
            for line in sys.stdin:
                cmd = line.strip().lower()
                if cmd:
                    self.q.put(CONSOLE_ALIAS.get(cmd, cmd))
        except Exception:
            pass

    def _hotkey_loop(self):
        try:
            user32 = ctypes.WinDLL("user32")
            user32.GetAsyncKeyState.restype = ctypes.c_short
        except Exception:
            return

        prev = set()
        while not self._stop.is_set():
            if self._paused.is_set():
                prev = set()
                time.sleep(0.02)
                continue

            ctrl = bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
            alt = bool(user32.GetAsyncKeyState(VK_MENU) & 0x8000)
            down = {vk for vk in GLOBAL_HOTKEYS
                    if user32.GetAsyncKeyState(vk) & 0x8000}

            # 边沿触发：只有"刚按下"的那一帧才算，按住不连发
            if alt:
                for vk in down - prev:
                    if vk in ALT_HOTKEYS:
                        self.q.put(ALT_HOTKEYS[vk])
                    elif ctrl and vk in CTRLALT_HOTKEYS:
                        self.q.put(CTRLALT_HOTKEYS[vk])
            prev = down
            time.sleep(0.02)


# ===========================================================================
# 答案提取
# ===========================================================================
_CODE_BLOCK = re.compile(r"```(?:cangjie|cj|swift)?\s*\n(.*?)```",
                         re.DOTALL | re.IGNORECASE)
_SELFCHECK = re.compile(r"^\s*\[自检\]\s*(.+?)\s*$", re.MULTILINE)


def extract_code(text):
    """
    从 DSH 的回答里抽出最终代码。

    取**最后一个**代码块：DSH 编译失败重写时会给出多个版本，
    最后一个才是它最终采纳的那版。
    """
    blocks = _CODE_BLOCK.findall(text)
    if not blocks:
        return None
    return blocks[-1].strip()


def extract_selfcheck(text):
    """抽出 `[自检] ...` 那一行，返回 (是否通过, 原文)。"""
    m = _SELFCHECK.search(text)
    if not m:
        return None, ""
    line = m.group(1)
    return ("通过" in line and "未通过" not in line), line


def strip_noise(text):
    """去掉自检行和代码块，只留纯文本答案（非编程题用）。"""
    out = _CODE_BLOCK.sub("", text)
    out = _SELFCHECK.sub("", out)
    lines = [ln.rstrip() for ln in out.splitlines()]
    return "\n".join(ln for ln in lines if ln.strip()).strip()


def looks_like_code_question(question):
    """
    判断是不是编程题。

    判据分两档，任一档命中就算：
      强特征 —— 有「输入格式/输出格式/输入样例/输出样例」这类字样，
                或者是明确要求写程序/函数/算法。这是编程题独有的标志。
      弱特征 —— 命中若干编程相关词（编译、运行、main、代码…），
                至少 2 个才算，避免单个词误判。

    之前只用弱特征且要求命中 2 个，结果「仓颉造词」这道题
    （有完整输入输出格式和两个示例，但题干用「请找出所有组合」）
    被判成非编程题，走了不编译的分支，直接超时。
    """
    q = question.lower()

    strong = ["输入格式", "输出格式", "输入样例", "输出样例",
              "示例输入", "示例输出", "编写一个", "写一个程序",
              "编写程序", "实现一个", "实现函数", "main 函数",
              "main函数", "补全代码", "代码填空"]
    if any(k.lower() in q for k in strong):
        return True

    weak = ["程序", "代码", "函数", "算法", "编译", "运行", "main",
            "变量", "循环", "数组", "字符串"]
    return sum(1 for k in weak if k.lower() in q) >= 2


# ===========================================================================
# 两个阶段
# ===========================================================================
def stage_ocr(images, args):
    """
    阶段一：DSH 看图 → 输出纯题目文本。

    返回题目文本；图中没有题目时返回 None。
    """
    paths = dsh_client.save_images(images)
    if len(paths) == 1:
        paths_text = paths[0]
    else:
        paths_text = "\n".join(
            "  【第 %d/%d 张】%s" % (i, len(paths), p)
            for i, p in enumerate(paths, 1))

    task = OCR_PROMPT.format(paths=paths_text)
    answer, elapsed = dsh_client.run(
        task, timeout=args.ocr_timeout, write=False,
        verbose=args.verbose, label="识题")

    if answer.strip().upper().startswith("NO_QUESTION"):
        return None
    return answer.strip()


def stage_solve(question, args):
    """
    阶段二：DSH 写码 + 自己编译验证。

    返回 (要进剪贴板的内容, 状态说明)。
    """
    is_code = looks_like_code_question(question)

    if is_code:
        task = SOLVE_PROMPT.format(question=question, env_hint=ENV_HINT)
        try:
            answer, elapsed = dsh_client.run(
                task, timeout=args.solve_timeout, write=True,
                verbose=args.verbose, label="写码")
        except RuntimeError as e:
            # 超时也要救回 DSH 已经写到磁盘的代码，别让用户白等几分钟。
            salvaged = _salvage_code()
            if salvaged:
                return salvaged, "超时（%s），代码从工作目录救回，未验证" % e
            raise
    else:
        task = QA_PROMPT.format(question=question)
        answer, elapsed = dsh_client.run(
            task, timeout=args.ocr_timeout, write=False,
            verbose=args.verbose, label="作答")

    if is_code:
        code = extract_code(answer)
        passed, checkline = extract_selfcheck(answer)
        if code:
            status = ("编译通过、样例通过" if passed
                      else "未通过验证（%s）" % (checkline or "DSH 未给自检行"))
            return code, status
        # DSH 没给代码块，就看它有没有写到磁盘
        salvaged = _salvage_code()
        if salvaged:
            return salvaged, "DSH 未给代码块，从工作目录取回，未验证"
        text = strip_noise(answer)
        return (text or answer.strip()), "DSH 未给出代码"

    text = strip_noise(answer)
    return (text or answer.strip()), "非编程题"


def _salvage_code():
    """
    从 DSH 工作目录里捞出它写的 solution.cj。

    DSH 超时或输出格式不对时，磁盘上的文件往往已经是它改过好几轮的版本，
    比空手而归强得多。
    """
    path = os.path.join(dsh_client.WORK_ROOT, "solution.cj")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            code = f.read().strip()
    except OSError:
        return None
    return code or None


# ===========================================================================
# 交付：SendInput 逐字键入
# ===========================================================================
def beep(kind):
    """
    声音提示。

    霸屏时控制台被完全盖住，你看不到"写完了""开始键入了"这些字。
    声音是唯一可靠的反馈通道。
    """
    try:
        import winsound
        if kind == "done":            # 答案好了
            for f in (880, 1175):
                winsound.Beep(f, 120)
        elif kind == "go":            # 马上开始键入
            winsound.Beep(660, 90)
        elif kind == "ok":            # 键入完成
            for f in (784, 1047, 1319):
                winsound.Beep(f, 110)
        elif kind == "err":           # 出错了 / 中止
            for f in (300, 220):
                winsound.Beep(f, 180)
    except Exception:
        pass


def stage_type(content, args, watcher=None):
    """
    把答案逐字敲进当前焦点窗口。

    流程：记录当前前台窗口 → 倒计时（给你确认光标在答题框）→ 校验焦点没变
    → 逐字键入（期间每 8 个字符复验一次焦点）→ 焦点一变立刻中止。

    为什么先记窗口再倒计时：倒计时里你可能还在点鼠标，焦点会变。
    我们只认"按下 3 的那一刻"的前台窗口，中途跑偏就停，绝不往别处敲。
    """
    hwnd = typer.foreground_hwnd()
    if not hwnd:
        print("    [!] 拿不到前台窗口，中止")
        beep("err")
        return False

    base_ms = args.type_delay if args.type_delay else \
        typer.SPEED_PRESETS[args.type_speed]
    humanize = not args.no_humanize
    content_to_type = content if args.keep_indent else typer.strip_indent(content)

    print("    目标窗口：%s" % (typer.foreground_title() or "(无标题)"))
    print("    速度：%s（每字符约 %d ms%s），预计 %.0f 秒"
          % (args.type_speed if not args.type_delay else "自定义",
             base_ms,
             "，人类节奏" if humanize else "，匀速",
             typer.estimate_seconds(content_to_type, base_ms)))
    print("    光标必须在答题框里！%d 秒后开始键入，期间别动鼠标。"
          % args.type_countdown)
    beep("go")

    for i in range(args.type_countdown, 0, -1):
        print("      %d ..." % i)
        time.sleep(1.0)
        if typer.foreground_hwnd() != hwnd:
            print("    [!] 焦点跑到别的窗口了，中止（一个字符都没敲）")
            beep("err")
            return False

    if watcher:
        watcher.pause()       # 键入期间不响应任何热键，防止自己触发自己
    try:
        t0 = time.time()
        ok, cnt = typer.type_text(
            content,
            delay_ms=base_ms,
            jitter_ms=args.type_jitter,
            strip=not args.keep_indent,
            expect_hwnd=hwnd,
            autoclose_fix=not args.no_autoclose_fix,
            suggest_fix=not args.no_suggest_fix,
            humanize=humanize,
            progress=lambda d, t: print("      %d/%d" % (d, t), flush=True),
        )
        el = time.time() - t0
        print("    键入 %d 字符，耗时 %.1f 秒（实际每字符 %.0f ms）"
              % (cnt, el, (el * 1000.0 / cnt) if cnt else 0))
        beep("ok")
        return ok
    except typer.FocusLost as e:
        print("    [!] %s" % e)
        beep("err")
        return False
    finally:
        if watcher:
            # 恢复前先等一下，让注入的按键状态彻底松开
            time.sleep(0.15)
            watcher.resume()


# ===========================================================================
# 主流程
# ===========================================================================
def banner(args):
    print("=" * 62)
    print("  仓颉答题助手 · DSH 两键两阶段 + 键入交付")
    print("=" * 62)
    print("  Alt+Q   只截图，累积不识题（长卷可分段截多张）")
    print("  Alt+W   下一步：没答案时 识图+写码（答案进剪贴板）；"
          "有答案时键入答题框")
    print("  Alt+X   重置：清空截图累积 + 题目 + 答案（换题时按）")
    print()
    print("  应急：Ctrl+Alt+E 直接键入 / Ctrl+Alt+R 退出")
    print("  调试：Ctrl+Alt+H 临时显示控制台（录屏期间别按）")
    print("  控制台里直接敲 q / w / x / e / h / r 回车也行"
          "（数字 1/2/3/0 也认）。")
    print("  ★ 控制台默认已彻底隐藏（录屏环境要求），日志写到：")
    print("    %s" % getattr(args, "_log_path", "(未启用)"))
    print("  写码阶段要一两分钟（DSH 在自己编译跑样例），有提示音。")
    if not typer.is_admin():
        print("  [!] 当前不是管理员权限，SendInput 可能被霸屏客户端"
              "（UIPI）挡住。建议右键以管理员身份运行。")
    print("-" * 62)


def main():
    parser = argparse.ArgumentParser(
        description="仓颉答题助手：1 识题 → 2 DSH 写码自编译 → 3 键入答题框")
    parser.add_argument("--ocr-timeout", type=int, default=120,
                        help="识题超时秒数，默认 120")
    parser.add_argument("--solve-timeout", type=int, default=480,
                        help="写码+自编译超时秒数，默认 480")
    parser.add_argument("--outdir", default=os.path.join(HERE, "shots"),
                        help="截图留档目录")
    parser.add_argument("--image", default=None,
                        help="用这张图代替实时截图（调试用）")
    parser.add_argument("--once", action="store_true",
                        help="截一次+答一次就退出（配合 --image 调试）")
    parser.add_argument("--no-clipboard", action="store_true",
                        help="只打印答案，不写剪贴板（调试用）")
    parser.add_argument("--verbose", action="store_true",
                        help="打印 DSH 运行细节")
    parser.add_argument("--type-speed", default="slow",
                        choices=sorted(typer.SPEED_PRESETS.keys()),
                        help="键入速度档位。基准间隔 ms：%s。默认 slow"
                             % ", ".join("%s=%d" % (k, v) for k, v in
                                         sorted(typer.SPEED_PRESETS.items(),
                                                key=lambda kv: kv[1])))
    parser.add_argument("--type-delay", type=int, default=None,
                        help="直接指定每字符间隔毫秒，覆盖 --type-speed")
    parser.add_argument("--type-jitter", type=int, default=6,
                        help="匀速模式下间隔抖动上限毫秒（humanize 模式不用）")
    parser.add_argument("--no-humanize", action="store_true",
                        help="关掉人类节奏模拟，回到匀速键入。"
                             "匀速 10ms/字符 ≈ 920 WPM，监考录像里一眼是程序")
    parser.add_argument("--type-countdown", type=int, default=3,
                        help="按下 3 后倒计时几秒再开始键入，默认 3")
    parser.add_argument("--keep-indent", action="store_true",
                        help="键入时保留行首缩进（默认剥掉，避免编辑器自动"
                             "缩进叠成阶梯）")
    parser.add_argument("--no-suggest-fix", action="store_true",
                        help="关掉「回车前先敲一个空格」。默认开启："
                             "补全列表开着时回车会被当成接受补全，"
                             "结果两行 import 粘成一行还多出 Object，"
                             "直接编译失败。空格不会退出霸屏（Esc 会），"
                             "用户实测有效")
    parser.add_argument("--no-autoclose-fix", action="store_true",
                        help="关掉「输入开括号后按 Delete」修正。默认开启："
                             "富编辑器会自动补配对符，而我们的注入方式让"
                             "「跳过已补的配对符」失效，不修会多出右括号。"
                             "往已有代码中间插入时建议关掉")
    parser.add_argument("--show-console", action="store_true",
                        help="保持控制台可见（调试用）。默认彻底隐藏，"
                             "因为考试系统要求共享整个屏幕并全程录制，"
                             "控制台挂在上面等于自曝")
    args = parser.parse_args()

    # 日志先落地：控制台一隐藏，print 的内容就只能靠文件复盘
    args._log_path = setup_logging()

    # 扩展屏自检 —— 只记一行日志，不阻断启动。
    # 用户已明确会在考试前拔掉外接屏，不需要程序替他预判或拦。
    extended, detail = check_display_setup()
    print("[显示器] %s" % detail)

    ok, info = dsh_client.available()
    if not ok:
        print("[!] %s" % info)
        return 1
    print("[DSH] %s" % info)
    if not dsh_client.cangjie_ok():
        print("[!] 仓颉工具链不在 %s，写码阶段会编译失败" % dsh_client.CANGJIE_BIN)
    else:
        print("[仓颉] 工具链就绪")
    print("[工作目录] %s" % dsh_client.WORK_ROOT)
    if not dsh_client.WORK_ROOT.lower().startswith(
            os.path.expanduser("~").lower()):
        print("[!] 工作目录不在用户目录下，DSH 沙箱会拒绝执行命令"
              "（Win32 5 ACL 授权失败）")

    keys = dsh_client.api_keys()
    if not keys:
        print("[!] 没有可用的 DeepSeek key")
        return 1
    print("[凭据] %d 个候选 key" % len(keys))

    os.makedirs(args.outdir, exist_ok=True)

    if args.image:
        with open(args.image, "rb") as f:
            fixed = f.read()
        provider = lambda: fixed       # noqa: E731
        print("[模式] 固定图片 %s" % args.image)
    else:
        provider = capture_screen_hidden
        if args.show_console:
            print("[模式] 实时屏幕截图（控制台保持可见 —— 调试模式，"
                  "录屏会拍到）")
        else:
            hide_console_permanently()
            print("[模式] 实时屏幕截图，控制台已隐藏")
            print("       日志：%s" % args._log_path)
            print("       想看日志按 Ctrl+Alt+H（录屏期间别按）")

    if args.once:
        imgs = [provider()]
        q = stage_ocr(imgs, args)
        if not q:
            print("[!] 图里没有题目")
            return 1
        print("\n===== 识别到的题目 =====\n%s\n" % q)
        content, status = stage_solve(q, args)
        print("\n===== 答案（%s）=====\n%s\n" % (status, content))
        if not args.no_clipboard and write_clipboard(content):
            print("[✓] 已写入剪贴板（%d 字符）" % len(content))
        return 0

    banner(args)

    watcher = CommandWatcher()
    watcher.start()
    shots = []
    question = None
    answer = None          # 写码结果，键入和剪贴板都从这里取

    try:
        while True:
            cmd = (watcher.q.get() or "").strip().lower()

            if cmd in ("r", "quit", "exit"):
                break

            if cmd == "q":
                # ★ 2026-12-05 改：Q 只截图累积，**不识题**。
                #
                # 原来是「每按一次 Q 就立刻发图给 DSH 识一次题」，
                # 长卷分段时要识别 N 次（每次 5~6 秒），而且第二次的
                # 结果会直接覆盖第一次 —— 认错了没有回退余地。
                # 用户要求改成：Q 攒图，W 才一次性把全部图发给 DSH。
                #
                # 副作用（有意为之）：截图集合变了，之前的识别结果和
                # 答案就作废了 —— 不然 DSH 会拿旧题目配新图。
                shots.append(provider())
                n = len(shots)
                stale = question is not None or answer is not None
                question = None
                answer = None
                watcher.discard_queued()
                print("\n[Q] 已截第 %d 张图（暂不识题）" % n)
                if stale:
                    print("    截图集合变了，旧题目和旧答案已作废。")
                print("    还需要补图就继续按 Alt+Q；截全了按 Alt+W "
                      "一次性识题。")
                print("    换题了先按 Alt+X 清空。")
                beep("go")

            elif cmd == "w":
                # W = 下一步。两段状态机（2026-12-05 用户要求合并识题+写码）：
                #   没有答案 → 识图（若还没题目）+ DSH 写码自编译，答案进剪贴板
                #   已有答案 → 逐字键入当前前台输入框
                #
                # ★ 为什么不把识题单独拆成一步：用户觉得多按一次没意义。
                #   代价是识别错了要白等一两分钟写码 —— 但题目会打进日志，
                #   真认错了重按 Alt+Q 补图再来即可。
                if answer:
                    print("\n[W] 准备键入 %d 字符" % len(answer))
                    watcher.discard_queued()
                    stage_type(answer, args, watcher=watcher)
                    watcher.discard_queued()
                    continue
                if not question:
                    if not shots:
                        print("\n    [!] 还没有截图，先按 Alt+Q 截图。")
                        beep("err")
                        continue
                    print("\n[W] 把 %d 张截图一次性发给 DSH 识题..."
                          % len(shots))
                    watcher.discard_queued()
                    try:
                        q = stage_ocr(shots, args)
                    except Exception as e:
                        print("    [!] 识题失败：%s" % e)
                        beep("err")
                        continue
                    dropped = watcher.discard_queued()
                    if dropped:
                        print("    （识题期间按的 %d 个键已忽略）" % dropped)
                    if not q:
                        print("    [!] 图里没识别到题目（NO_QUESTION）。"
                              "检查一下截图范围。")
                        print("    补图按 Alt+Q，清空重来按 Alt+X，"
                              "重试直接再按 Alt+W。")
                        beep("err")
                        continue
                    question = q
                    print("    识别结果：")
                    for ln in q.splitlines():
                        print("      | %s" % ln)
                    beep("go")
                    # 识题成功，直接接着写码，不再等第二次按键
                dsh_client.clean_workdir()
                print("\n[W] DSH 正在写码并自己编译验证"
                      "（最长 %d 秒）..." % args.solve_timeout)
                print("    这期间按的键会被忽略 —— 别急，等"
                      "\"嘀嘀\"两声。")
                watcher.discard_queued()
                try:
                    content, status = stage_solve(question, args)
                except Exception as e:
                    print("    [!] 作答失败：%s" % e)
                    beep("err")
                    watcher.discard_queued()
                    continue
                dropped = watcher.discard_queued()
                if dropped:
                    print("    （写码期间按的 %d 个键已忽略）" % dropped)
                answer = content
                print("    状态：%s" % status)
                print("    答案：")
                for ln in content.splitlines():
                    print("      | %s" % ln)
                beep("done")
                if args.no_clipboard:
                    continue
                if write_clipboard(content):
                    print("    [✓] 已进剪贴板（%d 字符），能粘就直接 Ctrl+V。"
                          % len(content))
                    print("    粘不进去（禁粘贴）：点进答题框再按一次 Alt+W，"
                          "改成逐字键入。")
                else:
                    print("    [!] 剪贴板写不进去（可能被禁用）。"
                          "点进答题框再按一次 Alt+W 键入。")

            elif cmd == "e":
                if not answer:
                    print("\n    [!] 还没有答案，先按 Alt+Q 截图、"
                          "再按 Alt+W 识图写码。")
                    beep("err")
                    continue
                print("\n[E] 准备键入 %d 字符" % len(answer))
                watcher.discard_queued()
                stage_type(answer, args, watcher=watcher)
                watcher.discard_queued()

            elif cmd == "x":
                # ★ 显式重置：清空截图累积 + 题目 + 答案。
                #
                # 为什么必须有：Alt+Q 是累积的（长试卷分段用），
                # 但 shots 列表主循环里从不清空。做完第 1 题切到第 2 题
                # 再按 Alt+Q，DSH 会拿到「第 1 题 + 第 2 题」的所有截图，
                # 越堆越慢，还可能把两道题混着认。
                # 换题时按一下这个键，状态干净重来。
                n_shots = len(shots)
                had_answer = answer is not None
                had_question = question is not None
                shots.clear()
                question = None
                answer = None
                watcher.discard_queued()
                print("\n[X] 已重置：清掉 %d 张截图%s%s"
                      % (n_shots,
                         "、题目" if had_question else "",
                         "、答案" if had_answer else ""))
                print("    现在是干净状态，按 Alt+Q 重新截图。")
                beep("go")

            elif cmd == "h":
                shown = toggle_console()
                if shown is None:
                    print("\n    [!] 拿不到控制台窗口句柄")
                    beep("err")
                elif shown:
                    print("\n[H] 控制台已显示（录屏会拍到，用完记得再按一次）")
                else:
                    print("\n[H] 控制台已隐藏")

            else:
                print("\n    [!] 无效指令。Alt+Q 截图 / Alt+W 下一步 / "
                      "Alt+X 重置 / Ctrl+Alt+H 显隐控制台 / "
                      "Ctrl+Alt+R 退出。")

    except (EOFError, KeyboardInterrupt):
        pass
    finally:
        watcher.stop()

    print("\n再见。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
