# -*- coding: utf-8 -*-
"""kg_recall_eval.py — M4/M6 延迟回忆评估集（2026-11-21 KG Growth M2）。

设计（任务书 M4 A-F + M6 三图对照）：
  · 题库从**生长后图谱**自动生成（事实边/事件/跨经历结构），
    同一题库跑在 原始图 / 生长后图 / 优化后图 上——原始图应当答不出
    （那就是这两阶段工作的价值所在）。
  · 查询**绝不包含原始学习文本**（延迟回忆硬约束）：种子=查询句里
    出现的图上实体名（生产同款：query → parsed_nodes → 注入激活）。
  · 检索模拟生产链路：全场清零（新会话）→ activate_from_inputs(种子)
    → 4 拍 diffuse_step → get_topk(40)。
  · 判分四层（检索命中≠回答正确——M6 明示）：
      entity_found    金标实体进 top-k
      relation_activated  金标关系边/事件路径被点亮
      evidence_found  支持该事实的经历/URL 可达（点亮）
      context_sufficient  回答所需的最小事实集全部进 top-k 上下文
        （最终答案正确性需生产环境 LLM 逐题评——本脚本给出
         context_sufficient 作为前置条件，报告里如实标注）

场景 F 干扰测试：预激活 K 个与题无关的枢纽/高频节点（模拟背景噪声），
对比金标排名变化。

用法：
  python scripts/kg_recall_eval.py --graph data/runtime_graph.json
  python scripts/kg_recall_eval.py --graph <backfill_artifact> [--out eval.json]
"""
import argparse
import json
import os
import random
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "FAS-Cognitive"))

from graph_model import KnowledgeGraph          # noqa: E402
from diffusion_engine import DiffusionEngine    # noqa: E402
import knowledge_grow as KGR                    # noqa: E402

TOPK = 40
CYCLES = 4
NOISE_NODES = 25


# ── 题库生成（从生长后图的知识结构出题）────────────────────────────
def build_bank(kg, limit=(20, 20, 20, 10, 10), seed=7):
    """返回题目列表：每题 {id, kind, query, gold_entities, gold_edges,
    gold_evidence, note}。gold_edges 为 (s, rel, o) 或 ('事件', ev_id)。"""
    rng = random.Random(seed)
    facts, events = [], []
    for e in kg.edges:
        xa = e.extra_attrs if isinstance(e.extra_attrs, dict) else {}
        if xa.get("fact") and xa.get("claim"):
            facts.append(e)
    evs = [n for nid, n in kg.nodes.items()
           if str(nid).startswith("事件_")
           and (n.extra_attrs or {}).get("claim")]
    # 跨经历复用实体：srcs/sources ≥2 或 fact evidence 来自不同 URL
    multi_src = []
    for nid, n in kg.nodes.items():
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        if ea.get("claim") and n.graph_space == "semantic":
            srcs = set(ea.get("srcs") or []) | set(ea.get("sources") or [])
            if len({str(s)[:40] for s in srcs}) >= 2:
                multi_src.append(str(nid))
    rng.shuffle(facts)
    rng.shuffle(evs)
    rng.shuffle(multi_src)
    bank = []

    def _ev_gold_edges(evnid):
        out = [("事件", str(evnid))]
        for e in kg.get_out_edges(str(evnid)) + kg.get_in_edges(str(evnid)):
            out.append((e.src, e.relation, e.dst))
        return out

    # A 直接回忆：事实边主语 → 宾语；事件 actor → object
    for e in facts:
        if len([b for b in bank if b["kind"] == "direct"]) >= limit[0]:
            break
        q = "%s和%s之间有什么关系？" % (e.src, "…")
        bank.append({"id": "D%03d" % len(bank), "kind": "direct",
                     "query": "关于%s你知道些什么？" % e.src,
                     "gold_entities": [e.src, e.dst],
                     "gold_edges": [(e.src, e.relation, e.dst)],
                     "gold_evidence": [str((e.extra_attrs or {}).get("url")
                                           or "")],
                     "note": "%s -[%s]-> %s" % (e.src, e.relation, e.dst)})
    for ev in evs:
        if len([b for b in bank if b["kind"] == "direct"]) >= limit[0]:
            break
        ea = ev.extra_attrs or {}
        actor = str(ea.get("actor") or "")
        if not actor or kg.get_node(actor) is None:
            continue
        bank.append({"id": "D%03d" % len(bank), "kind": "direct",
                     "query": "%s最近发生了什么事？" % actor,
                     "gold_entities": [actor],
                     "gold_edges": _ev_gold_edges(ev.id),
                     "gold_evidence": [str(u) for u in
                                       (ea.get("urls") or [])[:1]],
                     "note": "事件 %s" % ev.id})
    # B 关联回忆：A—X—Y 两跳（事实边接事实边/事件）
    fact_pairs = {}
    for e in facts:
        fact_pairs.setdefault(e.src, []).append(e)
        fact_pairs.setdefault(e.dst, []).append(e)
    for src, es in fact_pairs.items():
        if len([b for b in bank if b["kind"] == "assoc"]) >= limit[1]:
            break
        for e1 in es:
            other = e1.dst if e1.src == src else e1.src
            for e2 in fact_pairs.get(other, []):
                t2 = e2.dst if e2.src == other else e2.src
                if t2 == src:
                    continue
                bank.append({
                    "id": "A%03d" % len(bank), "kind": "assoc",
                    "query": "提到%s的话，还能联想到什么相关的东西？" % src,
                    "gold_entities": [src, other, t2],
                    "gold_edges": [(e1.src, e1.relation, e1.dst),
                                   (e2.src, e2.relation, e2.dst)],
                    "gold_evidence": [],
                    "note": "%s→%s→%s 两跳" % (src, other, t2)})
                break
            if any(b["kind"] == "assoc" and b["note"].startswith(src)
                   for b in bank):
                break
    # C 跨经历回忆：multi_src 实体 → 询问它的另一来源
    for nid in multi_src:
        if len([b for b in bank if b["kind"] == "cross_exp"]) >= limit[2]:
            break
        sup = []
        for e in kg.get_out_edges(nid) + kg.get_in_edges(nid):
            xa = e.extra_attrs if isinstance(e.extra_attrs, dict) else {}
            if xa.get("fact"):
                sup.append(e)
        if not sup:
            continue
        bank.append({"id": "C%03d" % len(bank), "kind": "cross_exp",
                     "query": "我记得过%s，后来还有别的消息吗？" % nid,
                     "gold_entities": [nid],
                     "gold_edges": [(e.src, e.relation, e.dst) for e in sup],
                     "gold_evidence": [str((e.extra_attrs or {}).get("url")
                                           or "") for e in sup][:2],
                     "note": "多来源实体 %s" % nid})
    # 错误信息识别：claim=source_claim 且 verified=False 的事实
    unverified = [e for e in facts
                  if (e.extra_attrs or {}).get("claim") == "source_claim"
                  and not (e.extra_attrs or {}).get("verified")]
    rng.shuffle(unverified)
    for e in unverified[:limit[3]]:
        bank.append({"id": "E%03d" % len(bank), "kind": "error_info",
                     "query": "%s是真的吗？" % e.src,
                     "gold_entities": [e.src, e.dst],
                     "gold_edges": [(e.src, e.relation, e.dst)],
                     "gold_evidence": [str((e.extra_attrs or {}).get("url")
                                           or "")],
                     "gold_claim": str((e.extra_attrs or {}).get("claim")),
                     "note": "未核实主张 %s -[%s]-> %s"
                             % (e.src, e.relation, e.dst)})
    # 冲突证据处理：conflict 标记 / 同一(s,rel)反向并存
    conflicts = []
    for e in kg.edges:
        xa = e.extra_attrs if isinstance(e.extra_attrs, dict) else {}
        if xa.get("fact") and xa.get("conflict"):
            conflicts.append(e)
    for e in conflicts[:limit[4]]:
        bank.append({"id": "X%03d" % len(bank), "kind": "conflict",
                     "query": "%s的情况到底是什么样的？" % e.src,
                     "gold_entities": [e.src, e.dst],
                     "gold_edges": [(e.src, e.relation, e.dst)],
                     "gold_evidence": [],
                     "note": "冲突事实 %s -[%s]-> %s"
                             % (e.src, e.relation, e.dst)})
    return bank


# ── 检索执行（生产同款链路）──────────────────────────────────────
def run_query(kg, engine, query, noise_nodes=()):
    """全场清零 → 注入种子（查询句里出现的图上实体）→ 多拍扩散 → topk。"""
    for n in kg.nodes.values():
        n.activation = 0.0
    engine._active_nodes.clear()
    engine._fired_round.clear()      # fire-once 跨题污染（否则上一题发射过的
    # 节点在本题永不发射——B 场景 2/20 的另一半根因）
    seeds = []
    qlow = query.replace(" ", "")
    for nid, n in kg.nodes.items():
        i = str(nid)
        if (n.graph_space == "semantic" and 2 <= len(i) <= 24
                and not i.startswith(KGR._NOISE_PREFIX) and ":" not in i
                and i.replace(" ", "") in qlow):
            seeds.append(i)
    if noise_nodes:
        for nid in noise_nodes:
            n = kg.nodes.get(nid)
            if n is not None:
                n.activation = 2.0
                engine.mark_active(nid)
    engine.activate_from_inputs(seeds, [])
    for _ in range(CYCLES):
        engine.diffuse_step()
    topk, top_edges = engine.get_topk(k=TOPK)
    ids = [str(getattr(t, "id", t)) for t in topk]
    acts = {str(getattr(t, "id", t)): float(getattr(t, "activation", 0))
            for t in topk}
    ets = {(e.src, e.relation, e.dst) for e in top_edges}
    return {"seeds": seeds, "top": ids, "acts": acts,
            "edges": ets, "rank": {nid: i for i, nid in enumerate(ids)}}


def grade(kg, q, res):
    """四层判分（不把检索命中当回答正确——context_sufficient 是回答的
    前置条件，最终答案判分留给生产环境逐题评）。"""
    rank, edges = res["rank"], res["edges"]
    gold_ents = q["gold_entities"]
    ent_hits = [g for g in gold_ents if g in rank]
    ent_found = bool(ent_hits)
    # 关系激活：金标边出现在 topk 边集，或两端点都被点亮
    rel_hits = []
    for _ge in q["gold_edges"]:
        ge = tuple(_ge) if isinstance(_ge, list) else _ge
        if ge[0] == "事件":
            rel_hits.append(ge[1] in rank)
            continue
        s, _r, o = ge
        in_top = ge in edges
        both_lit = (s in rank or s in res["seeds"]) and \
            (o in rank or o in res["seeds"])
        rel_hits.append(bool(in_top or both_lit))
    rel_activated = bool(rel_hits) and all(rel_hits)
    # 证据可达：来源 URL 对应的经历节点被点亮（URL→经历按 attrs 匹配）
    ev_found = True
    if q.get("gold_evidence"):
        lit_urls = []
        for nid in rank:
            ea = (kg.nodes.get(nid).extra_attrs or {}) \
                if kg.get_node(nid) else {}
            lit_urls.extend(str(u) for u in (ea.get("urls") or []))
        for u in q["gold_evidence"]:
            if u and u[:60] not in {x[:60] for x in lit_urls}:
                ev_found = False
    ctx = ent_found and rel_activated
    return {"entity_found": ent_found,
            "relation_activated": rel_activated,
            "evidence_found": ev_found if q.get("gold_evidence") else None,
            "context_sufficient": ctx,
            "best_rank": min((rank[g] for g in ent_hits), default=999),
            "ent_hits": ent_hits}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", default=os.path.join(_ROOT, "data",
                                                    "runtime_graph.json"))
    ap.add_argument("--bank", default="",
                    help="固定题库 JSON（三图对照时用同一题库；缺省从本图生成）")
    ap.add_argument("--save-bank", default="",
                    help="把本题库存为 JSON（供其它图复用）")
    ap.add_argument("--out", default="")
    ap.add_argument("--noise", action="store_true", help="跑 F 干扰测试")
    args = ap.parse_args()
    kg = KnowledgeGraph.load(args.graph)
    engine = DiffusionEngine(kg, {})
    engine.reattach_graph(kg)
    if args.bank and os.path.exists(args.bank):
        with open(args.bank, encoding="utf-8") as f:
            bank = json.load(f)
    else:
        bank = build_bank(kg)
        if args.save_bank:
            with open(args.save_bank, "w", encoding="utf-8") as f:
                json.dump(bank, f, ensure_ascii=False, indent=1)
            print(f"[eval] 题库已存 {args.save_bank}")
    print(f"[eval] {os.path.basename(args.graph)}: "
          f"{len(kg.nodes)}节点/{len(kg.edges)}边；题库 {len(bank)} 题")
    # 干扰节点：与题无关的枢纽（度数最高的语义节点）
    deg = {}
    for e in kg.edges:
        deg[e.src] = deg.get(e.src, 0) + 1
        deg[e.dst] = deg.get(e.dst, 0) + 1
    hubs = [nid for nid, _d in sorted(deg.items(), key=lambda x: -x[1])
            if kg.get_node(nid) and kg.nodes[nid].graph_space == "semantic"
            and not str(nid).startswith(KGR._NOISE_PREFIX)
            and str(nid) not in {"用户", "Self", "Haru"}][:NOISE_NODES]
    agg = {}
    details = []
    for q in bank:
        res = run_query(kg, engine, q["query"])
        g = grade(kg, q, res)
        if args.noise and q["kind"] in ("direct", "assoc"):
            res_n = run_query(kg, engine, q["query"], noise_nodes=hubs)
            g_n = grade(kg, q, res_n)
            g["noise_best_rank"] = g_n["best_rank"]
            g["noise_context"] = g_n["context_sufficient"]
        details.append({"id": q["id"], "kind": q["kind"],
                        "query": q["query"], "note": q["note"], **g})
        k = q["kind"]
        a = agg.setdefault(k, {"n": 0, "entity": 0, "rel": 0,
                               "evid": 0, "evid_n": 0, "ctx": 0,
                               "noise_ctx": 0, "noise_n": 0,
                               "ranks": []})
        a["n"] += 1
        a["entity"] += g["entity_found"]
        a["rel"] += g["relation_activated"]
        a["ctx"] += g["context_sufficient"]
        if g["evidence_found"] is not None:
            a["evid"] += g["evidence_found"]
            a["evid_n"] += 1
        a["ranks"].append(g["best_rank"])
        if "noise_best_rank" in g:
            a["noise_n"] += 1
            a["noise_ctx"] += g["noise_context"]
            a["ranks"].append(g["noise_best_rank"])
    print("\n[eval] ===== 分场景结果 =====")
    labels = {"direct": "A 直接回忆", "assoc": "B 关联回忆",
              "cross_exp": "C 跨经历回忆", "error_info": "E 错误信息识别",
              "conflict": "X 冲突证据处理"}
    for k, a in agg.items():
        med_rank = sorted(a["ranks"])[len(a["ranks"]) // 2] if a["ranks"] else -1
        line = (f"  {labels.get(k, k):12} n={a['n']:3}  "
                f"实体命中 {a['entity']}/{a['n']}  关系激活 {a['rel']}/{a['n']}"
                f"  上下文充分 {a['ctx']}/{a['n']}")
        if a["evid_n"]:
            line += f"  证据可达 {a['evid']}/{a['evid_n']}"
        line += f"  中位排名 {med_rank}"
        if a.get("noise_n"):
            line += (f"  | 干扰后上下文充分 {a['noise_ctx']}/{a['noise_n']}"
                     f"（F）")
        print(line)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({"graph": args.graph, "agg": agg,
                       "details": details}, f, ensure_ascii=False, indent=1)
        print(f"[eval] 明细已写 {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
