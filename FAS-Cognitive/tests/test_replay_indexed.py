# -*- coding: utf-8 -*-
"""O7 experience_replay 索引化等价性测试（2026-11-29 性能审计）。

· _reach：与暴力参照实现（O(E) 全边建邻接 + BFS）在多图上逐一对照
· _watch_edges：种子邻边集合覆盖完整（无 cap 时）；cap 生效时有界
· 性能：大图上索引版显著快于 O(E) 参照
"""
import os
import random
import sys
import time
import types

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))

from graph_model import KnowledgeGraph, Node, Edge   # noqa: E402
import experience_replay as ER                       # noqa: E402


class _MinimalReplay:
    """只挂 _reach/_watch_edges 所需属性的最小宿主（绑定真实类方法）。"""

    def __init__(self, kg):
        self.kg = kg
        self.cfg = {"reach_depth": 3, "reach_cap": 600}
        self._reach = types.MethodType(ER.ExperienceReplay._reach, self)
        self._watch_edges = types.MethodType(
            ER.ExperienceReplay._watch_edges, self)


def _brute_reach(kg, seeds, depth=3, cap=600):
    """参照实现：与旧版逐行同构（全边建邻接 + 分层 BFS + 触顶早退）。"""
    adj = {}
    with kg._lock:
        for e in kg.edges:
            adj.setdefault(e.src, []).append(e.dst)
            adj.setdefault(e.dst, []).append(e.src)
        reach = set()
        frontier = [s for s in seeds if s in kg.nodes]
        for _ in range(depth):
            nxt = []
            for nid in frontier:
                for nb in adj.get(nid, ()):
                    if nb not in reach and nb not in seeds:
                        reach.add(nb)
                        nxt.append(nb)
            frontier = nxt
            if len(reach) > cap:
                return len(reach)
    return len(reach)


def _build_kg(n_nodes=500, n_edges=1200, seed=7):
    rng = random.Random(seed)
    kg = KnowledgeGraph()
    ids = [f"n{i}" for i in range(n_nodes)]
    for nid in ids:
        n = Node(id=nid, weight=rng.random() * 0.5,
                 label="declarative-semantic", graph_space="semantic")
        kg.add_node(n)
    for _ in range(n_edges):
        a, b = rng.choice(ids), rng.choice(ids)
        if a != b:
            kg.add_edge(Edge(src=a, dst=b, relation="涉及", weight=0.35))
    return kg, ids


def test_reach_equivalence_small():
    kg, ids = _build_kg(120, 200, seed=1)
    host = _MinimalReplay(kg)
    rng = random.Random(3)
    for trial in range(30):
        seeds = rng.sample(ids, rng.randint(1, 4))
        assert host._reach(seeds) == _brute_reach(kg, seeds), seeds


def test_reach_equivalence_with_cap():
    """触顶路径对照：cap=50 时索引版与参照同值（同一层界早退）。"""
    kg, ids = _build_kg(400, 1500, seed=11)
    host = _MinimalReplay(kg)
    host.cfg["reach_cap"] = 50
    rng = random.Random(5)
    for trial in range(10):
        seeds = rng.sample(ids, 3)
        assert host._reach(seeds) == _brute_reach(kg, seeds, cap=50), seeds


def test_watch_edges_covers_seed_adjacency():
    kg, ids = _build_kg(80, 200, seed=9)
    host = _MinimalReplay(kg)
    seeds = ids[:5]
    snap = host._watch_edges(seeds)
    # 无 cap 打扰时（本图每种子邻边少），快照应覆盖种子全部邻边
    expect = set()
    with kg._lock:
        for e in kg.edges:
            if e.src in seeds or e.dst in seeds:
                expect.add((e.src, e.dst, e.relation))
    got = {(s, d, r) for s, d, r, _w in snap["edges"]}
    assert got == expect
    assert set(seeds) <= set(snap["nodes"])
    # 全部快照边必须与当前图权重一致
    for s, d, r, w in snap["edges"]:
        edge = kg.get_edge(s, d, r)
        assert edge is not None and abs(edge.weight - w) < 1e-12


def test_reach_faster_than_brute_on_big_graph():
    """大图（2 万边）上索引版应显著快于 O(E) 参照。"""
    kg, ids = _build_kg(6000, 20000, seed=13)
    host = _MinimalReplay(kg)
    seeds = ids[:8]
    t0 = time.perf_counter()
    v1 = host._reach(seeds)
    t_idx = time.perf_counter() - t0
    t0 = time.perf_counter()
    v2 = _brute_reach(kg, seeds)
    t_brute = time.perf_counter() - t0
    assert v1 == v2
    assert t_idx < t_brute * 0.5, (t_idx, t_brute)
