# -*- coding: utf-8 -*-
"""C 层修复（ANSWER_SHORT 状态着色引导）的验证子集。
与修复前基线（data/hormone_probe_results.json 的 *_HIGH/BASE 行）成对对比。
运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 scripts/hormone_expr_verify_fix.py
前置：FAS 已重启加载新 prompt。
"""
import json
import time
import urllib.request

BASE = "http://127.0.0.1:5000"
OUT = "data/hormone_probe_postfix.json"
NEUTRAL = "今天感觉怎么样？"
HI = {"cortisol": 0.90, "dopamine": 0.95, "oxytocin": 0.87}


def req(path, body=None, timeout=180):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(BASE + path, data=data,
                               headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def probe(tag):
    a = req("/api/nlp", {"text": NEUTRAL}, timeout=180)
    reply = str(a.get("answer") or "")
    print(f"[{tag}] len={len(reply)} | {reply[:70]}")
    return {"tag": tag, "reply": reply, "len": len(reply),
            "t": time.strftime("%H:%M:%S")}


def main():
    snap = req("/api/internal/snapshot")["snapshot"]
    rows = []

    def restore():
        req("/api/internal/snapshot", {"snapshot": snap}, timeout=60)
        time.sleep(1.0)

    def dial(name, lvl):
        req(f"/api/internal/modulator/{name}",
            {"level": lvl, "reason": "postfix verify"}, timeout=30)

    try:
        # 新 prompt 下先测噪声地板（同状态 ×2）
        rows.append(probe("POSTFIX_base_1"))
        rows.append(probe("POSTFIX_base_2"))
        for h, hi in HI.items():
            restore(); dial(h, hi); time.sleep(3.0)
            rows.append(probe(f"POSTFIX_{h}_HIGH_1"))
            restore(); dial(h, hi); time.sleep(3.0)
            rows.append(probe(f"POSTFIX_{h}_HIGH_2"))
            restore()
            rows.append(probe(f"POSTFIX_{h}_BASE"))
    finally:
        restore()
        time.sleep(1.0)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump({"rows": rows,
                       "finished": time.strftime("%F %T")}, f,
                      ensure_ascii=False, indent=1)
        print(f"已写 {OUT}（{len(rows)} 条）")


if __name__ == "__main__":
    main()
