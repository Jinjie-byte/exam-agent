# -*- coding: utf-8 -*-
"""抓云端模型的原始输出，用于设计清洗规则"""
import sys, os, base64, json, urllib.request
sys.path.insert(0, r"D:\生活\ccdd\exam-agent")
import exam_agent as E

img = os.path.join(r"D:\生活\ccdd\exam-agent\samples",
                   sys.argv[1] if len(sys.argv) > 1 else "q_verse.png")
png = open(img, "rb").read()

body = {
    "model": "glm-5.3-flash",
    "messages": [
        {"role": "system", "content": E.SYSTEM_PROMPT},
        {"role": "user", "content": [
            {"type": "text", "text": E.USER_PROMPT},
            {"type": "image_url", "image_url": {
                "url": "data:image/png;base64," + base64.b64encode(png).decode()}},
        ]},
    ],
    "stream": True,
}
req = urllib.request.Request(
    E.CLOUD_ENDPOINT + "/.cloud/llm/chat/completions",
    data=json.dumps(body).encode(),
    headers={"x-wb-webapp-access-key": E.CLOUD_PUB_KEY,
             "Content-Type": "application/json",
             "Accept": "text/event-stream"},
    method="POST")

parts = []
with urllib.request.urlopen(req, timeout=280) as resp:
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        p = line[5:].strip()
        if p == "[DONE]":
            break
        try:
            ch = json.loads(p)
        except Exception:
            continue
        c = (ch.get("choices") or [{}])[0].get("delta", {}).get("content")
        if c:
            parts.append(c)

raw_out = "".join(parts).strip()
print("=" * 62)
print("  原始输出")
print("=" * 62)
print(raw_out)
print("=" * 62)
print("  清洗后（extract_answer_text）")
print("=" * 62)
print(E.extract_answer_text(raw_out))
