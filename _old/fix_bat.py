# -*- coding: utf-8 -*-
"""
批处理文件规范检查 / 修复工具

Windows 的 cmd.exe 解析 .bat 有两个硬性要求，违反了就会出现莫名其妙的报错：

1. **纯 ASCII** —— cmd 按系统 ANSI 代码页（本机 GBK）解析文件。
   UTF-8 中文会把行结构打乱，典型症状：
       '卷分段截）' is not recognized as an internal or external command
   （行被中文从中间截断了）

2. **CRLF 换行** —— 纯 LF 会让 cmd 把多行粘成一条：
       '65001' is not recognized as an internal or external command
   （`chcp 65001` 被当成 `65001` 命令）

用法：
    python fix_bat.py           # 检查并自动修复
    python fix_bat.py --check   # 只检查，不修改
"""
import os
import sys

# Windows 批处理文件里必须避开的字符（即使纯 ASCII 也不行）
FORBIDDEN = [
    ("\r\n", "CRLF 换行"),
    ("\n", "LF 换行"),
]


def check(path):
    """返回 (是否合规, 问题列表)"""
    problems = []
    with open(path, "rb") as f:
        data = f.read()

    # 1) 非 ASCII 字节
    non_ascii = [i for i, b in enumerate(data) if b > 127]
    if non_ascii:
        first = non_ascii[0]
        line = data[:first].count(b"\n") + 1
        problems.append(
            "第 %d 行附近有 %d 个非 ASCII 字节 —— cmd 按 GBK 解析会打乱行结构"
            % (line, len(non_ascii)))

    # 2) 换行符
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n") - crlf
    if lf > 0:
        problems.append(
            "有 %d 个裸 LF 换行（需全部改成 CRLF）" % lf)
    if crlf == 0 and lf == 0:
        problems.append("没有任何换行符")

    return (not problems), problems


def fix(path):
    """修复：LF -> CRLF，并把非 ASCII 字符替换掉"""
    with open(path, "rb") as f:
        data = f.read()

    # 非 ASCII -> 占位符（这些行本来就是提示文字，删掉不影响功能）
    out = bytearray()
    for b in data:
        out.append(b if b < 128 else ord("?"))

    # 统一换行
    text = bytes(out).replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    text = text.replace(b"\n", b"\r\n")

    with open(path, "wb") as f:
        f.write(text)
    return True


def main():
    check_only = "--check" in sys.argv

    here = os.path.dirname(os.path.abspath(__file__))
    targets = [f for f in os.listdir(here) if f.lower().endswith(".bat")]

    if not targets:
        print("本目录没有 .bat 文件")
        return 0

    print("=" * 62)
    print("  批处理文件规范检查")
    print("=" * 62)

    all_ok = True
    for name in sorted(targets):
        path = os.path.join(here, name)
        ok, problems = check(path)
        if ok:
            print("\n[OK]   %s" % name)
        else:
            all_ok = False
            print("\n[FAIL] %s" % name)
            for p in problems:
                print("       - %s" % p)
            if not check_only:
                fix(path)
                ok2, probs2 = check(path)
                if ok2:
                    print("       -> 已自动修复")
                else:
                    print("       -> 修复后仍有问题：%s" % probs2)

    print()
    print("-" * 62)
    print("要求：纯 ASCII + CRLF 换行")
    print("=" * 62)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
