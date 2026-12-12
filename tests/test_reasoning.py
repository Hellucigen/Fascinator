# -*- coding: utf-8 -*-
"""结构化推理层回归（2026-11-12）：分类传递/断链/环安全/因果/默认-例外/
归纳建议/渲染/方向语义。纯内存图，零 LLM 零网络。"""
import sys, os
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from graph_model import KnowledgeGraph, Node, Edge
from reasoning import (transitive_concepts, causal_downstream,
                       default_resolve, induction_ready,
                       reasoning_neighborhood, render_reasoning_block)

def kg_chain():
    kg = KnowledgeGraph()
    for nid in ("氢氰酸", "氰化物", "危险化学品", "危险"):
        kg.add_node(Node(id=nid, graph_space="semantic"))
    for a, b in (("氢氰酸", "氰化物"), ("氰化物", "危险化学品"),
                 ("危险化学品", "危险")):
        kg.add_edge(Edge(src=a, dst=b, relation="是", weight=0.9))
    return kg

# ① 分类传递闭包（3 跳全达）
kg = kg_chain()
t = transitive_concepts(kg, "氢氰酸")
check("①a 三跳分类闭包全达",
      {"氰化物", "危险化学品", "危险"} <= set(t)
      and t["危险"] == 3)
# ② 深度上限
t2 = transitive_concepts(kg, "氢氰酸", depth=2)
check("② 深度上限生效（depth=2 不及第3跳）", "危险" not in t2)
# ③ 环安全：A是B，B是A —— 不死循环
kg.add_edge(Edge(src="危险", dst="氢氰酸", relation="是", weight=0.5))
t3 = transitive_concepts(kg, "氢氰酸")
check("③ 环安全（回边不死循环）", "氰化物" in t3)
# ④ 断链不猜：删中间边 → 下游为空
kg2 = KnowledgeGraph()
for nid in ("氢氰酸", "氰化物", "危险化学品"):
    kg2.add_node(Node(id=nid, graph_space="semantic"))
kg2.add_edge(Edge(src="氢氰酸", dst="氰化物", relation="是", weight=0.9))
check("④ 断链不猜（无传递路径则空）",
      transitive_concepts(kg2, "氢氰酸") == {"氰化物": 1})

# ⑤ 因果链（导致/意味着）
kg3 = KnowledgeGraph()
for nid in ("下雨", "地滑", "摔跤"):
    kg3.add_node(Node(id=nid, graph_space="semantic"))
kg3.add_edge(Edge(src="下雨", dst="地滑", relation="导致", weight=0.8))
kg3.add_edge(Edge(src="地滑", dst="摔跤", relation="意味着", weight=0.7))
c = causal_downstream(kg3, "下雨")
check("⑤ 因果两跳链（下雨→地滑→摔跤）",
      c.get("地滑", (0, ""))[0] == 1 and c.get("摔跤", (0, ""))[0] == 2)

# ⑥ 默认+例外（特异者胜）
kg4 = KnowledgeGraph()
for nid in ("鸟", "企鹅", "飞鹰", "会飞", "不会飞"):
    kg4.add_node(Node(id=nid, graph_space="semantic"))
kg4.add_edge(Edge(src="鸟", dst="会飞", relation="具有属性", weight=0.8))
kg4.add_edge(Edge(src="企鹅", dst="鸟", relation="是", weight=0.9))
kg4.add_edge(Edge(src="飞鹰", dst="鸟", relation="是", weight=0.9))
r_def = default_resolve(kg4, "飞鹰", "会飞")
check("⑥a 默认成立：飞鹰（鸟的子类）→ holds", r_def["conclusion"] == "holds")
kg4.add_edge(Edge(src="企鹅", dst="不会飞", relation="例外", weight=1.0))
r_exc = default_resolve(kg4, "企鹅", "会飞")
check("⑥b 例外胜默认：企鹅 → excepted",
      r_exc["conclusion"] == "excepted" and r_exc["exceptions"])
r_no = default_resolve(kg4, "石头", "会飞")
check("⑥c 无信息 → unknown", r_no["conclusion"] == "unknown")

# ⑦ 归纳建议阈值
kg5 = KnowledgeGraph()
kg5.add_node(Node(id="折叠纸飞机", graph_space="semantic"))
for i in range(3):
    kg5.add_node(Node(id=f"经历_{i}", graph_space="episodic"))
    kg5.add_edge(Edge(src=f"经历_{i}", dst="折叠纸飞机",
                      relation="共现于", weight=0.5))
check("⑦a 3 次共现 → 归纳就绪",
      induction_ready(kg5, "折叠纸飞机")["ready"] is True)
kg5.add_node(Node(id="经历_X", graph_space="episodic"))
kg5.add_edge(Edge(src="经历_X", dst="折叠纸飞机", relation="共现于", weight=0.5))
check("⑦b 计数随证据上升", induction_ready(kg5, "折叠纸飞机")["count"] == 4)

# ⑧ 渲染：** 标记 + 跳数 + 空图空串
lines = reasoning_neighborhood(kg, ["氢氰酸"])
check("⑧a 渲染行带（推论）** 标记",
      lines and all(l.endswith("**") for l in lines))
check("⑧b 渲染块格式", render_reasoning_block(kg, ["氢氰酸"]).startswith("【推理邻域"))
check("⑧c 无关种子 → 空串", render_reasoning_block(kg4, ["不存在的种子"]) == "")

# ⑨ 方向语义安全：聚合"包含"不参与传递（防假蕴含）
kg6 = KnowledgeGraph()
for nid in ("图谱", "节点A"):
    kg6.add_node(Node(id=nid, graph_space="semantic"))
kg6.add_edge(Edge(src="图谱", dst="节点A", relation="包含", weight=1.0))
check("⑨ 聚合关系不误传（包含≠是）", transitive_concepts(kg6, "图谱") == {})

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
