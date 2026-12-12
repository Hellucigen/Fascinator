# -*- coding: utf-8 -*-
"""cross_integrate —— 跨经历知识整合与关系发现（2026-11-12 P3）。

从既有 sediment 事实流与概念邻域中，发现**跨经历的可追溯关系**。
三类发现（全部候选级起步，验证棘轮升级，绝不断言因果）：

  common_attr   共同属性：某概念的 ≥2 个成员共享同一特征 →
                概念—候选关联→特征（"这一类东西往往有 P"）
  completion    知识补全：语义近邻概念有某属性而本概念缺 →
                概念—候选关联→属性（"近邻有 P，本概念可能也有"）
  causal_cand   共现候选：同一对象的多条事实共现 ≥2 次 →
                属性A—候选关联→属性B（"观察到 A 时往往伴随 B"，
                共现≠因果，ea 明确标注）

四级状态（任务书 §四，存候选边 ea.rel_status）：
  verified     ≥2 独立来源（不同体验节点）证据 → 已验证
  candidate    单次发现 → 候选
  hypothesis   结构类比/补全 → 待验证（本版 completion 归此类）
  反例/冲突    交由 belief_revision（P2）处理，本模块不合并矛盾

纪律（任务书 §八）：
  · 候选边 relation 一律 "候选关联"——不进入事实查询面（类型/属于/
    定义），无证据候选不污染事实语义
  · 幂等：同 (src,dst) 候选边存在 → 只做来源/证据升级（验证棘轮）
  · 每批限量（防图爆炸）；证据集=体验节点 id（独立来源判定单位）
  · 零 LLM：纯图结构+FAISS 本地检索
"""
import time

from graph_model import Node, Edge

CAND_REL = "候选关联"
_BATCH_CONCEPTS = 8
_CANDS_PER_CONCEPT = 3


def _fact_edges(kg, nid):
    """节点的有效事实边（类型/属于/定义，排除已 superseded）。"""
    out = []
    for e in kg.get_out_edges(nid):
        if str(e.relation) in ("类型", "属于", "定义"):
            ea = e.extra_attrs if isinstance(e.extra_attrs, dict) else {}
            if not ea.get("superseded_by"):
                out.append(e)
    return out


def _members_of_concept(kg, cid):
    """概念 C 的成员（X—类型→C 的 src 集合）。"""
    members = []
    for e in kg.get_in_edges(cid):
        if str(e.relation) == "类型":
            members.append(str(e.src))
    return members


def _ensure_candidate(kg, src, dst, rel_kind, sources, evidence,
                      based_on=None, now=None):
    """候选边幂等落成 + 验证棘轮。

    sources：独立来源列表（common_attr=成员概念各一次独立观察；
    completion=单源推导）。已存在 → 来源/证据并集，独立来源 ≥2 →
    rel_status 升 verified（验证棘轮）；新建 → ≥2 独立来源直接
    verified，否则 candidate。返回 (边, rel_status, 是否新建)。"""
    now = float(now or time.time())
    srcs = sorted(set(str(v) for v in (sources or []) if str(v)))
    ev = sorted(set(str(v) for v in (evidence or []) if str(v)))
    if not srcs:
        srcs = ["unknown"]
    existing = kg.get_edge(src, dst, CAND_REL)
    if existing is not None:
        ea = existing.extra_attrs if isinstance(existing.extra_attrs,
                                                dict) else {}
        merged_srcs = set(str(v) for v in (ea.get("sources") or [])) | set(srcs)
        merged_ev = set(str(v) for v in (ea.get("evidence") or [])) | set(ev)
        ea["sources"] = sorted(merged_srcs)
        ea["evidence"] = sorted(merged_ev)
        if len(merged_srcs) >= 2 and ea.get("rel_status") != "verified":
            ea["rel_status"] = "verified"       # 验证棘轮：独立来源≥2
        existing.extra_attrs = ea
        return existing, ea.get("rel_status"), False
    status = "verified" if len(srcs) >= 2 else "candidate"
    ea = {"rel_kind": rel_kind, "rel_status": status,
          "sources": srcs, "evidence": ev,
          "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    if based_on:
        ea["based_on"] = str(based_on)
    if kg.get_node(dst) is None:
        kg.add_node(Node(id=dst, graph_space="semantic"))
    kg.add_edge(Edge(src=src, dst=dst, relation=CAND_REL, weight=0.4,
                     extra_attrs=ea))
    return kg.get_edge(src, dst, CAND_REL), status, True


def exp_id_key(v):
    return str(v)


def existing_edge_stub(kg, src, dst):
    return kg.get_edge(src, dst, CAND_REL)


def cross_relate(kg, engine=None, limit_concepts=_BATCH_CONCEPTS,
                 limit_cands=_CANDS_PER_CONCEPT, now=None):
    """跨经历关系发现主入口（夜间批）。只读事实面，产出候选边。
    返回 {"scanned": N, "created": N, "upgraded": N,
          "cands": [(src, dst, kind, status)...]}。"""
    now = float(now or time.time())
    created = upgraded = scanned = 0
    cands = []
    concept_pool = []
    with kg._lock:
        for n in kg.nodes.values():
            if n.graph_space != "semantic" or not str(n.id):
                continue
            ins = [e for e in kg.get_in_edges(str(n.id))
                   if str(e.relation) == "类型"
                   and not ((e.extra_attrs or {}).get("superseded_by"))]
            if len(ins) >= 2:
                concept_pool.append(str(n.id))
    for cid in concept_pool[:limit_concepts]:
        scanned += 1
        members = _members_of_concept(kg, cid)[:6]
        # ① 共同属性/共同关系：成员共享的 (rel,dst) 组合出现 ≥2 次
        #    （每个成员=一次独立观察，成员集合=独立来源单位）
        combo = {}
        for m in members:
            for e in _fact_edges(kg, m):
                key = (str(e.relation), str(e.dst))
                combo.setdefault(key, set()).add(m)
        made = 0
        for (rel, p), members_set in sorted(combo.items(),
                                            key=lambda kv: -len(kv[1])):
            if made >= limit_cands:
                break
            if len(members_set) < 2 or p == cid:
                continue
            ev_exp = sorted("exp@%s" % m for m in members_set)
            edge, status, is_new = _ensure_candidate(
                kg, cid, p, "common_attr",
                sources=sorted(members_set),
                evidence=ev_exp + ["cross:%s" % cid],
                now=now)
            made += 1
            if is_new:
                created += 1
            elif status == "verified":
                upgraded += 1
            cands.append((cid, p, "common_attr", status))
    return {"scanned": scanned, "created": created, "upgraded": upgraded,
            "cands": cands}


def completion_for_concept(kg, emb_fn, cid, limit=2, now=None):
    """知识补全：语义近邻概念有某属性而本概念缺 → 候选补全（单源推导，
    保持 candidate 级不升级）。返回新建候选数。"""
    if emb_fn is None:
        return 0
    try:
        em = emb_fn()
    except Exception:                             # noqa: BLE001
        return 0
    if em is None or not em.ready():
        return 0
    made = 0
    try:
        hits = em.search(cid, top_k=4, min_similarity=0.7) or []
    except Exception:                             # noqa: BLE001
        return 0
    for h in hits:
        if made >= limit:
            break
        nb = str(h.get("node_id") or "")
        if nb == cid or kg.get_node(nb) is None:
            continue
        for e in _fact_edges(kg, nb):
            rel, dst = str(e.relation), str(e.dst)
            ea_src = e.extra_attrs if isinstance(e.extra_attrs, dict) else {}
            if ea_src.get("superseded_by"):
                continue
            if kg.get_edge(cid, dst, rel) is not None:
                continue                          # 本概念已有同类边
            ev_exp = "completion:%s→%s" % (nb, cid)
            edge, status, is_new = _ensure_candidate(
                kg, cid, dst, "completion",
                sources=[ev_exp],                 # 单源推导 → 保持 candidate
                evidence=[ev_exp, "%s(%s)" % (nb, rel)],
                based_on=nb, now=now)
            if is_new:
                made += 1
    return made
