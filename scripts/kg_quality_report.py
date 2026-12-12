# -*- coding: utf-8 -*-
"""kg_quality_report.py — 知识质量评估（M3，2026-11-21 KG Growth M2）。

不以节点/边数量论学习效果——按任务书 M3 统计九项质量指标。无法自动
判断正确性的维度如实标 unknown，不人为制造准确率。

用法：python scripts/kg_quality_report.py [graph.json] [--out report.json]
"""
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "FAS-Cognitive"))

from graph_model import KnowledgeGraph          # noqa: E402
import knowledge_grow as KGR                    # noqa: E402


def report(kg):
    nodes, edges = kg.nodes, kg.edges
    grow_ents = [n for nid, n in nodes.items()
                 if n.graph_space == "semantic"
                 and (n.extra_attrs or {}).get("claim")
                 and not str(nid).startswith("事件_")]
    claim_edges = [e for e in edges
                   if (e.extra_attrs or {}).get("claim")]
    fact_edges = [e for e in edges if (e.extra_attrs or {}).get("fact")]
    grow_facts = [e for e in fact_edges if (e.extra_attrs or {}).get("claim")]
    events = [n for nid, n in nodes.items()
              if (n.extra_attrs or {}).get("type") == "world_event"]

    # 1 新实体有效率：参与至少一条事实/事件/别名结构（非孤立、非纯涉及悬挂）
    effective_ents = 0
    for n in grow_ents:
        nid = str(n.id)
        has_struct = any(
            (e.extra_attrs or {}).get("fact") or e.relation in ("别名", "同一")
            for e in kg.get_out_edges(nid) + kg.get_in_edges(nid))
        in_event = any(
            (kg.nodes.get(e.dst if e.src == nid else e.src) or
             type("", (), {"extra_attrs": {}})) and
            ((kg.nodes[e.dst if e.src == nid else e.src].extra_attrs or {})
             .get("type") == "world_event")
            for e in kg.get_out_edges(nid) + kg.get_in_edges(nid)
            if kg.get_node(e.dst if e.src == nid else e.src))
        if has_struct or in_event:
            effective_ents += 1
    # 2 实体重复率：未桥接的跨语言候选对，按信号强度分层
    #   （动作签名=强信号，语义邻居共享=弱信号；弱信号对大多不是重复，
    #    仅作待审清单）
    cand_pairs = KGR.candidate_alias_pairs(kg, max_pairs=400)
    strong_dups = [p for p in cand_pairs
                   if p[2] and str(p[2][0]).startswith("动作:")]
    # 3 事实边有效率：excerpt+evidence+method 齐备
    fact_ok = sum(1 for e in grow_facts
                  if (e.extra_attrs or {}).get("excerpt")
                  and (e.extra_attrs or {}).get("evidence")
                  and (e.extra_attrs or {}).get("method"))
    # 4 关系方向正确率：语义正确性无法自动判定 → 结构代理
    #   （规范化状态 + hub 违例 + 方向配置一致性）
    fallback_facts = sum(1 for e in grow_facts
                         if (e.extra_attrs or {}).get("relation_status"))
    direction_auto = "unknown（语义方向需人工/LLM 判定）"
    # 5 事件结构完整率：actor+action 必备；及物动作需 object
    evt_complete = sum(1 for n in events
                       if (n.extra_attrs or {}).get("actor")
                       and (n.extra_attrs or {}).get("action"))
    evt_with_obj = sum(1 for n in events if (n.extra_attrs or {}).get("object"))
    # 6 来源可追溯率：可追溯单元 = 事实边（evidence/url）+ 事件节点
    #   （sources/urls）。参与边等结构边不计（它们的出处由所挂事件承载）。
    trace_units = [(e, e.extra_attrs or {}) for e in grow_facts] + \
                  [(n, n.extra_attrs or {}) for n in events]
    traceable = sum(1 for _x, xa in trace_units
                    if xa.get("url") or xa.get("evidence")
                    or xa.get("sources") or xa.get("urls"))
    # 7 未验证主张比例
    unverified = sum(1 for e in claim_edges
                     if not (e.extra_attrs or {}).get("verified"))
    # 8 冲突事实数量（belief_revision / _CONFLICT 标记）
    conflicts = sum(1 for e in fact_edges
                    if (e.extra_attrs or {}).get("conflict"))
    # 9 跨经历复用率：独立来源 ≥2 的生长实体
    reused = sum(1 for n in grow_ents
                 if len({str(s)[:40] for s in
                         ((n.extra_attrs or {}).get("srcs") or [])
                         + ((n.extra_attrs or {}).get("sources") or [])}) >= 2)
    # 事件证据保留（M2 归并后代表节点 sources 数）
    evt_multi_src = sum(1 for n in events
                        if len((n.extra_attrs or {}).get("sources") or []) >= 2)
    # 归纳知识（M3/M4）：状态分布与置信
    abstractions = [n for nid, n in nodes.items()
                    if (n.extra_attrs or {}).get("type") == "abstraction"]
    ab_status = {}
    for n in abstractions:
        st = str((n.extra_attrs or {}).get("epistemic") or "hypothesis")
        ab_status[st] = ab_status.get(st, 0) + 1
    ab_temporal = sum(1 for n in events
                      if (n.extra_attrs or {}).get("event_time"))

    return {
        "graph": {"nodes": len(nodes), "edges": len(edges)},
        "grow_entities": len(grow_ents),
        "new_entity_effective": {
            "value": effective_ents, "total": len(grow_ents),
            "rate": round(effective_ents / max(1, len(grow_ents)), 3)},
        "entity_duplicate_candidates": {
            "strong": len(strong_dups),
            "weak": len(cand_pairs) - len(strong_dups),
            "strong_pairs": ["%s<=>%s" % (a, b) for a, b, _ in strong_dups[:8]],
            "note": "强=同动作事件签名对（待 LLM/人工判定）；弱=仅共享邻居"},
        "event_duplicates": {"marked": sum(
            1 for nid, n in nodes.items()
            if (n.extra_attrs or {}).get("same_event_as"))},
        "fact_edge_valid": {
            "value": fact_ok, "total": len(grow_facts),
            "rate": round(fact_ok / max(1, len(grow_facts)), 3)},
        "relation_direction": {
            "auto": direction_auto,
            "fallback_relations": fallback_facts,
            "note": "fallback=词表外谓词（保留原词待审计）"},
        "event_structure_complete": {
            "value": evt_complete, "total": len(events),
            "rate": round(evt_complete / max(1, len(events)), 3),
            "with_object": evt_with_obj,
            "multi_source": evt_multi_src},
        "source_traceable": {
            "value": traceable, "total": len(trace_units),
            "rate": round(traceable / max(1, len(trace_units)), 3)},
        "unverified_claims": {
            "value": unverified, "total": len(claim_edges),
            "rate": round(unverified / max(1, len(claim_edges)), 3),
            "note": "按设计应=1.0（生长管线从不写已核实）"},
        "conflict_facts": conflicts,
        "cross_experience_reuse": {
            "value": reused, "total": len(grow_ents),
            "rate": round(reused / max(1, len(grow_ents)), 3)},
        "abstractions": {
            "total": len(abstractions), "by_status": ab_status,
            "with_counter": sum(1 for n in abstractions
                                if (n.extra_attrs or {})
                                .get("counter_evidence")),
            "avg_confidence": round(sum(float(n.confidence) for n
                                        in abstractions)
                                    / max(1, len(abstractions)), 3)},
        "event_temporal": {
            "with_event_time": ab_temporal, "total": len(events),
            "rate": round(ab_temporal / max(1, len(events)), 3)},
    }


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        _ROOT, "data", "runtime_graph.json")
    kg = KnowledgeGraph.load(path)
    r = report(kg)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    out = ""
    if "--out" in sys.argv:
        out = sys.argv[sys.argv.index("--out") + 1]
        with open(out, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
        print(f"[quality] 已写 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
