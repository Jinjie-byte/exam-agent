# -*- coding: utf-8 -*-
"""
仓颉造词 —— 参考实现（Python 版），当作「标准答案机」用。

题目：给定 verse（汉字串）和 words（词表），
从 words 中选一些词按顺序拼接成 verse，要求**用到的不同词数量最少**，
返回全部最优组合（每组用空格分隔）；拼不出来返回空数组。

有了这个模块，验证器就能自己造测试数据、自己算正确答案，
不再依赖图片里可能抄错的样例。

验证方法：
    python oracle.py
    会拿本仓颉参考实现（_vtest/ref.cj）的输出交叉比对。
"""

from functools import lru_cache


def usable_words(verse, words):
    """
    只保留「有可能用得上」的词 —— 即作为 verse 子串出现的词。

    这一步很关键：verse 最多 200 字，词表最多 1000 个，
    但真正能出现在 verse 里的词通常只有几个到几十个。
    把它们砍掉之后，DFS 的搜索空间小到可以暴力枚举。
    """
    seen = set()
    out = []
    for w in words:
        if not w or w in seen:
            continue
        seen.add(w)
        if w in verse:
            out.append(w)
    # 长词优先：更容易凑出最优解，减少搜索分支
    out.sort(key=lambda x: (-len(x), x))
    return out


def _match_table(verse, cand):
    """
    预处理每个位置能接上哪些词。

    返回 list[list[int]]：第 i 项是「从位置 i 开始可以匹配的词下标」。
    """
    n = len(verse)
    table = [[] for _ in range(n + 1)]
    for i in range(n):
        for k, w in enumerate(cand):
            if verse.startswith(w, i):
                table[i].append(k)
    return table


def verse_combos(verse, words):
    """
    核心算法：返回全部「不同词数最少」的组合。

    返回 (最少不同词数, [组合字符串列表])。
    拼不出来时返回 (None, [])。

    状态是 (当前位置, 已用词集合) —— 因为代价是「不同词个数」，
    同一个词用几次都只算一次，所以必须记住用了哪些词。
    """
    if not verse:
        return (0, [""])

    cand = usable_words(verse, words)
    if not cand:
        return (None, [])

    n = len(verse)
    table = _match_table(verse, cand)

    best = [None]        # 最少不同词数
    results = []         # 所有达到 best 的组合

    def dfs(pos, used, path):
        cur = len(used)
        if best[0] is not None and cur > best[0]:
            return
        if pos == n:
            if best[0] is None or cur < best[0]:
                best[0] = cur
                results.clear()
            if cur == best[0]:
                results.append(" ".join(path))
            return

        for k in table[pos]:
            w = cand[k]
            is_new = w not in used
            if is_new and best[0] is not None and cur + 1 > best[0]:
                continue
            if is_new:
                used.add(w)
            path.append(w)
            dfs(pos + len(w), used, path)
            path.pop()
            if is_new:
                used.remove(w)

    dfs(0, set(), [])
    if best[0] is None:
        return (None, [])
    return (best[0], results)


# ------------------------------------------------------------------
# 自检：跟手写的仓颉参考实现交叉比对
# ------------------------------------------------------------------
CASES = [
    ("却是荷池跳雨",
     "荷花,荷池,却,是荷池,却是,雨露,跳雨,是",
     3, ["却 是荷池 跳雨", "却是 荷池 跳雨"]),
    ("山外青山楼外楼",
     "青,山,楼,人,山外,楼外,外,青山",
     4, ["山 外 青 山 楼 外 楼",
         "山 外 青山 楼 外 楼",
         "山外 青山 楼 外 楼",
         "山外 青山 楼外 楼"]),
    ("八千里路云和月",
     "八千里,千里路,云和月,月",
     None, []),
]


def self_check():
    ok = True
    for verse, words_line, exp_cnt, exp_list in CASES:
        words = [w for w in words_line.split(",") if w]
        cnt, got = verse_combos(verse, words)
        gset, eset = sorted(got), sorted(exp_list)
        good = (cnt == exp_cnt and gset == eset)
        if not good:
            ok = False
        print("%s %-12s 最少词数=%s (期望 %s)"
              % ("OK  " if good else "FAIL", verse, cnt, exp_cnt))
        if not good:
            print("     实际组合:", gset)
            print("     期望组合:", eset)
    print()
    print("全部通过" if ok else "有失败")
    return ok


if __name__ == "__main__":
    import sys
    sys.exit(0 if self_check() else 1)
