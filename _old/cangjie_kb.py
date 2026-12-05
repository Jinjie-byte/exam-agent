#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cangjie_kb.py —— 仓颉知识库增强模块

作用：把本地仓颉知识库的内容，作为「参考资料」拼进发给云端模型的 prompt。

为什么需要它：
    纯云端模型做仓颉题会出错。实测证据 —— 仓颉 main 函数的签名：
      模型答  A. func main(): Unit
      知识库  main(): Int64   ← 定义时不使用 func 关键字，且不能有访问修饰符
    四个选项模型全选 A，实际无一正确。

架构分工：
    云端模型 = 眼睛（看图识字、出题号、给初答）
    本地知识库 = 字典（提供仓颉权威契约，纠正模型）

数据来源：
    ~/.workbuddy/skills/cangjie-coding/references/knowledge.sqlite3
    通过官方脚本 scripts/search_docs.py 检索（不直接读库）

用法（可独立运行做自检）：
    python cangjie_kb.py "main 入口" "ArrayList 包"
    python cangjie_kb.py --probe
"""

import json
import os
import re
import shutil
import subprocess
import sys

# 仓颉 skill 目录（优先用户级，其次项目级）
def find_skill_root():
    candidates = [
        os.path.join(os.path.expanduser("~"), ".workbuddy", "skills", "cangjie-coding"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "..", "..", "cangjie-coding"),
    ]
    for p in candidates:
        p = os.path.abspath(p)
        if os.path.isfile(os.path.join(p, "scripts", "search_docs.py")):
            return p
    return None


SKILL_ROOT = find_skill_root()
SEARCH_SCRIPT = (os.path.join(SKILL_ROOT, "scripts", "search_docs.py")
                 if SKILL_ROOT else None)


def kb_available():
    """知识库是否可用。"""
    return SEARCH_SCRIPT is not None and os.path.isfile(SEARCH_SCRIPT)


def search(queries, max_results=3, domain=None, view="matches", timeout=60,
           nodes=None):
    """
    检索仓颉知识库。

    参数
        queries      : list[str]，每个查询独立排序（--query）
        nodes        : list[str]，精确文档 ID 或子树名（--node），用于展开正文
        max_results  : 每项候选数
        domain       : 限定范围 language/std/stdx/tools/api/examples/all
        view         : matches（摘要）| indexes（索引）| leaves（正文）

    返回 list[str]，每项对应一个查询的结果（可直接塞进 prompt）。
    检索失败时返回空列表，不抛异常 —— 增强是可选的，不该拖垮主流程。
    """
    if not kb_available():
        return []
    if not queries and not nodes:
        return []

    cmd = [sys.executable, SEARCH_SCRIPT, "--view", view]
    if view == "matches":
        cmd += ["--max-results", str(max_results)]
    for q in (queries or []):
        cmd += ["--query", q]
    for n in (nodes or []):
        cmd += ["--node", n]
    if domain:
        cmd += ["--domain", domain]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout, encoding="utf-8", errors="replace")
    except (subprocess.TimeoutExpired, OSError):
        return []

    out = (proc.stdout or "").strip()
    if not out:
        return []

    if view != "matches":
        return [out]

    # matches 视图是多查询混排的，按 "### " 块拆开，
    # 再按块里出现的查询词归组，避免 "A." 这种噪声查询也占位置。
    blocks = _split_match_blocks(out)
    return blocks


def _split_match_blocks(raw):
    """
    把多查询的 matches 输出拆成若干干净的条目。

    原始输出形如：
        Found 2 layered-document match(es) for 'main 入口':
        ### 1. language.package... [guide-leaf L5]
        - xxx
        Found 2 layered-document match(es) for 'ArrayList 包':
        ### 1. std.collection.class.arraylist.flatmap [api-member L6]
        - xxx

    这里在每个 "Found ..." 抬头处切段，每段再整理成条目。
    """
    sections = []
    cur = []
    for ln in raw.splitlines():
        s = ln.strip()
        if s.startswith("Found ") and "match(es)" in s:
            if cur:
                sections.append(cur)
            cur = []
            continue
        cur.append(ln)
    if cur:
        sections.append(cur)

    out = []
    for sec in sections:
        text = _format_match_blocks("\n".join(sec))
        if text.strip():
            out.append(text)
    return out


def _format_match_blocks(raw):
    """
    把一段 matches 输出整理成紧凑的参考资料条目。

    去掉 "Found N ..." 抬头、decision、score、path 这些噪音，
    只留 ID、签名、说明、package。
    """
    lines = raw.splitlines()
    blocks = []
    cur = None
    for ln in lines:
        s = ln.strip()
        if s.startswith("Found ") and "match(es)" in s:
            continue                      # 去掉抬头
        if s.startswith("### "):
            if cur:
                blocks.append(cur)
            cur = [s]
        elif cur is not None:
            if s.startswith("- decision:") or s.startswith("- score"):
                continue
            if s.startswith("- path:"):
                continue
            if s.startswith("- match:"):
                cur.append("  " + s[len("- match:"):].strip())
                continue
            cur.append("  " + s)
    if cur:
        blocks.append(cur)
    if not blocks:
        return raw.strip()

    out = []
    for b in blocks[:4]:          # 每个查询最多带 4 条
        head = b[0].split("score=")[0].rstrip()
        out.append(head)
        for ln in b[1:]:
            if ln.strip():
                out.append(ln)
    return "\n".join(out)


def build_context(question_text, max_chars=4000):
    """
    根据题目文本构造仓颉参考资料。

    流程：
      1. 从题目里抽出「技术关键词」（去掉题干套话，只留可能有用的词）
      2. 用这些词去知识库检索（matches 视图拿摘要 + 精确文档 ID）
      3. 对命中的**精确文档 ID** 定向展开正文（leaves 视图）
         —— 不能直接对关键词做 leaves 展开，知识库会拒绝宽主题
         （"wide topic leaf expansion refused"），导致拿不到关键契约
      4. 拼成参考资料文本

    题目文本来自 OCR 结果（模型识别出的题干+选项），不是图片，
    所以这里能直接拿到可检索的关键词。
    """
    if not kb_available():
        return ""

    queries = extract_keywords(question_text)
    if not queries:
        return ""

    # 第一轮：摘要检索，顺便拿到精确文档 ID
    # 优先限定 language 域（语言规范），概念题都在这；
    # 没命中再放开全域，避免 std.core 这类通用 API 噪音挤占 prompt
    summaries = search(queries, max_results=3, view="matches", domain="language")
    if not any(s.strip() for s in summaries):
        summaries = search(queries, max_results=3, view="matches")
    summaries = [s for s in summaries if s and s.strip()]
    if not summaries:
        return ""

    # 第二轮：对摘要里命中的 guide-leaf 文档 ID 定向展开正文
    # 只有正文里才有「不能有访问修饰符」「定义时不使用 func 关键字」这类关键契约
    #
    # 注意用 --node 传精确文档 ID（单个叶子），而不是关键词子树 ——
    # 子树展开会把整个 Array/String 话题拖进来（实测 36 页 19000 字符），
    # 真正要的那条 main 契约反而被挤掉。
    #
    # 顺序很重要：按「关键词在摘要里的出现顺序」取，
    # 而不是按分数。题目里先出现的概念才是考点。
    leaf_ids = _collect_leaf_ids(summaries, limit=4, queries=queries)
    leaves = []
    for doc_id in leaf_ids:
        got = search([], view="leaves", timeout=60, nodes=[doc_id])
        for g in got:
            if g and g.strip():
                leaves.append(g)
        if sum(len(x) for x in leaves) > 2500:
            break

    # 组装时优先放正文（契约更硬），再放摘要
    parts = []
    parts.extend(leaves[:4])
    parts.extend(summaries)

    text = "\n\n".join(parts)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n...(已截断)"
    return text


def _collect_leaf_ids(summary_texts, limit=8, queries=None):
    """
    从摘要里挑出值得展开正文的文档 ID。

    优先 guide-leaf（指南叶子，通常含明确契约和示例），
    其次 api-type（类型页本身就是成员列表），跳过 api-member
    （叶子太碎，展开价值低）。

    queries 给出时按「关键词在摘要中的出现顺序」排序，
    保证题目里先出现的概念优先拿到正文。
    """
    # 按关键词顺序分组摘要
    if queries:
        ordered = []
        for q in queries:
            ql = q.lower()
            for text in summary_texts:
                if ql in text.lower() and text not in ordered:
                    ordered.append(text)
        for text in summary_texts:
            if text not in ordered:
                ordered.append(text)
        summary_texts = ordered

    ids = []
    for text in summary_texts:
        for line in text.splitlines():
            s = line.strip()
            if not s.startswith("### "):
                continue
            # 形如：### 1. language.package.3-程序入口.3-1-main-函数 [guide-leaf L5]
            m = re.match(r"^###\s+\d+\.\s+(\S+)\s+\[(\S+)", s)
            if not m:
                continue
            doc_id, kind = m.group(1), m.group(2)
            if kind.startswith("guide-leaf") or kind.startswith("guide-index"):
                if doc_id not in ids:
                    ids.append(doc_id)
            elif kind.startswith("api-type"):
                if doc_id not in ids:
                    ids.append(doc_id)
    return ids[:limit]


# 常见的题干套话/无关词，检索时排除
_STOPWORDS = {
    "下列", "哪个", "以下", "正确", "错误", "属于", "使用", "应该", "可以",
    "选项", "答案", "题目", "关于", "函数", "方法", "变量", "类型", "什么",
    "哪一", "语句", "说法", "描述", "特点", "区别", "结果", "输出", "输入",
    "判断", "选择", "填空", "简述", "解释", "例子", "示例", "情况",
    "仓颉中", "仓颉里", "的正确", "签名是", "正确的是", "以下哪个",
    "中声明", "一个只读", "整数常量", "应使用", "属于哪个",
}

# 仓颉/编程里的通用关键字 —— 单独检索它们没意义（会命中 std.ast 之类
# 的语法枚举），只有在和别的词组合时才有检索价值。
_GENERIC_TOKENS = {
    "func", "public", "private", "protected", "internal", "static",
    "const", "let", "var", "class", "struct", "interface", "enum",
    "return", "package", "import", "main", "type", "new", "this",
    "int", "int32", "int64", "int16", "int8", "uint8", "uint16",
    "uint32", "uint64", "float", "double", "bool", "string", "unit",
    "none", "null", "true", "false", "void", "match", "case", "default",
}


def extract_keywords(text):
    """
    从题目文本里提取检索关键词。

    策略：
      1. 清掉选项标号（A. B. C.）和题干套话
      2. 抽出英文标识符（仓颉 API/包名/关键字）和中文词
      3. **仓颉特有的标识符优先**（大驼峰、带点的包名、含下划线的
         特殊符号）；纯通用关键字（func/let/const）单独检索没意义，
         只有和别的词搭配时才留
    """
    if not text:
        return []

    import re

    # 去掉 markdown 表格和题号前缀
    cleaned = re.sub(r"[|`#*_>]", " ", text)
    cleaned = re.sub(r"^\s*\d+[.、]\s*", " ", cleaned, flags=re.M)
    # 去掉选项标号（A. B. C. D.）——它们不是检索词，
    # 否则会检索到 "A." 这种垃圾，浪费查询配额还跑偏结果
    cleaned = re.sub(r"(?m)(?:^|\s)[A-Da-d][.、)]\s*", " ", cleaned)

    # 英文标识符/单词（仓颉里多是这类：ArrayList、let、const、std.collection）
    eng = re.findall(r"[A-Za-z_][A-Za-z0-9_.]{1,40}", cleaned)

    # 中文词（连续 2-8 字）
    cn = re.findall(r"[一-龥]{2,8}", cleaned)

    def is_specific(w):
        """是不是仓颉特有的、值得单独检索的标识符。"""
        if not w:
            return False
        # 带点的包路径，如 std.collection
        if "." in w and len(w) > 4:
            return True
        # 大驼峰类型名，如 ArrayList、HashMap
        if re.match(r"^[A-Z][a-z]+[A-Z]", w):
            return True
        # 全大写常量，如 MAX_SIZE
        if re.match(r"^[A-Z][A-Z0-9_]+$", w) and len(w) > 2:
            return True
        # 带下划线的混合大小写，如 readBigEndian
        if "_" in w and any(c.isupper() for c in w):
            return True
        return False

    specific = []
    generic = []
    seen = set()
    for w in eng:
        lw = w.lower().strip(".")
        if not lw or lw in _STOPWORDS or lw in seen:
            continue
        if len(lw) <= 1:
            continue
        seen.add(lw)
        if is_specific(w):
            specific.append(w)
        elif lw not in _GENERIC_TOKENS:
            specific.append(w)      # 不认识的英文词也值得查
        else:
            generic.append(w)

    for w in cn:
        if w in _STOPWORDS or w in seen:
            continue
        seen.add(w)
        generic.append(w)

    # 关键：题目里最先出现的是**考点**，不是第一个技术标识符。
    # 例："main 函数的正确签名是？A. func main(): Unit B. Array<String>"
    #      Array 出现在选项里、且是参数类型，真正考点是 main。
    # 所以把「出现在题干（第一个问号之前）」的词排前面。
    head_part = cleaned.split("?")[0].split("？")[0]
    head_lower = head_part.lower()

    def rank(items):
        # 稳定排序：题干里的靠前，其余保持原顺序
        return [w for w in items if w.lower() in head_lower] + \
               [w for w in items if w.lower() not in head_lower]

    specific = rank(specific)
    generic = rank(generic)

    # 仓颉特有标识符优先，最多 3 个；再补通用词，最多 3 个
    return (specific[:3] + generic[:3])[:6]


def probe():
    """自检：知识库是否可用、能否检索到东西。"""
    print("仓颉 skill 目录:", SKILL_ROOT or "未找到")
    print("检索脚本:", SEARCH_SCRIPT or "未找到")
    if not kb_available():
        print("状态: 不可用 —— 程序会自动降级为纯云端识题")
        return False

    print("\n[测试1] 检索 main 入口")
    r = search(["main 入口"], max_results=2)
    print(r[0][:600] if r else "  (无结果)")

    print("\n[测试2] 关键词提取")
    q = "1. 仓颉中 main 函数的正确签名是？ A. func main(): Unit B. public func main(): Int64"
    print("  输入:", q)
    print("  提取:", extract_keywords(q))

    print("\n[测试3] 构造参考资料")
    ctx = build_context(q)
    print(ctx[:800] if ctx else "  (无结果)")
    return True


if __name__ == "__main__":
    if "--probe" in sys.argv:
        probe()
    else:
        args = sys.argv[1:]
        if not args:
            print("用法: python cangjie_kb.py \"查询1\" \"查询2\"")
            print("      python cangjie_kb.py --probe")
            sys.exit(0)
        for r in search(args, max_results=3):
            print(r)
            print("-" * 60)
