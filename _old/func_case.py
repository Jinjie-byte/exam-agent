# -*- coding: utf-8 -*-
"""
func_case.py —— 函数题（LeetCode 式）的测试用例提取与验证

背景
----
仓颉考试题里有大量「函数题」：

    给定 verse: String 和 words: Array<String>，
    求用词数量最少的全部组合，返回 Array<String>

这类题**没有标准输入输出**，没法用「喂 stdin 比对 stdout」的方式验证。
但题目通常给了示例：

    示例 1：verse="却是荷池跳雨"，最少 3 词，输出 ["却 是荷池 跳雨", "却是 荷池 跳雨"]

从这个示例里可以抽出：
    - 输入：verse 的值 + words 的值（words 的值题目常不给全，
      只有 verse 和期望输出）
    - 期望输出：["却 是荷池 跳雨", "却是 荷池 跳雨"]

于是可以**自动生成一段调用代码**，把模型的函数接进去跑，
再比对实际返回的数组和期望输出是否一致。

比对方式：把实际结果和期望结果都归一化成「排序后的元素集合」再比。
因为题目允许多种顺序（示例 2 的四种组合顺序无所谓），
且元素的内部空格可能有差异（"却 是荷池 跳雨" vs "却是 荷池 跳雨"）。

对不上的组合会被列出来，让云端知道差在哪。
"""

import re


# ---------------------------------------------------------------------------
# 从题目文本里提取示例
# ---------------------------------------------------------------------------
# 形如：示例 1：verse="却是荷池跳雨"，最少 3 词，输出 ["却 是荷池 跳雨", "却是 荷池 跳雨"]
_EXAMPLE_BLOCK = re.compile(
    r"示例\s*(\d+)\s*[：:]\s*(.+?)(?=(?:示例\s*\d+\s*[：:])|$)", re.S)

# 标准输入输出形式的样例块。
# 兼容两种排版：
#   "示例 1：\n输入\n...\n输出\n..."      （示例 1 独立成行）
#   "示例 1：输入 ... 输出 ..."              （同一行）
_IO_EXAMPLE_BLOCK = re.compile(
    r"示例\s*(\d+)\s*[：:]?\s*\n?"
    r"(输入.+?)(?=(?:示例\s*\d+\s*[：:]?\s*\n?输入)|\Z)", re.S)

# 输出数组：输出 ["a", "b"] 或 输出：["a","b"]
_OUT_ARRAY = re.compile(
    r"输[出出]\s*(?:结果)?\s*(?:为)?\s*[:：]?\s*\[(.*?)\]", re.S)

# 输入里的字符串赋值：verse="..." 或 words=["...", "..."]
_STR_ASSIGN = re.compile(r'(\w+)\s*=\s*"([^"]*)"')
_ARR_ASSIGN = re.compile(r'(\w+)\s*=\s*\[([^\]]*)\]')


def _split_array_items(inner):
    """把数组字面量的内容拆成元素列表（处理带引号的字符串）。"""
    items = []
    for m in re.finditer(r'"([^"]*)"', inner):
        items.append(m.group(1))
    if not items:
        # 没有引号，按逗号拆
        for part in inner.split(","):
            part = part.strip()
            if part:
                items.append(part)
    return items


def parse_io_samples(question_text):
    """
    从题目里提取「标准输入输出」形式的样例。

    真实原题（仓颉造词）长这样：
        输入
        却是荷池跳雨
        荷花,荷池,却,是荷池,却是,雨露,跳雨,是
        输出
        2
        却 是荷池 跳雨
        却是 荷池 跳雨

    题目文本里通常写成：
        示例 1：输入 却是荷池跳雨 / 荷花,荷池,... 输出 2 / 却 是荷池 跳雨 / 却是 荷池 跳雨

    返回 list[dict]:
        {"index": 1, "stdin": "却是荷池跳雨\n荷花,荷池,...", "expected": "2\n却 是荷池 跳雨\n却是 荷池 跳雨"}
    """
    if not question_text:
        return []

    results = []
    for m in _IO_EXAMPLE_BLOCK.finditer(question_text):
        idx = int(m.group(1))
        body = m.group(2)

        # 找「输入」段和「输出」段
        io = re.search(r"输入\s*[:：]?\s*(.*?)\s*输出\s*[:：]?\s*(.*)$",
                       body, re.S)
        if not io:
            continue

        in_part = io.group(1).strip()
        out_part = io.group(2).strip()

        # 输入：第一行 verse，第二行逗号分隔的 words
        lines_in = [ln.strip() for ln in in_part.splitlines() if ln.strip()]
        if len(lines_in) < 2:
            continue
        verse = lines_in[0]
        words_line = lines_in[1]

        # 输出：第一行是数量，后面每行一个组合
        lines_out = [ln.strip() for ln in out_part.splitlines() if ln.strip()]
        if not lines_out:
            continue

        expected_lines = lines_out
        # 第一行如果是纯数字，那是「组合数」，一并作为期望
        stdin_data = verse + "\n" + words_line

        results.append({
            "index": idx,
            "stdin": stdin_data,
            "expected": "\n".join(expected_lines),
            "raw": body.strip()[:400],
        })

    return results


def parse_examples(question_text):
    """
    从题目文本里提取示例。

    返回 list[dict]：
        {
          "index":  1,
          "inputs": {"verse": "却是荷池跳雨", "words": [...]},   # 能抽到的
          "expected": ["却 是荷池 跳雨", "却是 荷池 跳雨"],       # 期望输出元素
          "raw": "示例 1 的原文",
        }
    """
    if not question_text:
        return []

    results = []
    for m in _EXAMPLE_BLOCK.finditer(question_text):
        idx = int(m.group(1))
        body = m.group(2)

        inputs = {}
        # 字符串赋值：verse="..."
        for m in _STR_ASSIGN.finditer(body):
            inputs[m.group(1)] = m.group(2)
        # 数组赋值：words=["a", "b"]
        for m in _ARR_ASSIGN.finditer(body):
            inputs[m.group(1)] = _split_array_items(m.group(2))

        expected = []
        om = _OUT_ARRAY.search(body)
        if om:
            expected = _split_array_items(om.group(1))

        # 期望输出是空数组 [] 表示"无法组成"，这种情况无法区分于
        # "没抽到期望输出"，所以用 expected_found 标记
        expected_found = bool(om)

        if not inputs and not expected:
            continue

        results.append({
            "index": idx,
            "inputs": inputs,
            "expected": expected,
            "expected_found": expected_found,
            "raw": body.strip()[:400],
        })

    return results


def find_target_function(code):
    """
    从代码里找出要测试的函数名。

    优先找题目签名里出现的那个；找不到就找第一个公开的顶层 func。
    """
    if not code:
        return None

    # 形如 func verseCount(...)
    m = re.search(r'func\s+(\w+)\s*\(\s*[^)]*\)\s*:\s*\w[\w<>\[\], ]*',
                  code)
    if m:
        return m.group(1)

    # 退而求其次：public func xxx(...)
    m = re.search(r'public\s+func\s+(\w+)\s*\(', code)
    if m:
        return m.group(1)

    return None


def guess_arg_names(code, func_name):
    """取函数签名里的参数名和类型。"""
    m = re.search(r'func\s+%s\s*\(([^)]*)\)' % re.escape(func_name), code)
    if not m:
        return []
    params = []
    for p in m.group(1).split(","):
        p = p.strip()
        if not p:
            continue
        # name: Type
        pm = re.match(r'(\w+)\s*:\s*(.+)', p)
        if pm:
            params.append((pm.group(1), pm.group(2).strip()))
    return params


def build_test_main(code, examples, func_name=None):
    """
    生成一段调用代码，调用目标函数并打印结果。

    输出格式（每行一条，机器可解析）：
        ITEM  <idx> <一个结果元素>
        COUNT <idx> <结果元素个数>

    为了让「顺序无关」的比对可行，这里对每个结果数组做排序后打印。

    参数凑不齐（题目没给全输入）时返回 None，调用方应回退到
    「只编译」验证。
    """
    fname = func_name or find_target_function(code)
    if not fname:
        return None

    params = guess_arg_names(code, fname)
    if not params:
        return None

    # 从示例里找每个参数的取值
    calls = []
    for ex in examples:
        args = []
        ok = True
        for pname, ptype in params:
            if pname in ex["inputs"]:
                val = ex["inputs"][pname]
                if isinstance(val, list):
                    args.append("[" + ", ".join('"%s"' % v for v in val) + "]")
                else:
                    args.append('"%s"' % val)
            else:
                ok = False
                break
        if not ok:
            continue
        calls.append((ex["index"], args))

    if not calls:
        return None

    lines = [
        "main() {",
    ]
    for idx, args in calls:
        lines.append(
            '    let __r%d = %s(%s)' % (idx, fname, ", ".join(args)))
        lines.append(
            '    for (__it in __r%d) { println("ITEM %d " + __it.toString()) }'
            % (idx, idx))
        lines.append(
            '    println("COUNT %d " + __r%d.size.toString())' % (idx, idx))
    lines.append("}")

    return "\n".join(lines)


def extract_model_test_calls(code, func_name=None):
    """
    从模型写的代码里找出它自己造的测试调用。

    模型在编程题里通常会写一个 main() 调用自己的函数，
    比如：
        let r1 = verseCount("却是荷池跳雨", ["却", "是荷池", "跳雨"])
    这些调用里带着**完整的输入参数**，正是我们需要的测试数据。

    返回 list[(调用参数字符串)]，例如 ['"却是荷池跳雨", ["却", "是荷池"]']
    """
    fname = func_name or find_target_function(code)
    if not fname:
        return []

    calls = []
    # 形如 xxx = funcName(...)
    pat = re.compile(r'\b\w+\s*=\s*%s\s*\(' % re.escape(fname))
    for m in pat.finditer(code):
        start = m.end()          # 指向 '(' 之后
        depth = 1
        i = start
        while i < len(code) and depth > 0:
            ch = code[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            i += 1
        if depth != 0:
            continue
        argtext = code[start:i - 1].strip()
        if argtext:
            calls.append(argtext)
    return calls


def build_test_main_from_calls(code, calls, func_name=None):
    """
    用模型自己写的调用参数，生成标准化的测试调用。

    模型的调用是 `verseCount("却是荷池跳雨", ["却", "是荷池", "跳雨"])`，
    我们原样复用这些参数，只把结果按可解析的格式打印出来。

    注意：仓颉的顶层只能放声明，不能直接写语句，
    所以这些调用必须包在 main() 里。
    """
    fname = func_name or find_target_function(code)
    if not fname or not calls:
        return None

    lines = ["main() {"]
    for i, argtext in enumerate(calls, 1):
        lines.append('    let __r%d = %s(%s)' % (i, fname, argtext))
        lines.append(
            '    for (__it in __r%d) { println("ITEM %d " + __it.toString()) }'
            % (i, i))
        lines.append(
            '    println("COUNT %d " + __r%d.size.toString())' % (i, i))
    lines.append("}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 比对
# ---------------------------------------------------------------------------
def _norm_item(s):
    """归一化一个结果元素：去掉多余空格、统一引号。"""
    s = str(s).strip()
    s = s.replace('"', "")
    s = re.sub(r"\s+", " ", s)
    return s


def parse_program_output(stdout):
    """
    从程序输出里解析 RESULT / COUNT 行。

    返回 dict[idx] = {"items": [...], "count": n}
    """
    result = {}
    for line in (stdout or "").splitlines():
        line = line.strip()
        m = re.match(r"^ITEM\s+(\d+)\s+(.*)$", line)
        if m:
            idx = int(m.group(1))
            item = m.group(2).strip()
            result.setdefault(idx, {"items": [], "count": None})
            result[idx]["items"].append(item)
            continue
        m = re.match(r"^COUNT\s+(\d+)\s+(\d+)", line)
        if m:
            idx = int(m.group(1))
            result.setdefault(idx, {"items": [], "count": None})
            result[idx]["count"] = int(m.group(2))
    return result


def compare_example(example, actual):
    """
    比对一个示例。

    actual: {"items": [...], "count": n}

    返回 (是否通过, 说明文字)
    """
    expected = example["expected"]
    if not example.get("expected_found"):
        return True, "（该示例没有明确期望输出，跳过比对）"

    if actual is None:
        return False, "程序没有输出该示例的结果"

    got_items = [_norm_item(x) for x in actual.get("items", [])]
    exp_items = [_norm_item(x) for x in expected]

    # 元素个数先比
    if actual.get("count") is not None and actual["count"] != len(exp_items):
        return False, ("结果个数不对：期望 %d 个，实际 %d 个\n"
                       "期望: %s\n实际: %s"
                       % (len(exp_items), actual["count"],
                          exp_items, got_items))

    # 集合比对（顺序无关）
    if sorted(got_items) != sorted(exp_items):
        missing = [x for x in exp_items if x not in got_items]
        extra = [x for x in got_items if x not in exp_items]
        msg = ["结果不匹配："]
        if missing:
            msg.append("  缺少: %s" % missing)
        if extra:
            msg.append("  多出: %s" % extra)
        msg.append("  期望: %s" % exp_items)
        msg.append("  实际: %s" % got_items)
        return False, "\n".join(msg)

    return True, "结果一致（%d 个组合）" % len(exp_items)


def self_check():
    """自检：用一段已知题目的文本跑一遍提取流程。"""
    q = """示例 1：verse="却是荷池跳雨"，最少 3 词，输出 ["却 是荷池 跳雨", "却是 荷池 跳雨"]
示例 2：verse="山外青山楼外楼"，最少 4 词，输出 ["山外 青山 楼 外 楟", "山外 青山 楼外 楼", "山 外 青 山 楼 外 楼", "山 外 青山 楼 外 楼"]
示例 3：verse="八千里路云和月"，无法组成，输出 []"""

    exs = parse_examples(q)
    print("提取到 %d 个示例" % len(exs))
    for e in exs:
        print("  示例%d: inputs=%s expected=%s" %
              (e["index"], e["inputs"], e["expected"]))

    code = """func verseCount(verse: String, words: Array<String>): Array<String> {
    return Array<String>()
}"""
    print("\n目标函数:", find_target_function(code))
    print("参数:", guess_arg_names(code, "verseCount"))
    tm = build_test_main(code, exs)
    print("\n生成的测试代码:\n%s" % tm)

    # 模拟一个错误的程序输出
    actual = {"items": ["却是 荷池 跳雨"], "count": 1}
    ok, msg = compare_example(exs[0], actual)
    print("\n比对（少一个答案）: %s\n%s" % ("通过" if ok else "不通过", msg))

    actual2 = {"items": ["却 是荷池 跳雨", "却是 荷池 跳雨"], "count": 2}
    ok2, msg2 = compare_example(exs[0], actual2)
    print("比对（正确）: %s\n%s" % ("通过" if ok2 else "不通过", msg2))


if __name__ == "__main__":
    self_check()
