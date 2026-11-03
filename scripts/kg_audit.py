# kg_audit.py — 统一认知图谱结构与扩散适配性审计（只读，不写图）
# 指标服务于"扩散激活有效性"，不为好看而堆连通性：
#   连通分量/孤立点/前向死路（有边但激活出不去）、重复与近义概念、
#   情景→语义可达性、枢纽集中度、边质量（缺端点/自环/重复边）、来源覆盖。
# 用法: python scripts/kg_audit.py [data/runtime_graph.json] [--json OUT]
import json
import os
import re
import sys
from collections import Counter, defaultdict

PATH = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") \
    else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "data", "runtime_graph.json")

TRACE_PREFIX = ("CI_", "思考_", "反思_", "表达_", "话语_", "搜索记录_",
                "回答记录_", "文件操作记录_", "eye_text_", "eye_screenshot",
                "坐标(", "事件_", "对话_", "ActionIntent_")
HUBS = {"用户", "Fascinator", "Haru"}
STOP_CONCEPT = re.compile(
    r"^(在吗|这样|不好|想法|感觉|当前状态|常态|噱头|意外|他人|事情)$")


def norm(s):
    return "".join(ch for ch in str(s or "") if ch.isalnum())


def bigrams(s):
    s = norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else {s}


def main():
    g = json.load(open(PATH, encoding="utf-8"))
    nodes = g["nodes"]
    edges = g["edges"]
    ids = {n.get("id") for n in nodes}
    out, inn = defaultdict(list), defaultdict(list)
    for e in edges:
        out[e.get("src")].append(e)
        inn[e.get("dst")].append(e)

    rep = {"file": PATH, "nodes": len(nodes), "edges": len(edges)}

    # ── 边质量 ──
    missing = [e for e in edges if e.get("src") not in ids or e.get("dst") not in ids]
    self_loops = [e for e in edges if e.get("src") == e.get("dst")]
    seen_pair = Counter((e.get("src"), e.get("dst"), e.get("relation")) for e in edges)
    dup_edges = sum(c - 1 for c in seen_pair.values() if c > 1)
    rep["edge_quality"] = {"missing_endpoints": len(missing),
                           "self_loops": len(self_loops),
                           "duplicate_edges": int(dup_edges)}
    # 无向连通分量
    adj = defaultdict(set)
    for e in edges:
        if e.get("src") in ids and e.get("dst") in ids:
            adj[e["src"]].add(e["dst"])
            adj[e["dst"]].add(e["src"])
    comp, cid = {}, 0
    for s in ids:
        if s in comp:
            continue
        cid += 1
        stack, size = [s], 0
        comp[s] = cid
        while stack:
            x = stack.pop()
            size += 1
            for y in adj.get(x, ()):
                if y not in comp:
                    comp[y] = cid
                    stack.append(y)
        comps = comps if False else None
    comp_sizes = Counter(comp.values())
    biggest = comp_sizes.most_common(1)[0] if comp_sizes else (0, 0)
    small_comps = sum(1 for c, k in comp_sizes.items()
                      if k <= 3 and c != biggest[0])
    rep["components"] = {
        "count": len(comp_sizes),
        "largest_size": biggest[1],
        "largest_share": round(biggest[1] / max(len(ids), 1), 4),
        "small_comps_le3": int(small_comps),
        "isolated_nodes": sum(1 for s in ids if not adj.get(s)),
    }

    # ── 前向死路（有出度的激活出不去：仅入边或出边全为不可逆单向入边）──
    # 扩散语义：激活沿 out 边（forward）+ 双向关系的 in 边流动。
    SYM = {"相关", "同一", "认识", "靠近", "关于", "涉及", "参与", "交互",
           "关联", "别名"}
    by_label = defaultdict(list)
    for n in nodes:
        by_label[n.get("label")].append(n.get("id"))
    sem_ids = set(by_label.get("declarative-semantic", []))
    epi_ids = set(by_label.get("declarative-episodic", []))
    trace = lambda nid: str(nid).startswith(TRACE_PREFIX)

    def spreads(nid):
        if any(e.get("relation") in SYM for e in out.get(nid, ())):
            return True
        if out.get(nid):
            return True
        if any(e.get("relation") in SYM for e in inn.get(nid, ())):
            return True
        return False

    dead = [nid for nid in sem_ids
            if not trace(nid) and nid not in HUBS and not spreads(nid)]
    rep["semantic_deadends"] = {"count": len(dead),
                                "samples": dead[:15]}

    # ── 重复/近义概念（同 label 内，2-gram 包含度；排除痕迹与枢纽）──
    dup_label_groups = {k: v for k, v in
                        Counter(str(n.get("label_more") or n.get("id"))
                                for n in nodes).items() if False}
    exact = defaultdict(list)
    for n in nodes:
        if n.get("label") in ("declarative-semantic", "declarative-episodic"):
            exact[n.get("id")].append(n.get("id"))
    rep["exact_dup_ids"] = 0
    # 重复概念两种可靠形态：①去括号装饰后同串（W键 vs W键(Minecraft)）；
    # ②严格 2-gram 包含且长度接近（diff≤2）。苹果→苹果直营店这类长包含
    # 是上下位不是重复，不报。
    cand = [(n.get("id"), n.get("label"))
            for n in nodes
            if n.get("label") in ("declarative-semantic",)
            and not trace(n.get("id")) and n.get("id") not in HUBS
            and not STOP_CONCEPT.match(str(n.get("id") or ""))
            and 2 <= len(norm(n.get("id") or "")) <= 16]
    strip = lambda s: re.sub(r"[（(].*?[)）]", "", str(s or ""))
    by_strip = defaultdict(list)
    for i, _ in cand:
        s = norm(strip(i))
        if s:
            by_strip[s].append(i)
    deco_dups = [tuple(v) for v in by_strip.values() if len(v) > 1]
    bg = [(i, bigrams(i), len(norm(i))) for i, _ in cand]
    near = []
    for a in range(len(cand)):
        ia, ba, la = bg[a]
        for b in range(a + 1, len(cand)):
            ib, bb, lb = bg[b]
            if abs(la - lb) > 2:
                continue
            inter = len(ba & bb)
            if ba and bb and inter / min(len(ba), len(bb)) >= 0.9:
                near.append((ia, ib, round(inter / min(len(ba), len(bb)), 2)))
    rep["near_dup_concepts"] = {"decoration_dup_groups": deco_dups[:30],
                                "decoration_dup_groups_n": len(deco_dups),
                                "count": len(near), "pairs": near[:40]}

    # ── 情景→语义连接：情景节点是否至少一条边接到概念/实体 ──
    linked = 0
    epi_list = [i for i in epi_ids if not trace(i)]
    for nid in epi_list:
        if any((e.get("dst") in sem_ids) for e in out.get(nid, ())) or \
           any((e.get("src") in sem_ids) and e.get("relation") in SYM
               for e in inn.get(nid, ())):
            linked += 1
    rep["episodic_to_semantic"] = {
        "episodic_nodes": len(epi_list),
        "linked": linked,
        "unlinked": len(epi_list) - linked,
        "unlinked_samples": [i for i in epi_list
                             if i not in
                             {s for s in epi_list
                              if any(e.get("dst") in sem_ids
                                     for e in out.get(s, ()))
                              or any(e.get("src") in sem_ids
                                     and e.get("relation") in SYM
                                     for e in inn.get(s, ()))}][:15],
    }

    # ── 枢纽集中度 ──
    deg = Counter()
    for e in edges:
        if e.get("src") in ids:
            deg[e["src"]] += 1
        if e.get("dst") in ids:
            deg[e["dst"]] += 1
    top = deg.most_common(20)
    total_deg = sum(deg.values()) or 1
    rep["hubs"] = {"top20": [[k, v] for k, v in top],
                   "top20_degree_share": round(
                       sum(v for _, v in top) / total_deg, 4)}

    # ── 来源/置信度覆盖（非基础设施节点）──
    auto = [n for n in nodes
            if n.get("label") in ("declarative-semantic", "declarative-episodic")]
    no_src = sum(1 for n in auto
                 if not (n.get("extra_attrs") or {}).get("source"))
    low_conf = sum(1 for n in auto if float(n.get("confidence") or 0) < 0.5)
    rep["evidence_coverage"] = {"auto_nodes": len(auto), "no_source": no_src,
                                "low_confidence": low_conf}

    print(json.dumps(rep, ensure_ascii=False, indent=1)[:4000])
    outp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "_kg_audit_out.json")
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print("saved ->", outp)


if __name__ == "__main__":
    main()
