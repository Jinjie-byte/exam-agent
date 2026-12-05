# -*- coding: utf-8 -*-
"""
llm_backend.py —— LLM 后端适配层

支持两个后端，接口一致，切换只改配置：

1. **DeepSeek 官方 API**（推荐用自己的 key）
   - 端点  https://api.deepseek.com/chat/completions
   - 鉴权  Authorization: Bearer <你的 key>
   - 模型  deepseek-flash（原生多模态，支持图片）
   - 价格  闲时 $0.15 / $0.60 每百万 token（高峰时段翻倍）
           一次截屏 OCR 大约几千 token，约 $0.002

2. **WorkBuddy 云端**（免密钥，备用）
   - 端点  https://<app>.app.workbuddy.host/.cloud/llm/chat/completions
   - 鉴权  x-wb-webapp-access-key: <publishableKey>
   - 模型  glm-5.3-flash / minimax-m3.1-flash / space-bunny / glm-5.4

两个后端都是 OpenAI 兼容格式，图片都用
    {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}
所以上层代码（prompt、清洗、验证闭环）完全不用改。

key 的读取顺序：
    1. 环境变量 DEEPSEEK_API_KEY
    2. 同目录下的 deepseek_key.txt（内容就是 key 那一行）
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# 后端定义
# ---------------------------------------------------------------------------
BACKENDS = {
    "dsh": {
        "name": "DeepSeek Harness（本机）",
        "endpoint": "本地 dsh headless",
        "models_endpoint": None,
        "auth_style": "local",        # 由 dsh_backend 自己处理
        "models": ["dsh-default"],
        "default_model": "dsh-default",
        "image_detail": None,
    },
    "deepseek": {
        "name": "DeepSeek API",
        "endpoint": "https://api.deepseek.com/chat/completions",
        "models_endpoint": "https://api.deepseek.com/models",
        "auth_style": "bearer",       # Authorization: Bearer <key>
        "models": [
            "deepseek-flash",        # 原生多模态，支持图片，便宜
            "deepseek-v4-pro",       # 无视觉，最强推理
        ],
        "default_model": "deepseek-flash",
        # 图片精度：auto = 保留原图（题目要看得清，别用 low）
        "image_detail": "auto",
    },
    "workbuddy": {
        "name": "WorkBuddy 云端",
        "endpoint": ("https://bmachine-cloud.app.workbuddy.host"
                     "/.cloud/llm/chat/completions"),
        "models_endpoint": ("https://bmachine-cloud.app.workbuddy.host"
                            "/.cloud/llm/models"),
        "auth_style": "wb",           # x-wb-webapp-access-key: <key>
        "key": ("wbpk_8kTpozKFg0HVTpdZ3Zc6nA_"
                "7lTativVWks7ckSq9dJKFOwuGJ6iFJlB"),
        "models": [
            "glm-5.3-flash",
            "minimax-m3.1-flash",
            "space-bunny",
            "deepseek-v4.1-flash",
            "glm-5.4",
        ],
        "default_model": "glm-5.3-flash",
        "image_detail": None,
    },
}


def _key_from_workbuddy_models():
    """
    从 WorkBuddy 的 models.json 里找 DeepSeek 配置。

    那个文件长这样：
        [{"name": "DeepSeek-V4.1-Flash",
          "apiKey": "sk-...",
          "url": "https://api.deepseek.com/chat/completions"}]

    有些环境的 DEEPSEEK_API_KEY 环境变量是过期的/无效的，
    而这个文件里配的是能用的，所以两个来源都试。
    """
    path = os.path.join(os.path.expanduser("~"), ".workbuddy", "models.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None

    items = data if isinstance(data, list) else [data]
    for item in items:
        if not isinstance(item, dict):
            continue
        key = str(item.get("apiKey") or item.get("api_key") or "").strip()
        if not key:
            continue
        # 匹配 DeepSeek：url / vendor / id / name 任一含 deepseek
        hay = " ".join([
            str(item.get("url") or ""),
            str(item.get("vendor") or ""),
            str(item.get("id") or ""),
            str(item.get("name") or ""),
        ]).lower()
        if "deepseek" in hay:
            return key
    return None


# 上次验证成功的 key 存这里，下次优先用它，避免每次都先撞坏的
_GOOD_KEY_FILE = os.path.join(HERE, ".deepseek_good_key")


def _cached_good_key():
    """读上次验证成功的 key（没有就返回 None）。"""
    try:
        with open(_GOOD_KEY_FILE, "r", encoding="utf-8") as f:
            k = f.read().strip()
        return k or None
    except OSError:
        return None


def remember_good_key(key):
    """记住这个 key 能用，下次排第一。"""
    if not key:
        return
    try:
        with open(_GOOD_KEY_FILE, "w", encoding="utf-8") as f:
            f.write(key)
    except OSError:
        pass


def read_deepseek_keys():
    """
    收集所有候选的 DeepSeek API key（按优先级）。

    实测遇到过：环境变量 DEEPSEEK_API_KEY 是无效/过期的，
    而 ~/.workbuddy/models.json 里配的那个才能用。
    所以这里返回**列表**，由调用方逐个试。

    顺序：
        1. 上次验证成功的 key（.deepseek_good_key）
        2. 环境变量 DEEPSEEK_API_KEY
        3. 同目录 deepseek_key.txt
        4. WorkBuddy models.json

    把验证过的 key 排最前面，是为了避免每次启动都先撞一次坏的，
    白等一个 401 往返。
    """
    keys = []

    cached = _cached_good_key()
    if cached:
        keys.append(cached)

    env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if env_key and env_key not in keys:
        keys.append(env_key)

    path = os.path.join(HERE, "deepseek_key.txt")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and line not in keys:
                        keys.append(line)
        except OSError:
            pass

    wb_key = _key_from_workbuddy_models()
    if wb_key and wb_key not in keys:
        keys.append(wb_key)

    return keys


def read_deepseek_key():
    """
    读取 DeepSeek API key（取第一个候选）。

    注意：环境变量里的 key 有可能是无效的，
    所以实际调用时应该用 read_deepseek_keys() 逐个试。
    """
    keys = read_deepseek_keys()
    return keys[0] if keys else None


def build_headers(backend, api_key=None):
    """按后端生成请求头。"""
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    if backend["auth_style"] == "bearer":
        key = api_key or read_deepseek_key()
        if not key:
            raise RuntimeError(
                "缺少 DeepSeek API key。请设置环境变量 DEEPSEEK_API_KEY，"
                "或在 %s 下放一个 deepseek_key.txt 文件。"
                % os.path.basename(HERE))
        headers["Authorization"] = "Bearer " + key
    else:
        headers["x-wb-webapp-access-key"] = backend["key"]
    return headers


def select_backend(preferred=None, api_key=None):
    """
    选一个后端。

    优先顺序：
      1. 调用方明确指定（preferred）
      2. 本机装了 DeepSeek Harness → dsh（复用你桌面那个，走你的账号）
      3. 有 DeepSeek API key → deepseek
      4. 否则 → workbuddy

    返回 (backend_dict, backend_key)
    """
    if preferred:
        key = preferred.lower()
        if key not in BACKENDS:
            raise ValueError("未知后端：%s（可选：%s）"
                             % (preferred, ", ".join(BACKENDS)))
        return BACKENDS[key], key

    if dsh_available():
        return BACKENDS["dsh"], "dsh"

    if api_key or read_deepseek_keys():
        return BACKENDS["deepseek"], "deepseek"
    return BACKENDS["workbuddy"], "workbuddy"


def dsh_available():
    """本机是否装了 DeepSeek Harness 命令行入口。"""
    try:
        import dsh_backend
        return dsh_backend.available()[0]
    except Exception:
        return False


# 记录哪些 key 已经确认不可用，避免每次都先撞一遍坏的
_BAD_KEYS = set()


def mark_bad_key(key):
    """标记某个 key 不可用。"""
    if key:
        _BAD_KEYS.add(key)


def good_deepseek_keys():
    """返回**尚未被标记为坏**的候选 key。"""
    return [k for k in read_deepseek_keys() if k not in _BAD_KEYS]


def backend_status():
    """返回一行状态描述，给启动时打印。"""
    keys = read_deepseek_keys()
    if keys:
        srcs = []
        if os.environ.get("DEEPSEEK_API_KEY"):
            srcs.append("环境变量")
        if os.path.exists(os.path.join(HERE, "deepseek_key.txt")):
            srcs.append("deepseek_key.txt")
        if _key_from_workbuddy_models():
            srcs.append("models.json")
        return ("DeepSeek API（%d 个候选 key：%s，前缀 %s...）"
                % (len(keys), "/".join(srcs), keys[0][:8]))
    return ("WorkBuddy 云端（未检测到 DeepSeek key，"
            "如需切换请设置 DEEPSEEK_API_KEY）")


if __name__ == "__main__":
    import sys
    if "--write-key" in sys.argv:
        # 交互式写入 key 到文件
        print("请粘贴 DeepSeek API key（输入后回车，输入不回显属正常）：")
        try:
            import getpass
            k = getpass.getpass("key: ").strip()
        except Exception:
            k = input("key: ").strip()
        if k:
            with open(os.path.join(HERE, "deepseek_key.txt"), "w",
                      encoding="utf-8") as f:
                f.write(k + "\n")
            print("已写入 deepseek_key.txt")
        else:
            print("未写入（key 为空）")
    else:
        print("当前后端状态：", backend_status())
        for name, b in BACKENDS.items():
            print("  %-10s %s" % (name, b["endpoint"]))
            print("  %-10s 模型：%s" % ("", ", ".join(b["models"])))
