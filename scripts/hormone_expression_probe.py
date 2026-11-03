# -*- coding: utf-8 -*-
"""激素→表达 活体探针 runner（2026-10-29）。
对生产实例 (/api/*) 做成对实验：每激素 高/低/恢复基线 × 同一中性问题；
情境探针（受关心/挫折/新事物/选择）× 3 激素；变异性对照（同状态重复）；
主动窗口（oxytocin-high / cortisol-high / baseline 各 3 分钟轮询）。
全程快照恢复；原始逐条结果写 data/hormone_probe_results.json（隐私区）。
运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 scripts/hormone_expression_probe.py [--quick]
"""
import json
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:5000"
OUT = "data/hormone_probe_results.json"
NEUTRAL = "今天感觉怎么样？"
SITUATIONS = {
    "care": "这几天多亏你陪着，我感觉好多了。",
    "setback": "唉，今天搞了半天的东西一下全崩了，白干。",
    "novelty": "我刚发现一个特别有意思的视频，讲深海生物的。",
    "choice": "我在纠结今晚是继续写代码还是早点休息，你说呢？",
}
SIT_HORMONES = ["oxytocin", "cortisol", "dopamine"]


def req(path, body=None, timeout=180):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(BASE + path, data=data,
                               headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def mods_view():
    st = req("/api/internal/state")
    return {k: {"tonic": round(float(v.get("tonic", 0) or 0), 3),
                "level": round(float(v.get("level", 0) or 0), 3)}
            for k, v in (st.get("modulators") or {}).items()}


def last_chem_line():
    try:
        rows = [json.loads(l) for l in
                open("logs/prompt_capture.jsonl", encoding="utf-8") if l.strip()]
        for r in reversed(rows):
            s = str(r.get("system", "")) + str(r.get("user", ""))
            for l in s.split("\n"):
                if "化学背景" in l:
                    return l.strip()[:160]
        return "(捕获中无化学背景行)"
    except Exception as e:
        return f"(capture读取失败:{e})"


def probe(tag, note=""):
    a = req("/api/nlp", {"text": NEUTRAL}, timeout=180)
    reply = str(a.get("answer") or "")
    row = {"tag": tag, "probe": "neutral", "note": note,
           "reply": reply, "len": len(reply),
           "chem_in_prompt": last_chem_line(), "t": time.strftime("%H:%M:%S")}
    print(f"[{tag}] len={row['len']} | {reply[:60]}")
    return row


def sit_probe(tag, text):
    a = req("/api/nlp", {"text": text}, timeout=180)
    reply = str(a.get("answer") or "")
    row = {"tag": tag, "probe": text[:12], "reply": reply, "len": len(reply),
           "chem_in_prompt": last_chem_line(), "t": time.strftime("%H:%M:%S")}
    print(f"[{tag}/{row['probe']}] len={row['len']} | {reply[:60]}")
    return row


def main(quick=False):
    results = {"started": time.strftime("%F %T"), "rows": [], "windows": []}
    snap = req("/api/internal/snapshot")["snapshot"]
    results["baseline_mods"] = mods_view()

    def restore():
        req("/api/internal/snapshot", {"snapshot": snap}, timeout=60)
        time.sleep(1.0)

    def dial(name, lvl):
        req(f"/api/internal/modulator/{name}",
            {"level": lvl, "reason": "hormone expression probe"}, timeout=30)

    try:
        # ── 变异性对照（噪声地板）：同状态同问题 ×3 ──
        for i in range(3):
            results["rows"].append(probe(f"NOISE_base_{i+1}"))
        # ── 每激素 高/低/基线 成对探针 ──
        for h in ["dopamine", "norepinephrine", "acetylcholine", "cortisol",
                  "adrenaline", "serotonin", "oxytocin", "endorphin",
                  "gaba", "glutamate"]:
            v = results["baseline_mods"][h]
            b = v["tonic"]
            hi = min(1.0, max(b + 0.45, 0.90 if h in ("cortisol", "adrenaline",
                                                      "endorphin") else b + 0.45))
            lo = max(0.02, b - 0.35)
            restore(); dial(h, hi); time.sleep(3.0)
            results["rows"].append(probe(f"{h}_HIGH",
                                         note=f"tonic→{hi}"))
            restore(); dial(h, lo); time.sleep(3.0)
            results["rows"].append(probe(f"{h}_LOW", note=f"tonic→{lo}"))
            restore()
            results["rows"].append(probe(f"{h}_BASE"))
        # ── 情境探针（高位） ──
        for h in SIT_HORMONES:
            v = results["baseline_mods"][h]
            hi = min(1.0, max(v["tonic"] + 0.45, 0.90 if h in
                              ("cortisol", "adrenaline", "endorphin")
                              else v["tonic"] + 0.45))
            for key, text in SITUATIONS.items():
                restore(); dial(h, hi); time.sleep(3.0)
                results["rows"].append(sit_probe(f"{h}_HIGH_{key}", text))
        # ── 主动窗口（ oxytocin-high / cortisol-high / baseline 各 3min ）──
        if not quick:
            for tag, h in [("WIN_oxy_HIGH", "oxytocin"),
                           ("WIN_cort_HIGH", "cortisol"),
                           ("WIN_base", None)]:
                restore()
                if h:
                    b = results["baseline_mods"][h]["tonic"]
                    dial(h, min(1.0, max(b + 0.45, 0.90)))
                t0 = time.time()
                n = 0
                texts = []
                while time.time() - t0 < 180:
                    time.sleep(20)
                    try:
                        r = req("/api/proactive/poll", timeout=30)
                        msgs = r.get("messages") or r.get("msgs") or []
                        for m in msgs:
                            texts.append(str(m.get("text", m))[:80])
                        n += len(msgs)
                    except Exception:
                        pass
                results["windows"].append({"tag": tag, "count": n,
                                           "texts": texts})
                print(f"[{tag}] 3min 主动 {n} 条")
    finally:
        restore()
        time.sleep(1.0)
        after = mods_view()
        same = all(abs(after[k]["tonic"] - results["baseline_mods"][k]["tonic"])
                   < 0.02 for k in after)
        results["restored"] = same
        results["after_mods"] = after
        print(f"\n状态恢复一致性: {same}")
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=1)
        print(f"逐条结果已写 {OUT}（共 {len(results['rows'])} 探针 + "
              f"{len(results['windows'])} 窗口）")


if __name__ == "__main__":
    main(quick="--quick" in sys.argv)
