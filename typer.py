# -*- coding: utf-8 -*-
"""
typer.py —— 用 SendInput 把文本逐字敲进当前焦点窗口

为什么不用剪贴板：
    网页"禁止粘贴"通常就三招，全在 JS 层：
        el.addEventListener('paste', e => e.preventDefault());
        el.addEventListener('drop', e => e.preventDefault());
        el.addEventListener('beforeinput', e => {
            if (e.inputType === 'insertFromPaste') e.preventDefault();
        });
    SendInput 完全不碰剪贴板，它把 Unicode 字符当键盘事件发给前台窗口。
    Chrome 收到的是硬件驱动层输入，事件 isTrusted 为 **true** ——
    网页拿到的就是"用户真的在敲键盘"，inputType 是 insertText 不是
    insertFromPaste。实测粘贴拦截次数 0。

★ 64 位下 INPUT 结构体必须显式定义对齐，否则 SendInput 直接失败。
  KEYBDINPUT.dwExtraInfo 是 ULONG_PTR（64 位），用 c_ulong 会被截断。

★ 目标窗口是管理员权限进程时，SendInput 会被 UIPI 挡住。
  霸屏客户端经常是提权运行的，所以本模块提供 ensure_admin()，
  启动时自检并提示提权。
"""

import ctypes
import random
import sys
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# 64 位下 ULONG_PTR 是 8 字节
ULONG_PTR = (ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8
             else ctypes.c_ulong)

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_RETURN = 0x0D
VK_TAB = 0x09
VK_DELETE = 0x2E

# 会触发富编辑器「自动补全配对符」的开括号/引号
AUTO_CLOSE_OPENERS = '([{"\''


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _InputUnion(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]


INPUT_KEYBOARD = 1

user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT


# ---------------------------------------------------------------------------
# 权限
# ---------------------------------------------------------------------------
def is_admin():
    """当前进程是否管理员权限。"""
    try:
        return bool(ctypes.WinDLL("shell32").IsUserAnAdmin())
    except Exception:
        return False


def ensure_admin(relaunch=True):
    """
    不是管理员就提权重启自己。

    为什么必须：UIPI（用户界面特权隔离）会挡住低完整性进程向高完整性
    窗口发输入。霸屏客户端通常提权运行，不提权 SendInput 全部静默失败 ——
    表现是"按了没反应"，不报错，最难查。
    """
    if is_admin():
        return True
    if not relaunch:
        return False
    try:
        shell32 = ctypes.WinDLL("shell32")
        shell32.ShellExecuteW.restype = wintypes.HINSTANCE
        # SW_SHOWNORMAL = 1
        rc = shell32.ShellExecuteW(
            None, "runas", sys.executable,
            " ".join('"%s"' % a for a in sys.argv), None, 1)
        return rc > 32
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 单次输入
# ---------------------------------------------------------------------------
def _send(inputs):
    n = user32.SendInput(len(inputs), (INPUT * len(inputs))(*inputs),
                         ctypes.sizeof(INPUT))
    return n == len(inputs)


def send_char(ch):
    """用 KEYEVENTF_UNICODE 通道发一个字符（不依赖键盘布局/输入法）。"""
    code = ord(ch)
    down = INPUT(INPUT_KEYBOARD,
                 _InputUnion(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, 0)))
    up = INPUT(INPUT_KEYBOARD,
               _InputUnion(ki=KEYBDINPUT(0, code,
                                         KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                                         0, 0)))
    return _send([down, up])


def send_vk(vk):
    """发一个虚拟键（回车、Tab 等编辑器需要特殊处理的键）。"""
    down = INPUT(INPUT_KEYBOARD, _InputUnion(ki=KEYBDINPUT(vk, 0, 0, 0, 0)))
    up = INPUT(INPUT_KEYBOARD,
               _InputUnion(ki=KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, 0)))
    return _send([down, up])


def send_combo(*vks):
    """
    发组合键：按住前面所有键，敲最后一个键，再逆序全部松开。

    例：send_combo(VK_CONTROL, VK_V) 相当于 Ctrl+V。
    不能用 send_vk 连发 —— send_vk 是"按下+松开"成对的，
    那样 Ctrl 会先被松开，组合键就散了。
    """
    inputs = []
    for vk in vks:
        inputs.append(INPUT(INPUT_KEYBOARD,
                            _InputUnion(ki=KEYBDINPUT(vk, 0, 0, 0, 0))))
    for vk in reversed(vks):
        inputs.append(INPUT(INPUT_KEYBOARD,
                            _InputUnion(ki=KEYBDINPUT(
                                vk, 0, KEYEVENTF_KEYUP, 0, 0))))
    return _send(inputs)


# ---------------------------------------------------------------------------
# 人类节奏模拟
# ---------------------------------------------------------------------------
# ★ 键入速度为什么要"像人"：
#   早期版本是 10ms/字符 ≈ 每秒 77 字符 ≈ 920 WPM。真人打字快手也就
#   100~120 WPM，这个速度在监考录像和键盘事件记录里一眼就是程序。
#   现在用「档位」控制，底层是每个字符的基准间隔（毫秒）。
#
#   WPM 换算：1 WPM ≈ 5 字符/分钟（含空格），所以
#       基准间隔 ms = 60000 / (WPM * 5)
#   80 WPM  → 150 ms/字符
#   40 WPM  → 300 ms/字符   （打字慢的人）
#   25 WPM  → 480 ms/字符   （很慢，接近"看着键盘找键"）
SPEED_PRESETS = {
    "fast":    90,     # 约 130 WPM，快手
    "normal":  150,    # 约 80 WPM，一般
    "slow":    260,    # 约 46 WPM，打字偏慢（默认）
    "slower":  380,    # 约 32 WPM，很慢
    "crawl":   520,    # 约 23 WPM，一个键一个键找
}

# 这些字符敲完要多停一下 —— 真人找符号键比找字母慢
SLOW_AFTER_CHARS = set("(){}[]<>;:,.!?\"'\\|&^%$#@~`")

# 词间/行间的"想一下"停顿倍数
WORD_PAUSE_FACTOR = 1.6      # 空格之后
LINE_PAUSE_FACTOR = 2.6      # 回车之后（要看一眼下一行写什么）


def human_delay(base_ms, prev_ch, ch):
    """
    给出一个"像人"的击键间隔（毫秒）。

    真人打字不是匀速的：同一串字母里快慢不一，换符号、换行、
    换词时都要多停一下。这里用 base_ms 做基准，按上下文加系数，
    再叠加随机抖动（正负都有，而不是只加不减 —— 只加不减会让
    平均速度比基准慢一截）。

    返回值 >= base_ms * 0.5（不会快到离谱）。
    """
    f = 1.0

    if ch in SLOW_AFTER_CHARS:
        f *= 1.35                    # 找符号键
    if prev_ch in SLOW_AFTER_CHARS:
        f *= 1.15                    # 符号后面那一下也要缓
    if ch == " ":
        f *= 1.10
    if prev_ch == " ":
        f *= WORD_PAUSE_FACTOR       # 词间停顿
    if prev_ch == "\n":
        f *= LINE_PAUSE_FACTOR       # 行间停顿：要看下一行

    # 随机抖动：围绕基准上下浮动，幅度 ±35%
    f *= random.uniform(0.65, 1.35)

    # 偶尔走神/看屏幕：约每 45 个字符一次额外停顿
    if random.random() < 0.022:
        f *= random.uniform(1.8, 3.2)

    return max(base_ms * 0.5, base_ms * f)


def estimate_seconds(text, base_ms):
    """按档位估算键入耗时（秒），给用户一个心理预期。"""
    n = len(text)
    lines = text.count("\n")
    # 基准 + 行间停顿 + 少量符号停顿的粗略估计
    return (n * base_ms + lines * base_ms * (LINE_PAUSE_FACTOR - 1)
            + n * 0.12 * base_ms) / 1000.0


# ---------------------------------------------------------------------------
# 整段键入
# ---------------------------------------------------------------------------
def strip_indent(text):
    """
    剥掉每行行首缩进。

    为什么：在线代码编辑器（Monaco / CodeMirror）在你按回车后会自动补
    上一行的缩进。如果键入时还带着行首空格，缩进会一层层叠加成阶梯状，
    代码直接不能编译。剥掉后由编辑器自己重新缩进。
    """
    out = []
    for line in text.splitlines():
        out.append(line.lstrip(" \t"))
    return "\n".join(out)


def type_text(text, delay_ms=8, jitter_ms=6, strip=True, newline_delay_ms=25,
              progress=None, should_stop=None, expect_hwnd=None,
              check_every=8, warmup_ms=0, first_slow_chars=0,
              first_slow_factor=3.0, non_ascii_delay_ms=0,
              autoclose_fix=False, humanize=False, suggest_fix=False):
    """
    把文本逐字敲进当前焦点窗口。

    参数
        delay_ms         每个字符之间的基础延迟（毫秒）
        jitter_ms        随机抖动上限，让击键间隔不那么机械
        strip            是否剥掉行首缩进（在线编辑器建议 True）
        newline_delay_ms 回车后额外等待，给编辑器反应时间
        progress         回调 (已敲字符数, 总数)
        should_stop      回调，返回 True 则中止
        expect_hwnd      ★安全闸：只允许敲进这个窗口句柄。传 None 表示不校验
                         （不建议）。校验不通过直接抛 FocusLost，一个字符都不敲。
        check_every      每敲多少个字符重新校验一次焦点
        warmup_ms        开敲前先静默等待的毫秒数。给富编辑器（Monaco 这类）
                         完成焦点切换、初始化的时间 —— 实测不预热会丢开头的字。
        first_slow_chars 开头多少个字符按 first_slow_factor 倍速放慢
        first_slow_factor 开头字符的延迟倍数
        non_ascii_delay_ms 敲非 ASCII 字符（中文等）前后各等这么久。
                         留着以防万一 —— 实测中文并不是丢行的原因
                         （纯 ASCII 代码也一样错），真正原因是 autoclose_fix
                         里说的自动补括号。默认 0，不加这个延迟。
        autoclose_fix    ★ 输入开括号/引号后立刻按一次 Delete，删掉富编辑器
                         自动补上的配对符。

                         为什么需要（实测根因）：Monaco 这类编辑器的
                         「自动补全配对符」会触发，但「输入右括号时跳过
                         已补的那个」（type-over）不触发 —— 因为跳过逻辑
                         依赖 keydown 事件，而我们用 KEYEVENTF_UNICODE
                         注入的字符只有文本输入事件。结果是代码里每个
                         `{` 都留下一个多余的 `}`，还会挤乱后面的换行，
                         最终敲出的是编译不过的坏代码。
                         实测：不修的话 `main(): Int64 {` + 回车后编辑器里
                         变成 3 行（多出缩进行和 `}`）。

                         风险：编辑器不自动补全时，Delete 会删掉光标后的
                         一个字符。在空编辑器里从零键入完整答案时无害；
                         如果你是往已有代码中间插入，别开这个。
        suggest_fix       ★★ 敲回车前先敲一个空格，把编辑器的自动补全弹窗顶掉。

                         为什么必须做（实测根因，2026-12-05 用户真实事故）：
                         敲 `import std.collection.*` 后编辑器弹出补全列表
                         （第一项是 `Object`），此时按回车 → **回车被当成
                         「接受补全」而不是换行**。结果：
                             敲入  import std.collection.*⏎import std.convert.*⏎
                             得到  import std.collection.*Objectimport std...
                                                  ↑插入了 Object   ↑换行被吞
                         两行 import 粘成一行 + 多出 `Object` → 直接编译失败：
                         `expected ';' or '<NL>', found 'Object'`。

                         为什么用空格而不是 Esc：
                         Esc 会退出霸屏（用户明确否决）。空格是最安全的
                         「非提交字符」—— 它不属于补全的提交字符（commit
                         character），敲下去只会让弹窗失去匹配而收起，不会
                         接受任何候选项。**用户 2026-12-05 在真实答题环境
                         实测：换行前先敲空格，补全弹窗不会再吞回车。**

                         副作用：每行行尾会多一个空格。Cangjie/C 系语言里
                         行尾空白不影响编译，可以不管。
        humanize         ★ 按人类节奏变速（默认建议开启）。
                         匀速 10ms/字符 ≈ 920 WPM，在监考录像和键盘事件
                         记录里一眼就是程序。开启后按 base_ms 基准，
                         符号后、词间、行间分别加停顿，并叠加随机抖动
                         和偶发走神。见 human_delay()。
                         关掉就是旧的匀速行为。

    返回 (是否完整敲完, 实际敲入字符数)。

    抛出
        FocusLost        焦点不在 expect_hwnd 上，或键入途中被别的窗口抢走。

    ★ 为什么必须有 expect_hwnd：
      SendInput 发给的是"当前前台窗口"，不指定目标。实测中出现过焦点
      被游戏窗口抢走、代码被敲进游戏聊天框的事故。键盘输入不像剪贴板，
      敲出去就收不回来，所以必须先验后敲、边敲边验。

    ★ 为什么需要 warmup / first_slow / 够大的 newline_delay：
      早期怀疑是敲太快丢键，但实测**不是** —— 10ms/字符和 45ms/字符
      + 回车后等 250ms 的结果一模一样。真凶见 autoclose_fix。
    """
    if strip:
        text = strip_indent(text)

    # ---- 起手前先验一次焦点，不对就一个字符都不敲 ----
    if expect_hwnd is not None:
        cur = foreground_hwnd()
        if cur != expect_hwnd:
            raise FocusLost(cur, foreground_title(), 0)

    if warmup_ms:
        time.sleep(warmup_ms / 1000.0)

    total = len(text)
    done = 0
    prev_ch = ""

    for ch in text:
        if should_stop and should_stop():
            return False, done

        # ---- 边敲边验：焦点被抢走立刻停 ----
        if expect_hwnd is not None and done % check_every == 0:
            cur = foreground_hwnd()
            if cur != expect_hwnd:
                raise FocusLost(cur, foreground_title(), done)

        slow = (first_slow_chars and done < first_slow_chars)
        if humanize:
            d = human_delay(delay_ms, prev_ch, ch)
        else:
            d = delay_ms * (first_slow_factor if slow else 1.0)
            d += random.randint(0, jitter_ms) if jitter_ms else 0
        if slow:
            d *= first_slow_factor

        if ch == "\n":
            # ★ 先敲一个空格把补全弹窗顶掉，否则回车会被当成「接受补全」
            #   （见 suggest_fix 说明）。Esc 会退出霸屏，不能用。
            #   行尾已经有空格就不用重复敲。
            if suggest_fix and prev_ch not in (" ", "\n", ""):
                send_char(" ")
                time.sleep(0.06)
            send_vk(VK_RETURN)
            # 换行后要给编辑器反应时间；humanize 时再叠加"看下一行"的停顿
            wait = newline_delay_ms
            if humanize:
                wait = max(newline_delay_ms, d)
            else:
                wait = newline_delay_ms * first_slow_factor
            time.sleep(wait / 1000.0)
        elif ch == "\t":
            send_vk(VK_TAB)
            time.sleep(d / 1000.0)
        elif ch == "\r":
            continue
        else:
            if non_ascii_delay_ms and ord(ch) > 127:
                # 非 ASCII 走 IME 合成：敲之前先让上一个合成收尾，
                # 敲之后等合成提交完，否则后面到的字符会被吞或错位。
                time.sleep(non_ascii_delay_ms / 1000.0)
                send_char(ch)
                time.sleep(non_ascii_delay_ms / 1000.0)
            else:
                send_char(ch)
                time.sleep(d / 1000.0)

            # 删掉编辑器自动补上的配对符（见 autoclose_fix 说明）
            if autoclose_fix and ch in AUTO_CLOSE_OPENERS:
                time.sleep(0.03)
                send_vk(VK_DELETE)
                time.sleep(0.03)

        prev_ch = ch
        done += 1
        if progress and done % 20 == 0:
            progress(done, total)

    return True, done


def foreground_hwnd():
    """当前前台窗口句柄。"""
    try:
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        return user32.GetForegroundWindow()
    except Exception:
        return None


def foreground_title():
    """当前前台窗口标题（自检用：确认焦点在不在答题框）。"""
    try:
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p,
                                          ctypes.c_int]
        h = user32.GetForegroundWindow()
        if not h:
            return ""
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(h, buf, 256)
        return buf.value
    except Exception:
        return ""


class FocusLost(Exception):
    """键入过程中焦点被别的窗口抢走。"""
    def __init__(self, hwnd, title, done):
        super(FocusLost, self).__init__(
            "焦点丢失，已敲 %d 字符后中止（当前前台：%s）" % (done, title))
        self.hwnd = hwnd
        self.title = title
        self.done = done


if __name__ == "__main__":
    print("管理员权限:", is_admin())
    print("INPUT 结构体大小:", ctypes.sizeof(INPUT), "字节")
    print("前台窗口:", foreground_title())
    if len(sys.argv) > 1:
        n = int(sys.argv[1])
        print("倒计时 %d 秒，请把光标点进目标输入框..." % n)
        for i in range(n, 0, -1):
            print("  %d" % i)
            time.sleep(1)
        print("开始键入...")
        ok, cnt = type_text("int main() {\n    return 0;\n}")
        print("完成: %s，敲入 %d 字符" % (ok, cnt))
