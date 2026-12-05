# -*- coding: utf-8 -*-
"""
dsh_client.py —— 调本机 DeepSeek Harness（DSH）的唯一入口

DSH 是有工具的本地 Agent：能看图片、能写文件、能跑 shell。
`dsh headless` 是它的非交互模式，跑完一次任务就退出：

    dsh headless "<任务>"          任务写在参数里
    echo "<任务>" | dsh headless - 任务走 stdin（推荐，见下）

契约（来自 `dsh headless --help`）：
    stdout   最后一个 assistant 文本 = 最终答案
    stderr   推理增量等诊断信息
    退出码   0 = 这一轮跑完了。**不代表代码测试通过**

★ 工作目录必须在 %USERPROFILE% 下 —— 这是本模块最重要的约束。
  DSH 0.1.7+ 的 workspace-write 沙箱在 spawn 每条命令前都要给工作区根目录
  做 ACL 授权（grantWrite），需要 WRITE_DAC | WRITE_OWNER 两个权限。
  非系统盘新建目录的默认 ACL 只给 Authenticated Users: Modify，
  属主隐式权限也只有 WRITE_DAC，缺 WRITE_OWNER →
      SetNamedSecurityInfoW failed (Win32 5): grantWrite(...)
  沙箱 fail-closed，命令**从未 spawn**。表现是「文件能读写，命令全废」，
  DSH 会老实报告"未通过"但给不出真实编译结果。
  %USERPROFILE% 下的目录天生给用户 SID FullControl，不受影响。
  实测：D:\\生活\\ccdd\\_t 下必失败；C:\\Users\\12393\\ 下正常。
  参见 github.com/deepseek-ai/deepseek-harness discussion #8232。

★ 输出必须写文件，不能用管道。
  dsh.cmd 会拉起 Electron 主进程，子进程继承管道句柄且不立刻退出，
  管道拿不到 EOF，subprocess.run 实测挂 900 秒不返回。

★ 任务必须走 stdin（参数 `-`）。
  题目里有中文、引号、换行，拼进命令行会被 cmd 的转义规则破坏。
"""

import json
import os
import shutil
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))

DSH_CANDIDATES = [
    r"D:\ai\DSH\resources\runtime\cli\bin\dsh.cmd",
    r"C:\Program Files\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd",
    os.path.expandvars(
        r"%LOCALAPPDATA%\Programs\DeepSeek Harness"
        r"\resources\runtime\cli\bin\dsh.cmd"),
]

# 仓颉工具链（DSH 跑 cjc 时要在它的 PATH 里）
CANGJIE_BIN = r"C:\Program Files (x86)\Cangjie-1.2.1\bin"

# DSH 的工作目录。**必须在 %USERPROFILE% 下**，原因见模块 docstring。
WORK_ROOT = os.path.join(os.path.expanduser("~"), ".dsh_exam_work")

# 上次验证成功的 key 存这里，避免每次都先撞一次坏的（401 白等一个往返）
_GOOD_KEY_FILE = os.path.join(HERE, ".deepseek_good_key")


# ---------------------------------------------------------------------------
# 定位与自检
# ---------------------------------------------------------------------------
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
    return False, "未找到 DeepSeek Harness 的 dsh.cmd（检查 D:\\ai\\DSH 是否还在）"


def dsh_home():
    return os.environ.get("DSH_HOME") or os.path.join(
        os.path.expanduser("~"), ".dsh")


def cangjie_ok():
    """仓颉工具链是否在预期位置。"""
    return os.path.isfile(os.path.join(CANGJIE_BIN, "cjc.exe"))


# ---------------------------------------------------------------------------
# 凭据
# ---------------------------------------------------------------------------
def _key_from_models_json():
    """
    从 ~/.workbuddy/models.json 里找 DeepSeek 的 key。

    本机环境变量里的 DEEPSEEK_API_KEY 实测是失效的（401），
    真正能用的在 models.json 里，所以两个来源都要试。
    """
    path = os.path.join(os.path.expanduser("~"), ".workbuddy", "models.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None

    for item in (data if isinstance(data, list) else [data]):
        if not isinstance(item, dict):
            continue
        key = str(item.get("apiKey") or item.get("api_key") or "").strip()
        if not key:
            continue
        hay = " ".join(str(item.get(k) or "")
                       for k in ("url", "vendor", "id", "name")).lower()
        if "deepseek" in hay:
            return key
    return None


def api_keys():
    """按优先级返回候选 key 列表。"""
    keys = []

    try:
        with open(_GOOD_KEY_FILE, "r", encoding="utf-8") as f:
            k = f.read().strip()
        if k:
            keys.append(k)
    except OSError:
        pass

    env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if env_key and env_key not in keys:
        keys.append(env_key)

    wb = _key_from_models_json()
    if wb and wb not in keys:
        keys.append(wb)

    return keys


def _remember_good_key(key):
    try:
        with open(_GOOD_KEY_FILE, "w", encoding="utf-8") as f:
            f.write(key)
    except OSError:
        pass


def ensure_env_file(verbose=False):
    """
    把可用的 key 写进 $DSH_HOME/.env。

    headless profile 会禁用 GUI 保存的凭据，只认三个地方：
    环境变量 / <运行目录>/.env / $DSH_HOME/.env。
    写这里比每次在代码里塞环境变量干净，也不污染系统环境。
    """
    keys = api_keys()
    if not keys:
        return None
    key = keys[0]

    path = os.path.join(dsh_home(), ".env")
    line = "DEEPSEEK_API_KEY=%s" % key
    try:
        old = ""
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                old = f.read()
        kept = [ln for ln in old.splitlines()
                if ln.strip() and not ln.strip().startswith("#")
                and ln.split("=", 1)[0].strip() != "DEEPSEEK_API_KEY"]
        new = "\n".join(kept + [line]) + "\n"
        if new != old:
            os.makedirs(dsh_home(), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
            if verbose:
                print("[DSH] 凭据已写入 %s" % path)
    except Exception:
        pass
    return key


# ---------------------------------------------------------------------------
# 核心：跑一次任务
# ---------------------------------------------------------------------------
def run(task, timeout=180, write=False, workdir=None, verbose=False,
        label="DSH"):
    """
    让 DSH 跑一次任务，返回 (答案文本, 耗时秒数)。

    参数
        task     : 任务文本（走 stdin，中文/换行/引号都安全）
        timeout  : 硬超时秒数，超了杀掉整个进程树
        write    : True 时给 workspace-write 权限，让它能写文件、跑 cjc
        workdir  : 工作目录，默认用 WORK_ROOT。**必须在 %USERPROFILE% 下**
        label    : 打印时用的前缀

    失败抛 RuntimeError（消息里带 stderr 最后一行有用信息）。
    """
    dsh = find_dsh()
    if not dsh:
        raise RuntimeError(available()[1])

    ensure_env_file(verbose=verbose)

    wd = workdir or WORK_ROOT
    os.makedirs(wd, exist_ok=True)

    env = dict(os.environ)
    keys = api_keys()
    if keys:
        # 必须显式设成能用的 key：环境变量会**盖住** $DSH_HOME/.env，
        # 系统里那个失效的 key 在的话会直接 401。
        env["DEEPSEEK_API_KEY"] = keys[0]
        _remember_good_key(keys[0])
    else:
        env.pop("DEEPSEEK_API_KEY", None)

    if os.path.isdir(CANGJIE_BIN):
        env["PATH"] = CANGJIE_BIN + os.pathsep + env.get("PATH", "")
    env["PYTHONIOENCODING"] = "utf-8"

    cmd = [dsh, "headless"]
    if write:
        cmd += ["--permission-mode", "workspace-write",
                "--approval-policy", "never"]
    cmd += ["-"]

    out_path = os.path.join(wd, "_dsh_out.txt")
    err_path = os.path.join(wd, "_dsh_err.txt")

    if verbose:
        print("[%s] 运行中（最长 %d 秒）..." % (label, timeout))

    t0 = time.time()
    with open(out_path, "wb") as fo, open(err_path, "wb") as fe:
        proc = subprocess.Popen(
            cmd,
            cwd=wd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=fo,
            stderr=fe,
            shell=True,                 # dsh.cmd 必须经 cmd.exe 执行
            creationflags=0x00000200,   # CREATE_NEW_PROCESS_GROUP，便于整树杀掉
        )
        try:
            proc.communicate(input=task.encode("utf-8"), timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc.pid)
            raise RuntimeError(
                "%s 超时（%d 秒）。题目太难它自己反复编译太久，"
                "可以加大超时" % (label, timeout))
        finally:
            _kill_tree(proc.pid, quiet=True)

    elapsed = time.time() - t0

    with open(out_path, "rb") as f:
        out = f.read().decode("utf-8", "replace").strip()
    with open(err_path, "rb") as f:
        err = f.read().decode("utf-8", "replace")

    if verbose:
        print("[%s] 完成，耗时 %.1f 秒（退出码 %s）"
              % (label, elapsed, proc.returncode))

    if out:
        return out, elapsed

    tail = [ln for ln in err.strip().splitlines()
            if ln.strip() and not ln.startswith("(node:")
            and not ln.startswith("(Use ")]
    detail = tail[-1][:300] if tail else "无输出"
    raise RuntimeError("%s 没有给出答复（%.0f 秒）：%s"
                       % (label, elapsed, detail))


def _kill_tree(pid, quiet=False):
    """
    杀掉某进程及其全部子进程。

    只杀父进程不够：cmd.exe 被杀后底下的 Electron 还在，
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


# ---------------------------------------------------------------------------
# 图片落盘（DSH 用工具读文件，看不了内存里的字节）
# ---------------------------------------------------------------------------
def save_images(images, workdir=None):
    """把 PNG 字节写成文件，返回路径列表。"""
    wd = workdir or WORK_ROOT
    os.makedirs(wd, exist_ok=True)
    paths = []
    for i, b in enumerate(images, 1):
        p = os.path.join(wd, "shot_%d.png" % i)
        with open(p, "wb") as f:
            f.write(b)
        paths.append(p)
    return paths


def clean_workdir(workdir=None):
    """清掉上一轮的产物，避免 DSH 读到旧代码。"""
    wd = workdir or WORK_ROOT
    if not os.path.isdir(wd):
        return
    for name in os.listdir(wd):
        if name.startswith(("solution", "probe", "_dsh_", "shot_")):
            try:
                p = os.path.join(wd, name)
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.remove(p)
            except OSError:
                pass


if __name__ == "__main__":
    ok, info = available()
    print("DSH 可用    :", ok)
    print("dsh.cmd     :", info)
    print("DSH_HOME    :", dsh_home())
    print("工作目录    :", WORK_ROOT)
    print("  在用户目录 :", WORK_ROOT.lower().startswith(
        os.path.expanduser("~").lower()))
    print("仓颉工具链  :", "有" if cangjie_ok() else "无（%s）" % CANGJIE_BIN)
    ks = api_keys()
    print("候选 key    :", len(ks))
    for k in ks:
        print("   ", k[:10] + "..." + k[-4:])
