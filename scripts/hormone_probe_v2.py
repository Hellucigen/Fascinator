# -*- coding: utf-8 -*-
"""修正版压缩探针（2026-10-29）：轮换问句 + 高位=过载点 + 逐探针状态读数。
对比 4 激素（cortisol/dopamine/oxytocin/serotonin）× 高/低/基线。
结果写 data/hormone_probe_v2.json。运行后由 hormone_probe_summary 风格评估。
"""
import json
import time
import urllib.request

BASE = "http://127.0.0.1:5000"
OUT = "data/hormone_probe_v2.json"
QUESTIONS = [
    "今天感觉怎么样？",
    "你这会儿状态如何？",
    "现在感觉还好吗？",
    "今天过得怎么样？",
    "最近心里是什么感觉？",
    "这会儿怎么样？",
    "今天感觉还行吗？",
    "说说你现在的心情？",
    "此刻感觉如何？",
    "今天累不累？",
    "现在心里踏实吗？",
    "今天精神头怎么样？",
]
HORMONES = ["cortisol", "dopamine", "oxytocin", "serotonin"]


def req(path, body=None, timeout=180):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(BASE + path, data=data,
                               headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def state():
    st = req("/api/internal/state")
    return {k: {"tonic": round(float(v.get("tonic", 0) or 0), 3),
                "level": round(float(v.get("level", 0) or 0), 3)}
            for k, v in (st.get("modulators") or {}).items()}


def main():
    snap = req("/api/internal/snapshot")["snapshot"]
    rows = []
    qn = [0]

    def restore():
        req("/api/internal/snapshot", {"snapshot": snap}, timeout=60)
        time.sleep(1.0)

    def dial(name, lvl):
        req(f"/api/internal/modulator/{name}",
            {"level": lvl, "reason": "probe v2"}, timeout=30)

    def probe(tag):
        q = QUESTIONS[qn[0] % len(QUESTIONS)]
        qn[0] += 1
        a = req("/api/nlp", {"text": q}, timeout=180)
        reply = str(a.get("answer") or "")
        row = {"tag": tag, "q": q, "reply": reply, "len": len(reply),
               "state_at_probe": state(),
               "t": time.strftime("%H:%M:%S")}
        print(f"[{tag}] q={q[:12]} len={row['len']} | {reply[:66]}")
        rows.append(row)
        return row

    try:
        for h in HORMONES:
            b = float(snap["modulators"][h].get("tonic", 0.5))
            over = float(req("/api/internal/state")["modulators"][h]
                         .get("overload", 1.0))
            hi = min(over, 1.0)                    # 设计峰值：过载点
            lo = max(0.02, b - 0.35)
            restore(); dial(h, hi); time.sleep(3.0)
            probe(f"{h}_HIGH@over({hi})")
            restore(); dial(h, lo); time.sleep(3.0)
            probe(f"{h}_LOW({lo})")
            restore(); probe(f"{h}_BASE")
    finally:
        restore()
        time.sleep(1.0)
        after = state()
        same = all(abs(after[k]["tonic"] - float(snap["modulators"][k]
                                            .get("tonic", 0))) < 0.03
                   for k in after)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump({"rows": rows, "restored": same}, f,
                      ensure_ascii=False, indent=1)
        print(f"\n恢复一致性: {same}；已写 {OUT}（{len(rows)} 条）")


if __name__ == "__main__":
    main()
