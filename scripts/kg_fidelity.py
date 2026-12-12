# -*- coding: utf-8 -*-
"""kg_fidelity.py — 表达主题保真统计（KG Growth M6 M1，2026-11-21）。

对每一条被表达的记忆类 CI：配对「CI 原始念头文本」与「最终说出的话」
（行动_ 节点 basis 回溯），计算主题保真度（确定性词汇重叠，不要求逐字
复述——自然语言重写合法，认知主题漂移不合法）。

保真度 = 交付文本对 CI 念头的主题覆盖（CJK bigram 重叠 / 念头 bigrams，
念头中的「实体」词权重 ×3——实体丢失比虚词丢失严重）。
分档：≥0.30 忠实 | 0.10–0.30 部分漂移 | <0.10 主题丢失。

同时校验追溯链：行动_→CI→规律→见证经历（induction 类）。
只读。用法：python scripts/kg_fidelity.py [--json out.json]
"""
import argparse
import json
import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "FAS-Cognitive"))

from graph_model import KnowledgeGraph          # noqa: E402

_STOP = set("的了是在被将已把对为和与或及就也说称表示指出认宣通报需要可"
            "以会能要有没这那它他们我们你们自己一个什么怎么还不确定先记"
            "着会不会出现相关联系起来经历发现注意整理几天好幾段段都一起")


def _bigrams(s):
    s = re.sub(r"[^\w一-鿿]", "", str(s or ""))
    return [s[i:i + 2] for i in range(len(s) - 1)
            if not all(c in _STOP for c in s[i:i + 2])]


def _entities(s):
    return set(re.findall(r"「([^」]{1,20})」", str(s or "")))


def fidelity(ci_text, utterance):
    """主题保真度：utterance 对 ci_text 的主题覆盖（实体加权）。"""
    ci_grams = _bigrams(ci_text)
    if not ci_grams:
        return None
    ut_grams = set(_bigrams(utterance))
    hit = sum(1 for g in ci_grams if g in ut_grams)
    cov = hit / len(ci_grams)
    ents = _entities(ci_text)
    ent_hit = sum(1 for e in ents
                  if e in utterance or
                  any(b in utterance for b in _bigrams(e)))
    ent_cov = ent_hit / len(ents) if ents else 1.0
    return round(0.6 * cov + 0.4 * ent_cov, 3)


def band(score):
    if score is None:
        return "n/a"
    if score >= 0.30:
        return "忠实"
    if score >= 0.10:
        return "部分漂移"
    return "主题丢失"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", default=os.path.join(_ROOT, "data",
                                                    "runtime_graph.json"))
    ap.add_argument("--json", dest="json_out", default="")
    args = ap.parse_args()
    kg = KnowledgeGraph.load(args.graph)
    # 表达行动节点 → 其 basis 里的 CI
    rows = []
    for nid, n in kg.nodes.items():
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        if not str(nid).startswith("行动_"):
            continue
        if str(ea.get("action_type") or "") != "communicate":
            continue
        utt = str((ea.get("params") or {}).get("text") or "").strip()
        if not utt:
            continue
        for b in (ea.get("basis") or []):
            ci = kg.get_node(str(b))
            if ci is None:
                continue
            cea = ci.extra_attrs if isinstance(ci.extra_attrs, dict) else {}
            if cea.get("type") != "communication_intention":
                continue
            draft = str(cea.get("text") or "").strip()
            if not draft:
                continue
            f = fidelity(draft, utt)
            row = {
                "utterance": utt[:60],
                "ci": str(ci.id)[-14:],
                "origin": cea.get("digestion_type") or cea.get("kind") or "?",
                "fidelity": f, "band": band(f),
                "draft": draft[:60],
                "created": ea.get("created"),
            }
            if cea.get("digestion_type") == "induction":
                ab = kg.get_node(cea.get("source_act") or "")
                aba = (ab.extra_attrs if ab else {}) or {}
                row["trace_ok"] = bool(
                    ab is not None
                    and (aba.get("type") == "abstraction")
                    and (aba.get("evidence") or []))
                row["rule_status"] = aba.get("epistemic")
            rows.append(row)
            break                       # 一个行动配一条主 CI
    # 分谱系统计
    by_origin = {}
    for r in rows:
        o = r["origin"]
        by_origin.setdefault(o, []).append(r)
    print("== 表达主题保真（M6 M1）==")
    summary = {}
    for o, rs in by_origin.items():
        vals = [r["fidelity"] for r in rs if r["fidelity"] is not None]
        bands = {}
        for r in rs:
            bands[r["band"]] = bands.get(r["band"], 0) + 1
        summary[o] = {"n": len(rs),
                      "avg_fidelity": round(sum(vals) / len(vals), 3)
                      if vals else None,
                      "bands": bands}
        print(f"  {o}: n={len(rs)} 平均保真={summary[o]['avg_fidelity']} "
              f"分档={bands}")
    for r in rows[-8:]:
        trace = f" 追溯={'OK' if r.get('trace_ok') else '-'}" \
            if "trace_ok" in r else ""
        print(f"  [{r['band']}] {r['ci']} ({r['origin']}{trace}) "
              f"保真={r['fidelity']}")
        print(f"    念头: {r['draft']}")
        print(f"    说出口: {r['utterance']}")
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump({"summary": summary, "rows": rows}, f,
                      ensure_ascii=False, indent=1)
        print(f"[fidelity] 已写 {args.json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
