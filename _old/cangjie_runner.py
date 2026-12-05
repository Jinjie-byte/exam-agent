#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cangjie_runner.py —— 仓颉编程题验证器

做什么：
    从题目里提取候选代码 → 真正用仓颉编译器编译 → 运行 → 用测试用例比对输出。
    只有**实际编译通过且测试通过**的代码，才算「验证过的答案」。

为什么必须有这一步：
    大模型写仓颉代码，十有八九是「看着对但编译不过」或「逻辑错」。
    仓颉的修饰符规则（let/var/const）、包路径、类型标注都很严，
    光看代码文本判断不了对错，只能跑。

三种验证模式：
    1. compile   —— 只要能编译通过就算过（适合「补全代码」类题）
    2. run       —— 编译 + 运行，看是否报错
    3. test      —— 编译 + 运行 + 比对期望输出（默认，最严）

依赖：需要本机装仓颉工具链（cjc / cjpm）。
      本机实测：Cangjie 1.2.1 (cjnative)，路径 C:\\Program Files (x86)\\Cangjie-1.2.1\\bin
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

# ---------------------------------------------------------------------------
# 工具链
# ---------------------------------------------------------------------------
CJC = shutil.which("cjc")
CJPM = shutil.which("cjpm")


def toolchain_ok():
    return bool(CJC)


def toolchain_info():
    if not CJC:
        return "未找到 cjc"
    try:
        out = subprocess.run([CJC, "-v"], capture_output=True, text=True,
                             timeout=20).stdout
        return out.strip().splitlines()[0] if out else "cjc 存在"
    except Exception:
        return "cjc 存在"


# ---------------------------------------------------------------------------
# 代码提取
# ---------------------------------------------------------------------------
_CODE_BLOCK = re.compile(r"```(?:cangjie|cj|cjtest)?\s*\n(.*?)```", re.S)


def extract_code_blocks(text):
    """
    从文本里提取代码块。

    优先带 cangjie/cj 标记的，其次任何语言的（模型可能写成 ```rust 或不标记）。
    """
    if not text:
        return []
    blocks = [m.strip() for m in _CODE_BLOCK.findall(text)]
    # 去掉明显不是仓颉的（rust/go/python 的痕迹）
    def looks_cangjie(b):
        bad = ("fn main", "println!(\"#", "#include", "import java", "def ", "elif ", "lambda ")
        return not any(x in b for x in bad)
    return [b for b in blocks if looks_cangjie(b)]


def extract_code_from_text(text):
    """
    从答案文本里提取「最像答案」的一段代码。

    策略：
      1. 优先带 cangjie/cj 语言标记的代码块
      2. 否则取所有代码块里最长的
      3. 都没有则从纯文本里抠出含 func/main/class 的片段
    """
    blocks = extract_code_blocks(text)
    if not blocks:
        # 尝试从纯文本里抠
        m = re.search(r"((?:func|main|class|struct|package)\b[\s\S]{20,4000})", text or "")
        return m.group(1).strip() if m else ""
    tagged = re.findall(r"```(?:cangjie|cj)\s*\n(.*?)```", text, re.S)
    if tagged:
        return tagged[0].strip()
    return max(blocks, key=len).strip()


def looks_like_snippet(code):
    """
    判断这是不是「可以独立编译的完整程序」。

    区别：
      - 完整程序：含 main()，能直接 cjc 编译
      - 代码片段：只有某个函数，需要自己包一层才能测
    """
    return bool(re.search(r"\bmain\s*\(", code))


def strip_main_function(code):
    """
    去掉代码里的 main 函数，保留其他函数定义。

    函数题验证时要用：模型的 main 是它自己瞎造的测试，
    我们要换成带正确答案的测试调用，所以得把它的 main 拆掉。

    按大括号配对找出 main 的范围，删掉这一段。
    """
    if not code:
        return code

    out = []
    i = 0
    n = len(code)
    while i < n:
        m = re.search(r"\bmain\s*\(", code[i:])
        if not m:
            out.append(code[i:])
            break

        start = i + m.start()
        # 回退到 main 之前的空白/换行，保留原格式
        out.append(code[i:start])

        # 找 main 的 '{'
        j = code.index("{", start)
        depth = 0
        k = j
        while k < n:
            if code[k] == "{":
                depth += 1
            elif code[k] == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        # k 指向 main 的结束 '}'（含）
        i = k + 1 if k < n else n

    result = "".join(out)
    # 清理可能留下的空行
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result


def wrap_snippet(code):
    """
    把代码片段包成可编译的完整程序。

    片段形如 `func add(a: Int64, b: Int64): Int64 { ... }`，
    我们造一个 main 调用它。但不知道参数和返回值类型，
    所以这里只在能猜出来时包装，否则返回 None。
    """
    m = re.search(r"func\s+(\w+)\s*\(([^)]*)\)\s*:\s*([\w<>\[\], ]+)\s*\{", code)
    if not m:
        return None
    fname, params, ret = m.group(1), m.group(2), m.group(3).strip()

    # 参数类型
    ptypes = []
    for p in [x.strip() for x in params.split(",") if x.strip()]:
        if ":" not in p:
            return None
        name, ty = p.split(":", 1)
        name = name.strip().lstrip("!").strip()
        ty = ty.strip().lstrip("!").strip()
        if not name or not ty:
            return None
        ptypes.append((name, ty))

    # 返回值
    if ret == "Unit":
        call = f'    {fname}({", ".join("v%d" % i for i in range(len(ptypes)))})\n'
    else:
        call = f'    let r = {fname}({", ".join("v%d" % i for i in range(len(ptypes)))})\n'
        call += "    println(r)\n"

    args = "\n".join(f'    var v{i}: {ty} = default' for i, (_, ty) in enumerate(ptypes))
    return (
        f"func {fname}({params}): {ret} {{\n{code[code.index('{'):]}\n}}\n\n"
        f"main(): Int64 {{\n{args}\n{call}    return 0\n}}\n"
    )


# ---------------------------------------------------------------------------
# 编译与运行
# ---------------------------------------------------------------------------
def compile_code(code, workdir=None, timeout=120):
    """
    编译仓颉代码。

    返回 (是否成功, 编译输出)
    """
    if not CJC:
        return False, "未找到 cjc（仓颉工具链未安装或不在 PATH）"

    tmp = workdir or tempfile.mkdtemp(prefix="cjrun_")
    os.makedirs(tmp, exist_ok=True)
    src = os.path.join(tmp, "main.cj")
    exe = os.path.join(tmp, "main.exe")
    with open(src, "w", encoding="utf-8") as f:
        f.write(code)

    try:
        proc = subprocess.run([CJC, src, "-o", exe],
                              capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return False, "编译超时"
    except Exception as e:
        return False, "编译异常: %r" % e

    out = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0 or not os.path.exists(exe):
        return False, out.strip()[:1500]
    return True, out.strip()


def run_code(exe_path, stdin_data="", timeout=30):
    """运行编译产物，返回 (退出码, 标准输出, 标准错误)。"""
    try:
        proc = subprocess.run([exe_path], input=stdin_data,
                              capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace")
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "运行超时"
    except Exception as e:
        return -1, "", "运行异常: %r" % e


def normalize(s):
    """归一化输出，用于比对：去首尾空白、统一换行、去空行。"""
    if s is None:
        return ""
    lines = [ln.rstrip() for ln in str(s).replace("\r\n", "\n").split("\n")]
    return "\n".join(ln for ln in lines if ln.strip())


def check_answer(code, expected=None, stdin_data="", mode="test"):
    """
    验证一段仓颉代码。

    mode:
        compile —— 只要求编译通过
        run     —— 编译 + 运行不报错
        test    —— 编译 + 运行 + 输出与 expected 比对

    返回 dict:
        ok       是否通过
        stage    失败阶段（compile/run/compare）
        output   编译或运行输出
        stdout   运行的标准输出
    """
    result = {"ok": False, "stage": "", "output": "", "stdout": ""}

    if not code or not code.strip():
        result["stage"] = "extract"
        result["output"] = "未从答案中提取到代码"
        return result

    workdir = tempfile.mkdtemp(prefix="cjverify_")
    ok, out = compile_code(code, workdir)
    result["output"] = out
    if not ok:
        result["stage"] = "compile"
        return result

    if mode == "compile":
        result["ok"] = True
        result["stage"] = "done"
        return result

    exe = os.path.join(workdir, "main.exe")
    code_rc, so, se = run_code(exe, stdin_data)
    result["stdout"] = so
    if code_rc != 0:
        result["stage"] = "run"
        result["output"] = (se or so or out)[:1500]
        return result

    if mode == "run":
        result["ok"] = True
        result["stage"] = "done"
        return result

    # test 模式：比对输出
    if expected is None:
        result["ok"] = True
        result["stage"] = "done"
        return result

    if normalize(so) != normalize(expected):
        result["stage"] = "compare"
        result["output"] = ("期望输出:\n%s\n\n实际输出:\n%s"
                            % (expected[:800], so[:800]))
        return result

    result["ok"] = True
    result["stage"] = "done"
    return result


# ---------------------------------------------------------------------------
# 从题目里提取期望输出
# ---------------------------------------------------------------------------
_EXPECT_PATTERNS = [
    # 「输出：xxx」「预期输出：xxx」「期望：xxx」+ 可选代码块
    re.compile(r"(?:期望输出|预期输出|输出结果|运行结果|输出样例|输出)\s*[:：]\s*"
               r"\n?(?:```(?:text|plain)?\n)?(.*?)(?:```|$)", re.S),
    # 「输入：... 输出：...」形式（输入在前）
    re.compile(r"```(?:text|plain)?\n(.*?)```\s*\n?\s*"
               r"(?:样例|示例)?输[出入]\s*[:：]?\s*\n?"
               r"(?:```(?:text|plain)?\n)?(.*?)(?:```|$)", re.S),
]


def extract_expected(text):
    """
    从题目/答案文本里提取期望输出（若题目给了）。

    OCR 出来的文本可能是纯文本（没有代码块标记），所以要同时兼容
    「输出样例：15」和「输出样例：\n```text\n15\n```」两种形式。
    """
    if not text:
        return None
    for pat in _EXPECT_PATTERNS:
        m = pat.search(text)
        if m:
            val = (m.group(m.lastindex or 1) or "").strip()
            # 去掉可能的 markdown 围栏残留
            val = re.sub(r"^```(?:text|plain)?\s*", "", val).strip()
            val = re.sub(r"```$", "", val).strip()
            if val:
                return val
    return None


def extract_stdin(text):
    """
    提取输入样例。

    兼容纯文本形式：「输入样例：\n5」和代码块形式。
    只取第一行有效内容 —— OCR 是纯文本时，贪婪匹配会把后面的
    「输出样例：15」也吃进来。
    """
    if not text:
        return ""
    m = re.search(r"输入\s*(?:样例|示例)?\s*[:：]\s*"
                  r"\n?(?:```(?:text|plain)?\n)?(.*?)(?:```|$)", text, re.S)
    if m:
        val = (m.group(1) or "").strip()
        val = re.sub(r"^```(?:text|plain)?\s*", "", val).strip()
        val = re.sub(r"```$", "", val).strip()
        # 截到下一个「输出/样例」标记之前
        val = re.split(r"\n\s*(?:输出|期望输出|预期输出|输出样例)", val)[0]
        # 只取第一行非空内容
        for ln in val.splitlines():
            if ln.strip():
                return ln.strip()
        return ""
    return ""


def verify_answer(answer_text, question_text="", mode="auto"):
    """
    验证模型给出的答案（如果是编程题）。

    mode:
        auto   —— 答案里有代码就验证，没有就跳过
        test   —— 强制验证
        off    —— 不验证

    返回 dict:
        has_code  是否包含代码
        result    check_answer 的结果（无代码时为 None）
    """
    out = {"has_code": False, "result": None}
    if mode == "off":
        return out

    code = extract_code_from_text(answer_text)
    if not code:
        if mode == "test":
            out["result"] = {"ok": False, "stage": "extract",
                             "output": "答案里没有可提取的代码", "stdout": ""}
        return out

    out["has_code"] = True

    # 片段（没有 main）→ 尝试包装
    if not looks_like_snippet(code):
        wrapped = wrap_snippet(code)
        if wrapped:
            code = wrapped

    # ---- 标准输入输出型题目：直接喂 stdin 比对 stdout ----
    io_res = verify_io_problem(code, question_text)
    if io_res is not None:
        out["result"] = io_res
        return out

    # ---- 函数题（LeetCode 式）：用题目示例 + 模型自己的测试调用做验证 ----
    func_res = verify_function_problem(code, question_text)
    if func_res is not None:
        out["result"] = func_res
        return out

    expected = extract_expected(question_text) or extract_expected(answer_text)
    stdin_data = extract_stdin(question_text)

    if expected:
        # 有期望输出：编译 + 运行 + 比对（最严）
        out["result"] = check_answer(code, expected=expected,
                                     stdin_data=stdin_data, mode="test")
    else:
        # 没期望输出，但有输入样例：至少要能编译且运行不报错
        if stdin_data.strip():
            out["result"] = check_answer(code, mode="run",
                                         stdin_data=stdin_data)
        else:
            out["result"] = check_answer(code, mode="compile")

    return out


def verify_io_problem(code, question_text):
    """
    标准输入输出型题目的验证。

    题目形如：
        示例 1
        输入
        却是荷池跳雨
        荷花,荷池,却,...
        输出
        2
        却 是荷池 跳雨
        却是 荷池 跳雨

    从中抽出 stdin 和期望 stdout，喂进去跑，比对输出。

    比对时**顺序敏感**：题目给的组合顺序就是标准答案顺序。
    但组合内部多个空格 vs 单个空格要等价（OCR 常把空格吞掉）。

    返回 None 表示「不是 IO 型题目」。
    """
    if not code or not question_text:
        return None

    try:
        import func_case
    except ImportError:
        return None

    samples = func_case.parse_io_samples(question_text)
    if not samples:
        return None

    # 逐个样例跑
    failures = []
    checked = 0
    last_stdout = ""
    last_err = ""

    for smp in samples:
        stdin_data = smp["stdin"] + "\n"
        expected = smp["expected"]

        workdir = tempfile.mkdtemp(prefix="cjiang_")
        ok, out = compile_code(code, workdir)
        if not ok:
            return {"ok": False, "stage": "compile", "output": out[:1500],
                    "stdout": ""}

        exe = os.path.join(workdir, "main.exe")
        rc, so, se = run_code(exe, stdin_data, timeout=30)
        last_stdout = so
        if rc != 0:
            return {"ok": False, "stage": "run",
                    "output": (se or so or "")[:1500], "stdout": so}

        checked += 1
        if not _io_output_matches(so, expected):
            failures.append(
                "示例%d 输出不匹配：\n期望:\n%s\n实际:\n%s"
                % (smp["index"], expected[:500], so[:500]))

    if checked == 0:
        return None

    if failures:
        return {"ok": False, "stage": "compare",
                "output": ("输入输出型测试未通过：\n"
                           + "\n".join(failures))[:1500],
                "stdout": last_stdout}

    return {"ok": True, "stage": "passed",
            "output": "输入输出型 %d 个样例全部通过" % checked,
            "stdout": last_stdout}


def _io_output_matches(actual, expected):
    """
    比对程序输出与期望输出。

    容错点：
      - 组合内部的空格数量不同（"却 是荷池 跳雨" vs "却 是荷池 跳雨"）
      - 行首尾空白
    顺序敏感（组合的排列顺序按题目给的来）。
    """
    def norm(s):
        lines = []
        for ln in str(s or "").replace("\r\n", "\n").split("\n"):
            ln = ln.strip()
            if not ln:
                continue
            # 组合内部空格归一：连续空格压成一个
            ln = re.sub(r"[ \t]+", " ", ln)
            lines.append(ln)
        return lines

    a = norm(actual)
    e = norm(expected)
    return a == e


def verify_function_problem(code, question_text):
    """
    函数题验证：题目是「实现某个函数」而不是标准输入输出。

    做法：
      1. 从题目文本里抽出示例（输入 + 期望输出）
      2. 从模型代码里抽出它自己写的测试调用（带着完整输入参数）
      3. 用模型的调用参数 + 题目的期望输出，比对实际返回值

    返回 None 表示「不是函数题，按普通方式验证」。
    """
    if not code or not question_text:
        return None

    try:
        import func_case
    except ImportError:
        return None

    examples = func_case.parse_examples(question_text)
    # 至少要有一个带期望输出的示例才值得验证
    usable = [e for e in examples if e.get("expected_found")]
    if not usable:
        return None

    fname = func_case.find_target_function(code)
    if not fname:
        return None

    # 优先用题目给出的完整输入；题目没给全就用模型自己写的调用
    test_code = func_case.build_test_main(code, usable, fname)
    if test_code is None:
        # 借模型自己的测试调用
        calls = func_case.extract_model_test_calls(code, fname)
        if not calls:
            return None
        test_code = func_case.build_test_main_from_calls(code, calls, fname)

    if not test_code:
        return None

    # 把测试代码接到模型代码后面（去掉模型自己的 main，保留函数定义）
    body = strip_main_function(code)
    full = body + "\n\n" + test_code

    workdir = tempfile.mkdtemp(prefix="cjfunc_")
    ok, out = compile_code(full, workdir)
    if not ok:
        return {"ok": False, "stage": "compile", "output": out[:1500],
                "stdout": ""}

    exe = os.path.join(workdir, "main.exe")
    rc, so, se = run_code(exe, "", timeout=30)
    if rc != 0:
        return {"ok": False, "stage": "run",
                "output": (se or so or "")[:1500], "stdout": so}

    actuals = func_case.parse_program_output(so)

    # 逐个示例比对
    failures = []
    checked = 0
    for ex in usable:
        idx = ex["index"]
        actual = actuals.get(idx)
        ok2, msg = func_case.compare_example(ex, actual)
        if actual is None:
            # 该示例没被调用到（可能输入凑不齐），跳过不算失败
            continue
        checked += 1
        if not ok2:
            failures.append("示例%d：%s" % (idx, msg))

    if checked == 0:
        # 没能比上任何一个示例，退回「只编译」
        return {"ok": True, "stage": "compile_only",
                "output": "（未能构造可比对的测试用例，仅验证编译通过）",
                "stdout": so}

    if failures:
        return {"ok": False, "stage": "compare",
                "output": ("函数题测试未通过：\n" + "\n".join(failures))[:1500],
                "stdout": so}

    return {"ok": True, "stage": "passed",
            "output": "函数题 %d 个示例全部通过" % checked, "stdout": so}


def probe():
    """自检：工具链 + 编译 + 运行 + 断言。"""
    print("cjc:", CJC or "未找到")
    print("cjpm:", CJPM or "未找到")
    print("版本:", toolchain_info())
    print()

    if not toolchain_ok():
        print("工具链不可用，编程题验证功能会自动跳过")
        return False

    print("[测试1] 编译运行简单程序")
    code = """main(): Int64 {
    var sum: Int64 = 0
    for (i in 1..10) {
        sum += i
    }
    println("sum=${sum}")
    return 0
}
"""
    r = check_answer(code, expected="sum=45", mode="test")
    print("  期望 sum=45 →", "通过" if r["ok"] else "失败: " + r["output"][:300])
    print()

    print("[测试1b] 期望输出不匹配时应判失败")
    r1b = check_answer(code, expected="sum=999", mode="test")
    print("  期望 sum=999（错的）→", "正确判失败" if not r1b["ok"] else "漏掉了！")
    print()

    print("[测试2] 故意写错的代码应被拦截")
    bad = """main(): Int64 {
    let x: Int64 = "not an int"
    return 0
}
"""
    r2 = check_answer(bad, mode="compile")
    print("  编译错误应被捕获 →", "正确拦截" if not r2["ok"] else "漏掉了！")
    print("  错误信息:", r2["output"][:200])
    print()

    print("[测试3] 从答案文本里提取代码")
    ans = """这是解法：

```cangjie
main(): Int64 {
    println("hello")
    return 0
}
```
"""
    got = extract_code_from_text(ans)
    print("  提取到:", repr(got[:60]))
    return True


if __name__ == "__main__":
    if "--probe" in sys.argv:
        probe()
    else:
        print("用法: python cangjie_runner.py --probe")
