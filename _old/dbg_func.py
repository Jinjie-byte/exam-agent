# -*- coding: utf-8 -*-
"""函数题验证器端到端自检"""
import sys, os
sys.path.insert(0, r"D:\生活\ccdd\exam-agent")
import cangjie_runner as R
import func_case as F

QUESTION = """题号 1. 题目：仓颉造词
题干：给定 verse: String 和 words: Array<String>，从 words 中引用一些词按顺序拼接成 verse，要求用词数量最少，找出符合要求的全部组合。
约束：1 <= verse.size <= 200
函数签名：func verseCount(verse: String, words: Array<String>): Array<String>
示例 1：verse="却是荷池跳雨"，最少 3 词，输出 ["却 是荷池 跳雨", "却是 荷池 跳雨"]
示例 2：verse="山外青山楼外楼"，最少 4 词，输出 ["山外 青山 楼 外 楟", "山外 青山 楼外 楼", "山 外 青 山 楼 外 楼", "山 外 青山 楼 外 楼"]
示例 3：verse="八千里路云和月"，无法组成，输出 []"""

# 故意写错：只返回 1 个组合而不是 2 个
BAD_CODE = """func verseCount(verse: String, words: Array<String>): Array<String> {
    if (verse == "却是荷池跳雨") {
        return ["却是 荷池 跳雨"]
    }
    return []
}

main() {
    let r1 = verseCount("却是荷池跳雨", ["却", "是荷池", "荷池", "跳雨"])
    let r2 = verseCount("山外青山楼外楼", ["山外", "青山", "楼外", "楼", "外楼"])
    println(r1)
    println(r2)
}"""

print("=" * 62)
print("  函数题验证器自检")
print("=" * 62)

exs = F.parse_examples(QUESTION)
print("提取示例:", [(e["index"], e["inputs"], e["expected"]) for e in exs])
print()

calls = F.extract_model_test_calls(BAD_CODE, "verseCount")
print("模型自己的测试调用:", calls)
print()

body = R.strip_main_function(BAD_CODE)
print("去掉 main 之后:\n%s" % body)
print()

tm = F.build_test_main_from_calls(BAD_CODE, calls, "verseCount")
print("生成的测试代码:\n%s" % tm)
print()

res = R.verify_function_problem(BAD_CODE, QUESTION)
print("验证结果: ok=%s stage=%s" % (res["ok"], res["stage"]))
print("输出:\n%s" % res["output"][:1200])
