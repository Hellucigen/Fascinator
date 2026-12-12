# -*- coding: utf-8 -*-
"""2026-12-01 设计对齐：送入 prompt 的应是「一块子图」而不是两张三清单。

用户设计理念：扩散收敛后的几个高激活节点就是当前想法，它们由真实边相连。
旧 render_cognitive_state 把节点列成「我此刻心里有什么」、边另列成
「它们之间真实的连线」——两张平行表，且边节常被认识论标注整节
unavailable。新实现把同一批节点 + 它们之间的边渲染成一簇子图，每条边
带源节点、- [关系]-> 格式可溯源。

脚本式运行：python tests/test_focus_subgraph_20261201.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node, Edge  # noqa: E402
from continuous_cognition import render_cognitive_state  # noqa: E402
from epistemic_annotate import annotate  # noqa: E402

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    st = "PASS" if cond else "FAIL"
    print(f"[{st}] {name}" + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


def mk_kg():
    kg = KnowledgeGraph()
    for i, txt, act in [("Self", "自我", 0.74), ("pigz", "压缩工具", 0.8),
                        ("zlib", "压缩库", 0.8), ("蒸汽机", "蒸汽轮机词条", 0.6),
                        ("孤岛", "孤立的念头", 0.5)]:
        kg.add_node(Node(id=i, weight=0.5, label="declarative-semantic",
                         graph_space="semantic", activation=act,
                         extra_attrs={"text": txt}))
    # 只用 Self 白名单里的关系，避免 graph_schema 告警
    kg.add_edge(Edge(src="Self", dst="pigz", relation="意图", weight=0.4))
    kg.add_edge(Edge(src="pigz", dst="zlib", relation="相关", weight=0.7))
    kg.add_edge(Edge(src="Self", dst="蒸汽机", relation="能", weight=0.5))
    ci = Node(id="CI_x", weight=0.5, graph_space="self", label="intention",
              extra_attrs={"type": "communication_intention",
                           "basis": ["pigz", "zlib", "蒸汽机", "孤岛"]})
    return kg, ci


kg, ci = mk_kg()
s = render_cognitive_state(kg, ci=ci)

# ── S1 两段旧清单已被一块子图取代 ──
check("S1 旧「我此刻心里有什么」节点表已移除", "我此刻心里有什么" not in s)
check("S1b 旧「它们之间真实的连线」边表已移除", "它们之间真实的连线" not in s)
check("S1c 新子图节标题在场", "那一小块子图" in s)

# ── S2 节点与边在同一节、按连通分量组织 ──
i = s.find("【此刻心里亮着的那一小块子图")
j = s.find("【", i + 2)
block = s[i:j if j > 0 else None]
check("S2 相连节点聚成一簇", "相连的一簇" in block, block[:120])
check("S2b 孤立节点单列", "暂时没连进来的亮点" in block and "孤岛" in block)
check("S2c 边挂在源节点下（缩进层级）",
      "  pigz -[相关]-> zlib" in block and "  Self -[意图]-> pigz" in block)
check("S2d 每条边带源节点和权重",
      "权重 0.7" in block and "权重 0.4" in block)

# ── S3 认识论标注：边可溯源、节不被整节作废 ──
a = annotate(s)
rels = [e for e in sum(a["entries"].values(), [])
        if e.get("kind") == "relation_summary"]
check("S3 边被解析成 relation_summary（行号可溯）", len(rels) == 3,
      f"实际 {len(rels)} 条")
check("S3b 边的 a/rel/b 字段正确",
      any(e["a"] == "pigz" and e["rel"] == "相关" and e["b"] == "zlib"
          for e in rels))
check("S3c 子图节未被整节标 unavailable",
      not any("unavailable" in n and "子图" in n for n in a["notes"]),
      str(a["notes"]))
check("S3d 子图节有识别类型（非 unknown）",
      any(k.startswith("此刻心里亮着") and v["kind"] == "subgraph"
          for k, v in a["sections"].items()))

# ── S4 空边：全是孤立节点也不报错、不产生空簇 ──
kg2 = KnowledgeGraph()
kg2.add_node(Node(id="A", weight=0.5, label="declarative-semantic",
                  graph_space="semantic", activation=0.5,
                  extra_attrs={"text": "甲"}))
ci2 = Node(id="CI_y", weight=0.5, graph_space="self", label="intention",
           extra_attrs={"type": "communication_intention", "basis": ["A"]})
s2 = render_cognitive_state(kg2, ci=ci2)
check("S4 单孤立节点：只有亮点节、无空连通簇",
      "暂时没连进来的亮点" in s2 and "相连的一簇" not in s2)

print("── 汇总 ──")
if FAIL:
    print(f"失败 {len(FAIL)}/{N[0]}: {FAIL}")
    sys.exit(1)
print(f"通过 {N[0]} 条，全部通过")
