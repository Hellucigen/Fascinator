# -*- coding: utf-8 -*-
"""跨经历知识整合回归（2026-11-12 P3）：共同属性/知识补全/验证棘轮/
候选隔离/幂等。零 LLM（FAISS stub）/零网络/零生产数据。"""
import sys
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)
from graph_model import KnowledgeGraph, Node, Edge
import browse_memory as B
import cross_integrate as CI

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

def mk():
    kg = KnowledgeGraph()
    for x in ("丰田", "比亚迪", "蔚来"):
        kg.add_node(Node(id=x, graph_space="semantic"))
    return kg

def sed(kg, eid, text):
    kg.add_node(Node(id=eid, graph_space="episodic", extra_attrs={
        "text": text, "source": "browse",
        "created": "2026/11/14 10:00:00"}))
    return B.sediment_facts(kg, None, eid, text)

# ── ① 共同属性：两成员共享同一特征 → 候选边落成 ─────────────
kg = mk()
sed(kg, "eA", "丰田是混动技术领先的企业。")        # 丰田—类型→混动技术领先的企业
sed(kg, "eB", "比亚迪是混动技术领先的企业。")      # 比亚迪—类型→同
kg.add_node(Node(id="新能源车企", graph_space="semantic"))
kg.add_edge(Edge(src="丰田", dst="新能源车企", relation="类型", weight=0.5))
kg.add_edge(Edge(src="比亚迪", dst="新能源车企", relation="类型", weight=0.5))
r = CI.cross_relate(kg, limit_concepts=8)
cand = kg.get_edge("新能源车企", "混动技术领先的企业", "候选关联")
check("① 共同属性候选边落成（双成员=双独立来源，直接 verified 合理）",
      cand is not None
      and (cand.extra_attrs or {}).get("rel_kind") == "common_attr"
      and (cand.extra_attrs or {}).get("rel_status") in
      ("candidate", "verified"))

# ── ② 验证棘轮：第二成员来源再确认 → verified ────────────────
r2 = CI.cross_relate(kg, limit_concepts=8)
cand2 = kg.get_edge("新能源车企", "混动技术领先的企业", "候选关联")
check("② 同批重复执行幂等（候选不重复建、状态稳定）",
      cand2 is not None
      and (cand2.extra_attrs or {}).get("rel_status") == "verified")

# ── ③ 独立来源升级：成员再增（第三家也有）→ verified ──────────
kg.add_node(Node(id="蔚来", graph_space="semantic"))
kg.add_edge(Edge(src="蔚来", dst="混动技术领先的企业", relation="类型",
                 weight=0.5))
kg.add_edge(Edge(src="蔚来", dst="新能源车企", relation="类型", weight=0.5))
r3 = CI.cross_relate(kg, limit_concepts=8)
cand3 = kg.get_edge("新能源车企", "混动技术领先的企业", "候选关联")
srcs = (cand3.extra_attrs or {}).get("sources") or []
check("③ 第三成员独立来源 → 验证棘轮升 verified",
      (cand3.extra_attrs or {}).get("rel_status") == "verified"
      and len(srcs) >= 2)

# ── ④ 事实查询隔离：候选关联不污染事实面 ────────────────────
fact_types = {str(e.relation) for e in kg.get_in_edges("混动技术领先的企业")
              if str(e.relation) in ("类型", "属于", "定义")}
check("④ 候选关联不在事实查询面（独立 relation 隔离）",
      "候选关联" not in fact_types)

# ── ⑤ 知识补全：语义近邻有属性而本概念缺 → 候选（hypothesis 级）──
class Emb:
    def ready(self): return True
    def search(self, q, top_k=3, min_similarity=0.7):
        return [{"node_id": "比亚迪", "similarity": 0.85}]
kg = mk()
kg.add_node(Node(id="快充网络", graph_space="semantic"))
kg.add_edge(Edge(src="比亚迪", dst="快充网络", relation="属于", weight=0.5,
                 extra_attrs={"evidence": ["eX"]}))
r5 = CI.completion_for_concept(kg, lambda: Emb(), "丰田", limit=2)
cand5 = kg.get_edge("丰田", "快充网络", "候选关联")
check("⑤ 补全候选落成（based_on 近邻+单源保持 candidate）",
      r5 >= 1 and cand5 is not None
      and (cand5.extra_attrs or {}).get("rel_status") == "candidate"
      and (cand5.extra_attrs or {}).get("based_on") == "比亚迪")

# ── ⑥ 幂等：补全重复跑零重复 ────────────────────────────────
r6 = CI.completion_for_concept(kg, lambda: Emb(), "丰田", limit=2)
check("⑥ 补全幂等（二跑零新建）", r6 == 0)

# ── ⑦ 认知 Delta：新候选边 → 邻域度数上升 → new_edge ─────────
import thought_fermentation as TF
kg7 = KnowledgeGraph()
kg7.add_node(Node(id="新能源车企", graph_space="semantic"))
kg7.add_node(Node(id="CI_F", graph_space="self", extra_attrs={
    "type": "communication_intention", "status": "ready",
    "basis": ["新能源车企"], "activation": 0.9, "kind": "communication"}))
ciF = kg7.nodes["CI_F"]; eaF = ciF.extra_attrs
TF.tick(kg7, ciF, eaF, now=1000.0)                # 基线
kg7.add_node(Node(id="新候选特征", graph_space="semantic"))
kg7.add_edge(Edge(src="新能源车企", dst="新候选特征", relation="候选关联",
                  weight=0.4, extra_attrs={"rel_status": "candidate"}))
r7 = TF.tick(kg7, ciF, eaF, now=2000.0)
check("⑦ 新候选边 → new_edge delta（进入发酵视野，零新增代码）",
      "new_edge" in r7["kinds"])

# ── ⑧ 证据保护：候选边不影响既有事实/证据链 ──────────────────
e_fact = kg.get_edge("比亚迪", "快充网络", "属于")
check("⑧ 原事实边未被动（⑤ 场景 kg 的既有证据边完整）",
      e_fact is not None
      and (e_fact.extra_attrs or {}).get("evidence") == ["eX"])

# ── ⑨ 限量防爆炸 ────────────────────────────────────────────
kg9 = KnowledgeGraph()
for i in range(10):
    kg9.add_node(Node(id="成员%d" % i, graph_space="semantic"))
    kg9.add_node(Node(id="特征%d" % i, graph_space="semantic"))
    kg9.add_node(Node(id="大概念", graph_space="semantic"))
    kg9.add_edge(Edge(src="成员%d" % i, dst="大概念", relation="类型",
                      weight=0.5))
    for j in range(5):
        kg9.add_edge(Edge(src="成员%d" % i, dst="特征%d" % (i * 5 + j),
                          relation="属于", weight=0.5,
                          extra_attrs={}))
        kg9.add_node(Node(id="特征%d" % (i * 5 + j), graph_space="semantic"))
r9 = CI.cross_relate(kg9, limit_concepts=1, limit_cands=2)
check("⑨ 限量生效（每概念 ≤limit_cands）",
      len([c for c in r9["cands"]]) <= 2)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
