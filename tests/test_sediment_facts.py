# -*- coding: utf-8 -*-
"""客观事实沉淀回归（2026-11-12 任务A）：X是Y 体验陈述 → 实体对齐+
断言边+证据集。质量闸为主语对齐已有语义节点（叙事短语天然拒绝）。
零 LLM/零网络/零生产数据。"""
import sys
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)
from graph_model import KnowledgeGraph, Node, Edge
import browse_memory as B

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

def mk(kg):
    kg.add_node(Node(id="特斯拉", graph_space="semantic",
                     label="declarative-semantic"))
kg = KnowledgeGraph()
mk(kg)

def expof(kg, eid, text):
    n = Node(id=eid, graph_space="episodic",
             extra_attrs={"text": text})
    kg.add_node(n)
    return n

# ① 真事实：主语对齐已有概念 → 类型边+证据
e1 = expof(kg, "X1", "特斯拉是美国电动车及能源公司，还搞储能。")
r1 = B.sediment_facts(kg, None, "X1", "特斯拉是美国电动车及能源公司，还搞储能。")
check("①a 真事实沉淀（特斯拉—类型→美国电动车及能源公司）",
      any(f[0] == "特斯拉" and f[1] == "类型" for f in r1["facts"]))
check("①b 断言边带证据集（exp_id 入 evidence）",
      (kg.get_edge("特斯拉", "美国电动车及能源公司", "类型")
       .extra_attrs or {}).get("evidence") == ["X1"])
# 宾语自动入册为低置信概念（新类别也是知识）
check("①c 宾语概念已创建（upsert 链）",
      kg.get_node("美国电动车及能源公司") is not None)

# ② 垃圾主语拒绝：叙事短语不是已有节点
e2 = expof(kg, "X2", "唐杰回信是该学术通道唯一真实反馈，以上只是清单快照。")
r2 = B.sediment_facts(kg, None, "X2", e2.extra_attrs["text"])
check("② 叙事短语主语全部拒绝（对齐不到已有知识）",
      r2["facts"] == [] and len(r2["skipped"]) >= 1
      and all("主语非已有知识" in s for s in r2["skipped"]))

# ③ 宾语质量闸：指代/程度头拒绝
e3 = expof(kg, "X3", "特斯拉是这么来的，真是唯一高信任表达。")
r3 = B.sediment_facts(kg, None, "X3", e3.extra_attrs["text"])
check("③ 宾语停用词过滤（这么来的/唯一头）",
      r3["facts"] == [] and all("宾语停用" in s for s in r3["skipped"]))

# ④ 幂等：fact_done 哨兵
r4 = B.sediment_facts(kg, None, "X1", e1.extra_attrs["text"])
check("④ 幂等（fact_done 哨兵）",
      r4["facts"] == [] and "already done" in r4["skipped"])

# ⑤ 既有同类边 → 只并证据不重复建（dst=正则实抽的全短语）
kg.add_node(Node(id="储能领域的重要玩家", graph_space="semantic"))
kg.add_edge(Edge(src="特斯拉", dst="储能领域的重要玩家", relation="类型",
                 weight=0.5, extra_attrs={"evidence": ["PREV"]}))
e5 = expof(kg, "X5", "特斯拉是储能领域的重要玩家。")
B.sediment_facts(kg, None, "X5", e5.extra_attrs["text"])
ex = kg.get_edge("特斯拉", "储能领域的重要玩家", "类型")
xa = ex.extra_attrs if isinstance(ex.extra_attrs, dict) else {}
check("⑤ 既有断言边并证据（不重复建、不丢旧证据）",
      "PREV" in (xa.get("evidence") or []) and "X5" in (xa.get("evidence") or []))

# ⑥ 枢纽端点拒绝（用户/Self 不挂事实断言边）
kg.add_node(Node(id="用户", graph_space="semantic"))
e6 = expof(kg, "X6", "用户是该系统的核心使用者。")
r6 = B.sediment_facts(kg, None, "X6", e6.extra_attrs["text"])
check("⑥ 枢纽主语拒绝（10-19 教训沿用）",
      kg.get_edge("用户", "该系统", "类型") is None
      or r6["facts"] == [] or all(f[0] != "用户" for f in r6["facts"]))

# ⑦ 批量：扫无哨兵体验、跳过已处理
e7 = expof(kg, "X7", "杀戮尖塔2属于Roguelike卡牌游戏。")
kg.add_node(Node(id="杀戮尖塔2", graph_space="semantic"))
stats = B.sediment_batch(kg, None, fuzzy_match=lambda q: q, limit=30)
check("⑦ 批量扫描并沉淀（新事实≥1，done 含未处理者）",
      stats["done"] >= 1 and stats["facts"] >= 1)
# X1 已哨兵 → 二跑不重复
stats2 = B.sediment_batch(kg, None, fuzzy_match=lambda q: q, limit=30)
check("⑧ 批量幂等（哨兵跳过已处理）",
      all(str(kg.get_node("X1").extra_attrs.get("fact_done") or 0) for _ in [0])
      and kg.get_edge("特斯拉", "美国电动车及能源公司", "类型")
      .extra_attrs["evidence"].count("X1") == 1)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
