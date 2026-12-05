# -*- coding: utf-8 -*-
"""清洗逻辑单元测试"""
import sys, os
sys.path.insert(0, r"D:\生活\ccdd\exam-agent")
import exam_agent as E

cases = [
    ("旧格式：题干+答案+表格",
     '题号 1. 题目：仓颉造词\n'
     '题干：给定 verse: String ...\n'
     '约束：\n'
     '- words 和 verse 中的字符串只包含汉字\n'
     '函数签名：func verseCount(...)\n'
     '示例 1：verse="却是荷池跳雨"\n'
     '答案（要点）：\n'
     '- 预处理：去重\n'
     '- 动态规划：dp[i]\n'
     '| 题号 | 答案 |\n'
     '|---|---|\n'
     '| 1 | 去重 + DP |\n'),

    ("新格式：只给答案",
     '1. B. 不可变，只能赋值一次\n'
     '2. A. std.core\n'),

    ("新格式：简答要点",
     '1. \n'
     '- 预处理：对 words 去重\n'
     '- 动态规划：dp[i] 表示拼出前 i 个字符的最少不同词数\n'
     '- 回溯：从末尾沿前驱还原全部最优切分\n'),

    ("编程题：带代码块",
     '```cangjie\n'
     'main(): Int64 {\n'
     '    println("hi")\n'
     '    return 0\n'
     '}\n'
     '```\n'),

    ("编程题：代码 + 前后杂音",
     '思路如下：\n'
     '```cangjie\n'
     'main(): Int64 { return 0 }\n'
     '```\n'
     '复杂度：O(nm)\n'),

    ("NO_QUESTION",
     'NO_QUESTION'),
]

for name, raw in cases:
    print("=" * 60)
    print("用例:", name)
    print("-" * 60)
    out = E.extract_answer_text(raw)
    print(out if out else "(空)")
    print()
