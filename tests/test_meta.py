# -*- coding: utf-8 -*-
"""KG Growth M7 实验验收（M5 场景，2026-11-21）。

规律间关联（共同证据门控）/ 缺口问题（幂等+衰减）/ 失效继承。
运行：python tests/test_meta.py
"""
import json
import os
import sys
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)

import knowledge_grow as KGR                   # noqa: E402
from graph_model import KnowledgeGraph, Node, Edge  # noqa: E402

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


def mk_exp(kg, eid, url, ents, text="x"):
    kg.add_node(Node(id=eid, label="declarative-episodic",
                     graph_space="episodic",
                     extra_attrs={"type": "activity_experience",
                                  "text": text, "urls": [url]}))
    for ent in ents:
        if kg.get_node(ent) is None:
            kg.add_node(Node(id=ent, label="declarative-semantic",
                             graph_space="semantic"))
        if kg.get_edge(eid, ent, "涉及") is None:
            kg.add_edge(Edge(src=eid, dst=ent, relation="涉及", weight=0.45))


# ═══ A. 两条无关规律：不强行关联 ═══
print("── A: 无关规律 ──")
kg = KnowledgeGraph()
kg.add_node(Node(id="Self", label="self"))
mk_exp(kg, "Activity_1", "https://a.com/1", ("发现", "望远镜"))
mk_exp(kg, "Activity_2", "https://a.com/2", ("发现", "望远镜"))
mk_exp(kg, "Activity_3", "https://a.com/3", ("发现", "望远镜"))
mk_exp(kg, "Activity_4", "https://b.com/1", ("咖啡", "奶茶"))
mk_exp(kg, "Activity_5", "https://b.com/2", ("咖啡", "奶茶"))
mk_exp(kg, "Activity_6", "https://b.com/3", ("咖啡", "奶茶"))
KGR.induce_abstractions(kg, llm=None)
r = KGR.link_abstractions(kg)
metas = [str(n) for n, _ in [(nid, n) for nid, n in kg.nodes.items()
                             if str(nid).startswith("规律间_")]]
check("A1 无共享见证的规律不关联", r.get("created", 0) == 0 and not metas,
      detail=str((r, metas)))

# ═══ B. 共同证据的规律：形成候选关联 ═══
print("── B: 共同证据 ──")
kg = KnowledgeGraph()
kg.add_node(Node(id="Self", label="self"))
mk_exp(kg, "Activity_1", "https://c.com/1", ("发现", "望远镜"))
mk_exp(kg, "Activity_2", "https://c.com/2", ("发现", "望远镜"))
mk_exp(kg, "Activity_3", "https://c.com/3", ("发现", "望远镜"))
mk_exp(kg, "Activity_4", "https://c.com/4", ("望远镜", "系外行星"))
mk_exp(kg, "Activity_5", "https://c.com/5", ("望远镜", "系外行星"))
mk_exp(kg, "Activity_6", "https://c.com/6", ("望远镜", "系外行星"))
KGR.induce_abstractions(kg, llm=None)
r_b = KGR.link_abstractions(kg)
metas = [n for nid, n in kg.nodes.items()
         if str(nid).startswith("规律间_")]
check("B1 共享见证 ≥2 → 元关联形成（hypothesis 档）",
      r_b.get("created", 0) == 1 and metas
      and (metas[0].extra_attrs or {}).get("epistemic") == "hypothesis"
      and float(metas[0].confidence) <= 0.4,
      detail=str(r_b))
_mea = (metas[0].extra_attrs or {}) if metas else {}
check("B2 元关联可追溯（bases=2 且共享实体/见证可溯）",
      metas and len(_mea.get("bases") or []) == 2
      and (len(_mea.get("evidence") or []) >= 2
           or len(_mea.get("shared_entities") or []) >= 1),
      detail=str(_mea))
check("B3 关联幂等（同对不重造）", KGR.link_abstractions(kg).get(
    "created", 0) == 0)

# ═══ C. 缺口问题（幂等/衰减路径）═══
print("── C: 缺口问题 ──")
kg = KnowledgeGraph()
kg.add_node(Node(id="Self", label="self"))
mk_exp(kg, "Activity_1", "https://q.com/1", ("甲", "乙"))
mk_exp(kg, "Activity_2", "https://q.com/2", ("甲", "乙"))
mk_exp(kg, "Activity_3", "https://q.com/3", ("甲", "乙"))
KGR.induce_abstractions(kg, llm=None)
ab = next(n for _, n in kg.nodes.items()
          if (n.extra_attrs or {}).get("type") == "abstraction")
ea = ab.extra_attrs
ea["updated"] = time.time() - 30 * 3600      # 证据停更 >24h
ab.extra_attrs = ea
r_q1 = KGR.question_from_gaps(kg)
check("C1 证据停滞的 hypothesis → 缺口问题 CI",
      r_q1.get("created", 0) == 1,
      detail=str(r_q1))
r_q2 = KGR.question_from_gaps(kg)
check("C2 同证据档位不重复提问（M3.4）", r_q2.get("created", 0) == 0,
      detail=str(r_q2))
# 证据更新 → 新档位 → 可再问（认知连续性：新证据触发）
mk_exp(kg, "Activity_4", "https://q.com/4", ("甲", "乙"))
r_r = KGR.reinforce_abstractions(kg, llm=None)
# 旧问题 CI 已表达（消费掉容量），新证据档位才形成新问题
_qci = [n for _, n in kg.nodes.items()
        if (n.extra_attrs or {}).get("digestion_type") == "meta_question"][0]
_qea = _qci.extra_attrs
_qea["status"] = "expressed"
_qci.extra_attrs = _qea
# 时间推进：证据更新后又停滞 30h（缺口再次成立）
_ab_ea = ab.extra_attrs
_ab_ea["updated"] = time.time() - 30 * 3600
ab.extra_attrs = _ab_ea
r_q3 = KGR.question_from_gaps(kg)
check("C3 旧问题消费容量；新证据档位形成新问题（连续性）",
      r_q3.get("created", 0) == 1, detail=str((r_r, r_q3)))
# 问题 CI 进发酵链（TF 就位）
qcis = [n for _, n in kg.nodes.items()
        if (n.extra_attrs or {}).get("digestion_type") == "meta_question"]
check("C4 问题 CI 为普通 intention（走 TF/表达既有链）",
      qcis and any((q.extra_attrs or {}).get("status") == "ready"
                   and (q.extra_attrs or {}).get("epistemic") == "inference"
                   for q in qcis))

# ═══ D. 失效继承 ═══
print("── D: 失效继承 ──")
kg = KnowledgeGraph()
kg.add_node(Node(id="Self", label="self"))
mk_exp(kg, "Activity_1", "https://d.com/1", ("发现", "望远镜"))
mk_exp(kg, "Activity_2", "https://d.com/2", ("发现", "望远镜"))
mk_exp(kg, "Activity_3", "https://d.com/3", ("发现", "望远镜"))
KGR.induce_abstractions(kg, llm=None)
ab = next(n for _, n in kg.nodes.items()
          if (n.extra_attrs or {}).get("type") == "abstraction")
# meta 关联手动建（模拟 B 场景产物）
meta = Node(id="规律间_test", label="declarative-semantic",
            graph_space="semantic",
            extra_attrs={"type": "abstraction", "subtype": "meta_link",
                         "epistemic": "hypothesis", "bases": [str(ab.id)],
                         "pair": [str(ab.id), "★"], "evidence": [],
                         "confidence": 0.3, "claim": "inference"})
kg.add_node(meta)
kg.add_edge(Edge(src="规律间_test", dst=str(ab.id), relation="涉及",
                 weight=0.35))
# 基础规律被反例推翻
mk_exp(kg, "Activity_9", "https://d.com/9",
       ("发现", "望远镜"), text="其实发现和望远镜无关")
mk_exp(kg, "Activity_10", "https://d.com/10",
       ("发现", "望远镜"), text="发现和望远镜并无关联")
mk_exp(kg, "Activity_11", "https://d.com/11",
       ("发现", "望远镜"), text="所谓发现依赖望远镜纯属误传")
KGR.reinforce_abstractions(kg, llm=None)
KGR.link_abstractions(kg)
check("D1 基础规律 superseded",
      (ab.extra_attrs or {}).get("epistemic") == "superseded",
      detail=str((ab.extra_attrs or {}).get("epistemic")))
check("D2 元关联失效继承（不残留悬空假设）",
      (meta.extra_attrs or {}).get("epistemic") == "superseded",
      detail=str((meta.extra_attrs or {}).get("epistemic")))

print()
if FAILURES:
    print(f"HAS FAILURES ({TOTAL[0]-len(FAILURES)}/{TOTAL[0]}): "
          + "; ".join(FAILURES))
    sys.exit(1)
print(f"通过 {TOTAL[0]} 条，全部通过")
