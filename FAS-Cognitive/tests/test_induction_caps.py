# -*- coding: utf-8 -*-
"""P0-1 归纳风暴修复的回归测试（2026-11-29 性能审计）。

覆盖：
  · link_abstractions 的 max_new 上限（=1 / =0 / 大候选集）
  · meta_link 不再进入配对池（自馈切断：连续多轮不二次方增长）
  · 幂等：同对不重复生成；连续多轮收敛
  · reinforce_abstractions 的 _witness_sets 提吊（调用次数=1，结果等价）
"""
import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))          # FAS-Cognitive/
sys.path.insert(1, os.path.dirname(os.path.dirname(_HERE)))  # 仓根（knowledge_grow）

from graph_model import KnowledgeGraph, Node, Edge          # noqa: E402
import knowledge_grow as KGR                                # noqa: E402


def _mk_kg():
    return KnowledgeGraph()


def _add_entity(kg, eid):
    n = Node(id=eid, weight=0.5, label="declarative-semantic",
             graph_space="semantic")
    n.extra_attrs = {"type": "thing"}
    kg.add_node(n)


def _add_experience(kg, xid, ents, text=""):
    n = Node(id=xid, weight=0.5, label="declarative-episodic",
             graph_space="episodic")
    n.extra_attrs = {"text": text, "created": "2026/11/28 10:00:00"}
    kg.add_node(n)
    for e in ents:
        kg.add_edge(Edge(src=xid, dst=e, relation="涉及", weight=0.4))


def _add_ab(kg, ab_id, pair, evidence, epistemic="hypothesis",
            subtype=None, statement="测试规律"):
    n = Node(id=ab_id, weight=0.4, label="declarative-semantic",
             graph_space="semantic")
    ea = {"type": "abstraction", "epistemic": epistemic,
          "pair": list(pair), "evidence": list(evidence),
          "statement": statement, "value": statement,
          "counter_evidence": [], "sources": [], "confidence": 0.3,
          "created": 1700000000.0, "updated": 1700000000.0,
          "source": "induction", "verified": False, "claim": "inference"}
    if subtype:
        ea["subtype"] = subtype
    n.extra_attrs = ea
    kg.add_node(n)
    return n


def _meta_count(kg):
    return sum(1 for nid in kg.nodes if str(nid).startswith("规律间_"))


def _std_fixture(kg):
    """6 实体 + 3 经验 + 3 条两两共享见证的基础规律（3 个可配对）。"""
    for i in range(1, 7):
        _add_entity(kg, f"实体{i}")
    _add_experience(kg, "Activity_x1", ["实体1", "实体2", "实体4"],
                    "实体1 和 实体2 一起出现")
    _add_experience(kg, "Activity_x2", ["实体1", "实体2", "实体4"],
                    "实体1 和 实体2 一起出现")
    _add_experience(kg, "Activity_x3", ["实体2", "实体3", "实体5"],
                    "实体2 和 实体3 一起出现")
    _add_ab(kg, "规律_aaa", ["实体1", "实体2"],
            ["Activity_x1", "Activity_x2", "Activity_x3"])
    _add_ab(kg, "规律_bbb", ["实体2", "实体3"],
            ["Activity_x1", "Activity_x2", "Activity_x3"])
    _add_ab(kg, "规律_ccc", ["实体4", "实体5"],
            ["Activity_x1", "Activity_x2"])


def test_max_new_1_limits_creation():
    """修复前：单批会产出 2 个（外层 break 缺陷）；修复后：恰好 1。"""
    kg = _mk_kg()
    _std_fixture(kg)
    r = KGR.link_abstractions(kg, min_shared=2, max_new=1)
    assert r["created"] == 1, r
    assert _meta_count(kg) == 1


def test_max_new_0_creates_nothing():
    kg = _mk_kg()
    _std_fixture(kg)
    r = KGR.link_abstractions(kg, min_shared=2, max_new=0)
    assert r["created"] == 0
    assert _meta_count(kg) == 0


def test_large_candidate_set_respects_max_new():
    """30 条规律共享同一批见证（修复前：单批 ~29 个）。max_new=3 → 恰好 3。"""
    kg = _mk_kg()
    for i in range(1, 5):
        _add_entity(kg, f"实体{i}")
    for x in range(3):
        _add_experience(kg, f"Activity_x{x}", ["实体1", "实体2"],
                        "实体1 和 实体2 一起出现")
    for i in range(30):
        _add_ab(kg, f"规律_{i:03d}", ["实体1", "实体2"],
                ["Activity_x0", "Activity_x1", "Activity_x2"])
    r = KGR.link_abstractions(kg, min_shared=2, max_new=3)
    assert r["created"] == 3, r
    assert _meta_count(kg) == 3


def test_meta_nodes_never_pair_again_multiround():
    """连续多轮：meta 不进池 → 总量收敛（不二次方）；无 meta↔meta 基底。"""
    kg = _mk_kg()
    _std_fixture(kg)
    totals = []
    for _round in range(5):
        KGR.link_abstractions(kg, min_shared=2, max_new=2)
        totals.append(_meta_count(kg))
    # 收敛：最后两轮不再增长（可配对的三对耗尽：a-b、a-c、b-c）
    assert totals[-1] <= 3, totals
    assert totals[-1] == totals[-2], totals
    # 任何 meta 的 bases 都必须是基础规律（非 规律间_）
    for nid in kg.nodes:
        if not str(nid).startswith("规律间_"):
            continue
        ea = kg.nodes[nid].extra_attrs or {}
        for base in (ea.get("bases") or []):
            assert not str(base).startswith("规律间_"), (nid, base)


def test_idempotent_same_pair_not_regenerated():
    kg = _mk_kg()
    _std_fixture(kg)
    KGR.link_abstractions(kg, min_shared=2, max_new=10)
    c1 = _meta_count(kg)
    r2 = KGR.link_abstractions(kg, min_shared=2, max_new=10)
    assert r2["created"] == 0
    assert _meta_count(kg) == c1


def test_reinforce_witness_sets_called_once():
    """提吊验证：reinforce 全程只调一次 _witness_sets（修复前每规律一次）。"""
    kg = _mk_kg()
    for i in range(1, 3):
        _add_entity(kg, f"实体{i}")
    for x in range(4):
        _add_experience(kg, f"Activity_x{x}", ["实体1", "实体2"],
                        "实体1 和 实体2 一起出现")
    _add_ab(kg, "规律_t1", ["实体1", "实体2"], ["Activity_x0"])
    _add_ab(kg, "规律_t2", ["实体1", "实体2"], ["Activity_x1"])

    orig = KGR._witness_sets
    calls = {"n": 0}

    def counting(k, *a, **kw):
        calls["n"] += 1
        return orig(k, *a, **kw)

    KGR._witness_sets = counting
    try:
        r = KGR.reinforce_abstractions(kg, llm=None)
    finally:
        KGR._witness_sets = orig
    assert calls["n"] == 1, calls
    assert r["reinforced"] == 2


def test_reinforce_result_equivalence():
    """提吊后语义等价：wit/证据/等级与原实现一致。"""
    kg = _mk_kg()
    for i in range(1, 3):
        _add_entity(kg, f"实体{i}")
    for x in range(4):
        _add_experience(kg, f"Activity_x{x}", ["实体1", "实体2"],
                        "实体1 和 实体2 一起出现")
    _add_ab(kg, "规律_t1", ["实体1", "实体2"], ["Activity_x0"])
    KGR.reinforce_abstractions(kg, llm=None)
    ea = kg.nodes["规律_t1"].extra_attrs
    # 4 段经历全部成为见证（顺序 = ws 顺序，此处即 x0..x3）
    assert sorted(ea["evidence"]) == [f"Activity_x{x}" for x in range(4)]
    assert ea["epistemic"] in ("hypothesis", "abstraction")
    assert int(ea.get("independent_sources") or 0) == 4


def test_superseded_base_propagates():
    """失效继承不受配对池过滤影响：base superseded → meta 一并失效。"""
    kg = _mk_kg()
    _add_entity(kg, "实体1")
    _add_ab(kg, "规律_p1", ["实体1", "实体1"], ["Activity_x0"])
    _add_ab(kg, "规律_p2", ["实体1", "实体1"], ["Activity_x0"])
    KGR.link_abstractions(kg, min_shared=1, max_new=1)
    assert _meta_count(kg) == 1
    meta_nid = next(nid for nid in kg.nodes
                    if str(nid).startswith("规律间_"))
    kg.nodes["规律_p1"].extra_attrs["epistemic"] = "superseded"
    r = KGR.link_abstractions(kg, min_shared=1, max_new=1)
    assert kg.nodes[meta_nid].extra_attrs["epistemic"] == "superseded"
    assert r["staled"] == 1
