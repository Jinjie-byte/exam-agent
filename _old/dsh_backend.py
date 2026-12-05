# -*- coding: utf-8 -*-
"""
dsh_backend.py —— 接本机已装的 DeepSeek Harness（DSH）

DSH 是 DeepSeek 官方的本地 Agent 运行环境。它带一个 headless 子命令，
可以非交互跑一次任务然后退出：

    dsh headless "<任务>"

按官方文档（@deepseek-ai/dsh-headless README）的契约：

    通道      内容
    ------    --------------------------------------------
    stdout    最后一个非空 assistant 文本（**就是最终答案**）
    stderr    dsh: reasoning: 下的推理增量
    退出码    0 = turn 正常结束；非 0 = 中止或报错

所以这里**不加 --json**，直接读 stdout 就是干净答案。
另外官方明确写了：退出码 0 只代表「这一轮跑完了」，
**不代表你的代码测试通过了** —— 所以上层还要自己再用 cjc 验一遍。

凭据：headless profile 会**禁用 GUI 保存的凭据**，只认这三处
    1. 启动环境变量 DEEPSEEK_API_KEY
    2. <运行目录>/.env
    3. $DSH_HOME/.env
本机环境变量里那个 key 是失效的（401），所以这里统一从 llm_backend
取可用的 key，写进 $DSH_HOME/.env，让 DSH 自己去读。
"""

import json
import os
import shutil
import subprocess
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))

# DSH 的默认安装位置（桌面快捷方式指向 D:\ai\DSH）
DSH_CANDIDATES = [
    r"D:\ai\DSH\resources\runtime\cli\bin\dsh.cmd",
    r"C:\Program Files\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd",
    os.path.expandvars(
        r"%LOCALAPPDATA%\Programs\DeepSeek Harness"
        r"\resources\runtime\cli\bin\dsh.cmd"),
]


def find_dsh():
    """返回可用的 dsh.cmd 路径，找不到返回 None。"""
    for p in DSH_CANDIDATES:
        if p and os.path.isfile(p):
            return p
    return None


def available():
    """返回 (是否可用, 说明文字)。"""
    p = find_dsh()
    if p:
        return True, p
    return False, "未找到 DeepSeek Harness 的 dsh.cmd"


def dsh_home():
    """DSH 的数据目录，默认 ~/.dsh。"""
    return os.environ.get("DSH_HOME") or os.path.join(
        os.path.expanduser("~"), ".dsh")


def _good_api_key():
    """
    取一个能用的 DeepSeek API key。

    本机环境变量里的 DEEPSEEK_API_KEY 实测是失效的（401），
    真正能用的那个在 ~/.workbuddy/models.json 里，所以向 llm_backend 借。
    """
    try:
        import llm_backend
        keys = llm_backend.read_deepseek_keys()
        return keys[0] if keys else None
    except Exception:
        return None


def ensure_env_file(verbose=False):
    """
    把可用的 key 写进 $DSH_HOME/.env，供 headless 读取。

    这是官方文档指定的凭据位置之一，比每次在代码里塞环境变量干净，
    也不会污染用户的系统环境。已存在相同的值就不重写。

    返回写入的 key（或 None）。
    """
    key = _good_api_key()
    if not key:
        return None

    path = os.path.join(dsh_home(), ".env")
    line = "DEEPSEEK_API_KEY=%s" % key

    try:
        old = ""
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                old = f.read()

        kept = []
        for ln in old.splitlines():
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            if s.split("=", 1)[0].strip() == "DEEPSEEK_API_KEY":
                continue
            kept.append(ln)

        new = "\n".join(kept + [line]) + "\n"
        if new != old:
            os.makedirs(dsh_home(), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
            if verbose:
                print("[DSH] 已写入凭据 -> %s" % path)
        return key
    except Exception:
        return key


def ask(images, instruction, timeout=180, verbose=False, allow_write=False):
    """
    让 DSH 看图片并回答问题。

    参数
        images      : 图片字节（单个 bytes 或 list[bytes]）
        instruction : 给它的指令（题目要求、输出格式等）
        timeout     : 硬超时秒数，超了就杀掉整个进程树
        allow_write : True 时给 workspace-write 权限，
                      让它能自己写文件、跑 cjc 编译、自己改

    返回
        答案文本（str）。失败抛 RuntimeError。

    两个实现要点（都是踩过坑才这么写的）：

    1. 输出写文件，不用管道。
       dsh.cmd 会拉起 DeepSeek Harness.exe（Electron 主进程），
       子进程继承管道句柄且 Electron 不立刻退出，管道拿不到 EOF，
       subprocess.run 就一直挂着（实测挂 900 秒没返回）。

    2. 任务走 stdin（参数 `-`）。
       题目文本有中文、引号、换行，拼进一条 cmd 命令行会被转义规则破坏。
    """
    dsh = find_dsh()
    if not dsh:
        raise RuntimeError("未找到 DeepSeek Harness（dsh.cmd）")

    if isinstance(images, (bytes, bytearray)):
        images = [bytes(images)]
    images = [bytes(b) for b in images]

    # 凭据走官方位置，不污染系统环境变量
    ensure_env_file(verbose=verbose)

    # DSH 有 workspace 概念，图片放工作目录里能避免
    # 「path is outside workspace」的告警
    workdir = tempfile.mkdtemp(prefix="dsh_exam_")
    try:
        paths = []
        for i, b in enumerate(images, 1):
            p = os.path.join(workdir, "shot_%d.png" % i)
            with open(p, "wb") as f:
                f.write(b)
            paths.append(p)

        lines = []
        if len(paths) == 1:
            lines.append("图片文件：%s" % paths[0])
        else:
            lines.append(
                "这里有 %d 张图片。它们属于**同一份材料**"
                "（比如一份很长的试卷被分段截图），请按编号顺序"
                "当成一份连续的材料综合阅读，不要当成多份独立试卷分别作答。"
                % len(paths))
            for i, p in enumerate(paths, 1):
                lines.append("  【第 %d/%d 张】%s" % (i, len(paths), p))
        lines.append("")
        lines.append(instruction)
        task = "\n".join(lines)

        env = dict(os.environ)
        key = _good_api_key()
        if key:
            # 必须显式设成能用的 key：实测环境变量会**盖住** $DSH_HOME/.env，
            # 系统里那个失效的 DEEPSEEK_API_KEY 在的话会直接 401。
            env["DEEPSEEK_API_KEY"] = key
        else:
            # 没有可用的 key，就把坏的摘掉，让 .env 生效
            env.pop("DEEPSEEK_API_KEY", None)
        env["PYTHONIOENCODING"] = "utf-8"

        cmd = [dsh, "headless"]
        if allow_write:
            cmd += ["--permission-mode", "workspace-write",
                    "--approval-policy", "never"]
        cmd += ["-"]

        out_path = os.path.join(workdir, "_out.txt")
        err_path = os.path.join(workdir, "_err.txt")

        if verbose:
            print("[DSH] 运行中（最长 %d 秒）..." % timeout)

        t0 = time.time()
        with open(out_path, "wb") as fo, open(err_path, "wb") as fe:
            proc = subprocess.Popen(
                cmd,
                cwd=workdir,
                env=env,
                stdin=subprocess.PIPE,
                stdout=fo,
                stderr=fe,
                shell=True,                 # dsh.cmd 必须经 cmd.exe 执行
                creationflags=0x00000200,   # 独立进程组，便于整树杀掉
            )
            try:
                proc.communicate(input=task.encode("utf-8"), timeout=timeout)
            except subprocess.TimeoutExpired:
                _kill_tree(proc.pid)
                raise RuntimeError(
                    "DSH 超时（%d 秒）。这道题它自己反复编译修改太久，"
                    "可以加大超时，或改用 --backend deepseek" % timeout)
            finally:
                _kill_tree(proc.pid, quiet=True)

        elapsed = time.time() - t0

        with open(out_path, "rb") as f:
            out = f.read().decode("utf-8", "replace").strip()
        with open(err_path, "rb") as f:
            err = f.read().decode("utf-8", "replace")

        if verbose:
            print("[DSH] 完成，耗时 %.1f 秒（退出码 %s）"
                  % (elapsed, proc.returncode))

        # 官方契约：stdout 就是最终答案
        if out:
            return out

        # stdout 空 = 没产出答案，把 stderr 里最有用的那行带出来
        tail = [ln for ln in err.strip().splitlines()
                if ln.strip() and not ln.startswith("(node:")]
        detail = tail[-1][:300] if tail else "无输出"
        raise RuntimeError("DSH 没有给出答复（%.0f 秒）：%s" % (elapsed, detail))
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _kill_tree(pid, quiet=False):
    """
    杀掉某进程及其全部子进程。

    只杀父进程不够：cmd.exe 被杀掉后，底下的 Electron 还在，
    会继续占内存和句柄。taskkill /T 才是连进程树一起清。
    """
    if not pid:
        return
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
    except Exception:
        if not quiet:
            raise


if __name__ == "__main__":
    ok, info = available()
    print("DSH 可用:", ok)
    print("路径:", info)
    print("DSH_HOME:", dsh_home())
    print(".env 存在:", os.path.isfile(os.path.join(dsh_home(), ".env")))
    key = _good_api_key()
    print("将使用的 key:", (key[:10] + "..." + key[-4:]) if key else "无")
