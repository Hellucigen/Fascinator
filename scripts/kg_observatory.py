# -*- coding: utf-8 -*-
"""kg_observatory.py — 生产认知观察仪表（KG Growth M5，2026-11-21）。

链路：经历 → 知识归纳 → 证据变化 → Thought Fermentation → 念头发展
→ 自主表达。本工具读取**真实生产数据**（图 + 演化日志 + 运行日志），
输出这条链路的生命周期统计——只读，绝不写入。

用法：
  python scripts/kg_observatory.py                  # 全量报告
  python scripts/kg_observatory.py --since 2026-11-22
  python scripts/kg_observatory.py --json out.json
"""
import argparse
import json
import os
import re
import sys
import time
from collections import Counter

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "FAS-Cognitive"))

from graph_model import KnowledgeGraph          # noqa: E402


def _fmt_ts(ts):
    try:
        return time.strftime("%m-%d %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError):
        return "?"


def report(kg, log_lines=(), since=""):
    out = {"generated": _fmt_ts(time.time())}
    # ── 1. 归纳规律 ──
    abs_list = []
    for nid, n in kg.nodes.items():
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        if ea.get("type") == "abstraction":
            ferm = ea.get("ferm") or {}
            abs_list.append({
                "id": str(nid)[-10:], "status": ea.get("epistemic"),
                "conf": round(float(n.confidence), 2),
                "independent_sources": ea.get("independent_sources"),
                "evidence": len(ea.get("evidence") or []),
                "counter": len(ea.get("counter_evidence") or []),
                "updated": _fmt_ts(ea.get("updated")),
                "statement": str(ea.get("statement") or "")[:50],
                "upgrades": len(ea.get("statement_history") or []),
            })
    out["abstractions"] = abs_list
    # ── 2. induction CI 生命周期 ──
    cis = []
    st_counter = Counter()
    tf_state = Counter()
    for nid, n in kg.nodes.items():
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        if ea.get("digestion_type") == "induction":
            ferm = ea.get("ferm") or {}
            st = str(ea.get("status") or "?")
            st_counter[st] += 1
            tf_state[str(ferm.get("state") or "?")] += 1
            _deltas = ferm.get("deltas")
            _deltas_n = len(_deltas) if isinstance(_deltas, (list, tuple)) \
                else int(_deltas or 0)
            cis.append({
                "id": str(nid)[-10:],
                "status": st, "tf_state": ferm.get("state"),
                "deltas": _deltas_n,
                "score": ferm.get("score"),
                "hold_until": _fmt_ts(ferm.get("hold_until")),
                "born": _fmt_ts(ea.get("born_ts")),
                "boot_grace": bool(ferm.get("boot_grace_ts")),
                "text": str(ea.get("text") or "")[:44],
            })
    out["induction_cis"] = cis
    out["ci_status_counts"] = dict(st_counter)
    out["ci_tf_states"] = dict(tf_state)
    # ── 3. 运行日志中的表达闸门记录 ──
    gate = Counter()
    expr_samples = []
    for line in log_lines:
        if "主动表达" in line or "express_eval" in line or \
                "express/" in line or "意图丢弃" in line:
            if since and since not in line:
                continue
            for key, pat in (("放行", r"表达产出|express\w*[(_ ]verdict..express"
                              r"|deliver"),
                             ("duplicate_recent", r"duplicate_recent"),
                             ("冷却", r"冷却|cooldown"),
                             ("抑制", r"抑制|suppress"),
                             ("defer", r"defer"),
                             ("丢弃", r"意图丢弃|discard")):
                if re.search(pat, line):
                    gate[key] += 1
            if ("verdict" in line and "express" in line) or "表达产出" in line:
                expr_samples.append(line.strip()[:220])
    out["expression_gate"] = dict(gate)
    out["expression_samples"] = expr_samples[:6]
    # ── 4. 证据变化（演化日志计数——由 kg.save 侧 graph_evolution_log 记录）─
    out["notes"] = [
        "规律 evidence/updated 由 reinforce 批次推进； ferments 由 "
        "induction_batch 触发。",
        "CI 的 ferm.deltas 非空 = 发酵器确认了真实知识邻域变化（非重复激活）。",
        "boot_grace=True 的 CI 诞生于离线期，等待时钟已按本次启动重置。",
    ]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", default=os.path.join(_ROOT, "data",
                                                    "runtime_graph.json"))
    ap.add_argument("--log", default=os.path.join(_ROOT, "logs",
                                                  "runtime.log"))
    ap.add_argument("--since", default="", help="只统计日志中含此日期串的行")
    ap.add_argument("--json", dest="json_out", default="")
    args = ap.parse_args()
    kg = KnowledgeGraph.load(args.graph)
    log_lines = []
    if os.path.exists(args.log):
        with open(args.log, encoding="utf-8", errors="replace") as f:
            log_lines = f.readlines()[-20000:]
    r = report(kg, log_lines, since=args.since)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
        print(f"[observatory] 已写 {args.json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
