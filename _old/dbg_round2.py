# -*- coding: utf-8 -*-
"""复现闭环第2轮：看云端在多轮上下文下返回的代码换行是否完好"""
import sys, json, base64, urllib.request
sys.path.insert(0, r"D:\生活\ccdd\exam-agent")
import exam_agent as E

png = open(r"D:\生活\ccdd\exam-agent\samples\q_verse.png", "rb").read()

# 第1轮的答案（故意带换行）
first = '''```cangjie
import std.console.*
import std.collection.*

main(): Unit {
    let verseLine = Console.stdIn.readln() ?? ""
    let wordsLine = Console.stdIn.readln() ?? ""
    let rawWords = wordsLine.split(",", removeEmptyEntries: true, trim: true)
}
```'''

msgs = [
    {"role": "user", "content": E._build_user_content(png)},
    {"role": "assistant", "content": first},
    {"role": "user", "content": (
        "我把你刚才的代码**实际用仓颉编译器编译运行**了，失败了。\n"
        "以下是真实的编译/运行错误：\n\n```\n"
        "error: unknown named argument prefix 'removeEmptyEntries:'\n```\n\n"
        + E.CANGJIE_ENV_HINT + E._error_hint("unknown named argument prefix 'removeEmptyEntries:'")
        + "\n请根据这个错误修正代码，**只输出修正后的完整代码**"
          "（用 ```cangjie 代码块包裹），不要解释。")},
]

out = E.ask_ai(png, "glm-5.3-flash", messages=msgs)
print("\n\n===== 返回内容 repr（前 600 字符）=====")
print(repr(out[:600]))
print("\n换行数:", out.count("\n"))
