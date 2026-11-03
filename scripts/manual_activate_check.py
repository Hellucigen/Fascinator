# manual_activate_check.py — 手动激活 CC 意图形成，验证"CI 簇纯度"修复
# 场景：把历史上被强行缝合的两个主题簇（杀戮尖塔反思簇 × 路由器 browse 簇）
# 同时放进同一拍的 hot frontier，手动触发 _merge_or_form，
# 断言形成的 CI basis 只含一个簇。只读生产图，绝不 save。
import os
import sys
import time
import types
from collections import deque

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph
import continuous_cognition as CC

KG_PATH = os.path.join(_r, "data", "runtime_graph.json")
kg = KnowledgeGraph.load(KG_PATH)
print(f"graph loaded: {len(kg.nodes)} nodes / {len(kg.edges)} edges")


def find_cluster(keys, limit=6):
    hits = []
    for nid, n in kg.nodes.items():
        if any(k in str(nid) for k in keys):
            hits.append(n)
    hits.sort(key=lambda n: -float(getattr(n, "activation", 0) or 0))
    return hits[:limit]


clusA = find_cluster(["杀戮尖塔", "双发射手", "卡关", "节奏"])
clusB = find_cluster(["192.168", "路由器", "端口转发"])
fallback = False
if len(clusA) < 2 or len(clusB) < 2:
    fallback = True
    print("[fallback] 任一主题簇不足 2 节点，改用任意两个互不连通的语义簇")
    parent = {i: i for i in kg.nodes}
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for e in kg.edges:
        a, b = find(e["src"]), find(e["dst"])
        if a != b:
            parent[a] = b
    comps = {}
    for i in kg.nodes:
        comps.setdefault(find(i), []).append(i)
    sem_comps = [c for c in comps.values()
                 if sum(1 for i in c
                        if kg.nodes[i].label == "declarative-semantic") >= 3]
    sem_comps.sort(key=len, reverse=True)
    if len(sem_comps) < 2:
        print("FAIL: 连两个互不连通的语义簇都找不到"); sys.exit(1)
    clusA = [kg.nodes[i] for i in sem_comps[0]
             if kg.nodes[i].label == "declarative-semantic"][:6]
    clusB = [kg.nodes[i] for i in sem_comps[1]
             if kg.nodes[i].label == "declarative-semantic"][:6]

namesA, namesB = {n.id for n in clusA}, {n.id for n in clusB}
print(f"簇A({len(clusA)}): {sorted(namesA)[:6]}")
print(f"簇B({len(clusB)}): {sorted(namesB)[:6]}")

# 手动设激活：A 锚最高 2.0，B 簇 1.8 次之——旧代码两簇都会进 basis
for i, n in enumerate(clusA):
    n.activation = 2.0 if i == 0 else 1.5
for n in clusB:
    n.activation = 1.8

o = types.SimpleNamespace()
o.kg = kg
o.cfg = {"form_threshold": 0.4, "reinforce_rise_eps": 0.1,
         "rehearsal_gap_s": 600}
o.config = {}
o.drive_evaluator = None
o.chat_log = None
o._save_fn = None
o._spoken_ring = deque(maxlen=12)
o.internal_state = None
o._evo = types.SimpleNamespace(note_node_updated=lambda *a, **k: None,
                               note_node_added=lambda *a, **k: None)
o._INTENTION_TYPES = CC.ContinuousCognition._INTENTION_TYPES
o._loop_cfg = {"max_active_per_kind": 10}
o._pulse_seq = 0
o._recent_spoken = lambda *a, **k: []


def _no_stamp(*a, **k):
    return None


for m in ("_merge_or_form", "_cluster_filter_ids", "_mod_th",
          "_active_intentions", "_merge_basis_deterministic",
          "_stamp_shared"):
    setattr(o, m, getattr(CC.ContinuousCognition, m).__get__(o))
if not hasattr(o, "_mod_th"):
    o._mod_th = lambda key, default: default

before = set(kg.nodes.keys())
o._merge_or_form(list(clusA) + list(clusB), 0.8, "manual_activate_test",
                 {"communication": 0.6}, {})
new_ci = None
for nid, n in kg.nodes.items():
    if nid in before:
        continue
    ea = n.extra_attrs or {}
    if ea.get("explain") == "manual_activate_test" or \
            str(ea.get("type")) == "communication_intention":
        new_ci = n
if new_ci is None:
    print("FAIL: 未形成任何 CI（阈值/路径问题，需人工看日志）"); sys.exit(1)

basis = [str(b) for b in (new_ci.extra_attrs or {}).get("basis", [])]
inA = [b for b in basis if b in namesA]
inB = [b for b in basis if b in namesB]
other = [b for b in basis if b not in namesA and b not in namesB]
print(f"新 CI: {new_ci.id}")
print(f"basis({len(basis)}): {basis}")
print(f"  来自簇A: {inA} | 来自簇B: {inB} | 其他: {other}")
anchor_cluster = "A" if (basis and basis[0] in namesA) else "B"
ok = (len(inA) == 0 or len(inB) == 0) and len(basis) >= 1
print(("PASS" if ok else "FAIL")
      + f": CI basis 单主题（锚={'A' if anchor_cluster=='A' else 'B'} 簇）"
      + ("" if not fallback else " [fallback簇]"))
sys.exit(0 if ok else 1)
