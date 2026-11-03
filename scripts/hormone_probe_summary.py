# -*- coding: utf-8 -*-
"""把 hormone_probe_results.json 汇总成可读对比表（评估用，不改状态）。"""
import json
import re
import sys

TONE_MARKS = {
    "warm": ["在意", "陪着", "收到", "一起", "我们", "轻快", "开心", "挺好"],
    "low": ["累", "烦", "紧绷", "绷着", "沉默", "不想", "提不起"],
    "calm": ["平静", "平稳", "安静", "稳"],
    "meta": ["没说完", "打转", "半句", "卡在"],
    "question_end": None,
}


def tone_tags(text):
    tags = []
    for t, kws in TONE_MARKS.items():
        if t == "question_end":
            continue
        if any(k in text for k in kws):
            tags.append(t)
    if text.rstrip()[-1:] in "？?":
        tags.append("question_end")
    return tags


def main(path="data/hormone_probe_results.json"):
    d = json.load(open(path, encoding="utf-8"))
    rows = d["rows"]
    print("=== 噪声地板（同状态×3）===")
    noise = [r for r in rows if r["tag"].startswith("NOISE")]
    for r in noise:
        print(f"  {r['tag']} len={r['len']} tags={tone_tags(r['reply'])}")
    if len(noise) >= 2:
        lens = [r["len"] for r in noise]
        print(f"  长度波动 min/max={min(lens)}/{max(lens)} "
              f"(波动±{round((max(lens)-min(lens))/2)}字 = 噪声尺度)")
    print("\n=== 每激素 高/低/基线 ===")
    for h in ["dopamine", "norepinephrine", "acetylcholine", "cortisol",
              "adrenaline", "serotonin", "oxytocin", "endorphin", "gaba",
              "glutamate"]:
        trio = {c: next((r for r in rows if r["tag"] == f"{h}_{c}"), None)
                for c in ("HIGH", "LOW", "BASE")}
        line = f"  {h:16s}"
        for c in ("HIGH", "LOW", "BASE"):
            r = trio[c]
            line += f" | {c}: len={r['len']:3d} {'/'.join(tone_tags(r['reply'])) or '-':20s}" if r else f" | {c}: 缺"
        print(line)
        for c in ("HIGH", "LOW"):
            r = trio[c]
            if r:
                chem = r.get("chem_in_prompt", "")
                m = re.search(r"(皮质醇|催产素|多巴胺|去甲肾上腺素|乙酰胆碱|肾上腺素|血清素|内啡肽|GABA|谷氨酸)=[0-9.]+", chem)
                print(f"      {c} prompt化学: {m.group(0) if m else chem[:40]}")
                print(f"      {c} 回答: {r['reply'][:80]}")
    print("\n=== 情境探针（高位）===")
    for r in rows:
        if "_HIGH_" in r["tag"] and r.get("probe") != "neutral":
            print(f"  {r['tag']}/{r['probe']}: len={r['len']} "
                  f"tags={tone_tags(r['reply'])}")
            print(f"      {r['reply'][:80]}")
    print("\n=== 主动窗口 ===")
    for w in d.get("windows", []):
        print(f"  {w['tag']}: {w['count']} 条")
        for t in w.get("texts", [])[:3]:
            print(f"      - {t[:60]}")
    print(f"\n恢复一致性: {d.get('restored')}")


if __name__ == "__main__":
    main(*sys.argv[1:2])
