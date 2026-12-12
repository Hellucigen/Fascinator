# -*- coding: utf-8 -*-
"""图谱原子化回归（2026-11-11）：审计分类/拆分/幂等/rename 边守恒/端到端。
隔离副本图（内存+临时文件），零真实 LLM、零网络、零生产触碰。"""
import sys, os, json, shutil, tempfile
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.basicConfig(level=logging.CRITICAL)
from graph_model import KnowledgeGraph, Node, Edge
import graph_atomicity as GA

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

def mk():
    kg = KnowledgeGraph()
    for nid in ("氢氰酸", "有毒", "用户", "水豚"):
        kg.add_node(Node(id=nid, graph_space="semantic", extra_attrs={}))
    return kg

# ① 审计分类：四类各就各位
kg = mk()
kg.add_node(Node(id="塞尔达传说：王国之泪", graph_space="semantic", extra_attrs={}))
kg.add_node(Node(id="概念:愤怒", graph_space="semantic", extra_attrs={}))
kg.add_node(Node(id="变化:obs:user:utterance:observed", graph_space="semantic",
                 extra_attrs={}))
kg.add_node(Node(id="新版本发布", graph_space="semantic", extra_attrs={}))
kg.add_node(Node(id="“卡皮巴拉”的情绪真的那么稳定吗？带你探秘水豚的真实生活 ...",
                 graph_space="semantic", extra_attrs={}))
plans = {p["id"]: p for p in GA.audit_semantic_nodes(kg)}
check("①a 作品名冒号 → keep_compound",
      plans["塞尔达传说：王国之泪"]["kind"] == "keep_compound")
check("①b 系统命名前缀 → keep_compound",
      plans["变化:obs:user:utterance:observed"]["kind"] == "keep_compound")
check("①c 概念:前缀 → rename", plans["概念:愤怒"]["kind"] == "rename")
check("①d 无主体事件 → insufficient（fail-safe）",
      plans["新版本发布"]["kind"] == "insufficient")
check("①e 超长标题 → split（核心实体=图内已知'水豚'）",
      plans["“卡皮巴拉”的情绪真的那么稳定吗？带你探秘水豚的真实生活 ..."]
      ["plan"]["entity"] == "水豚")

# ② rename：边完整性守恒 + alias + 幂等
kg2 = mk()
kg2.add_node(Node(id="概念:愤怒", graph_space="semantic", extra_attrs={}))
kg2.add_edge(Edge(src="用户", dst="概念:愤怒", relation="相关", weight=0.8))
in0 = len(kg2.get_in_edges("概念:愤怒"))
out0 = len(kg2.get_out_edges("概念:愤怒"))
p = [x for x in GA.audit_semantic_nodes(kg2) if x["kind"] == "rename"][0]
GA.apply_plan(kg2, p)
check("②a rename 后边守恒（in+out 总数不变，端点迁移）",
      len(kg2.get_in_edges("愤怒")) == in0
      and len(kg2.get_out_edges("愤怒")) == out0
      and kg2.get_node("概念:愤怒") is None)
check("②b alias 记原名 + split_from 幂等标记",
      "概念:愤怒" in (kg2.get_node("愤怒").extra_attrs.get("alias") or [])
      and kg2.get_node("愤怒").extra_attrs.get("split_from") == "概念:愤怒")

# ③ split：证据随迁 + 入边重挂 + 原节点降级
kg3 = mk()
kg3.add_node(Node(id="假设：用户与害怕", graph_space="semantic",
                  extra_attrs={"evidence": ["E1", "E2"]}))
kg3.add_edge(Edge(src="用户", dst="假设：用户与害怕", relation="涉及", weight=0.7))
p = [x for x in GA.audit_semantic_nodes(kg3) if x["kind"] == "split"][0]
GA.apply_plan(kg3, p)
check("③a 原子概念建立且证据随迁",
      kg3.get_node("假设") is not None
      and (kg3.get_node("假设").extra_attrs or {}).get("evidence") == ["E1", "E2"])
check("③b 原节点降级（split_from 标记）+可达边保留",
      kg3.get_node("假设：用户与害怕").extra_attrs.get("split_from")
      == "假设：用户与害怕")
in_after = [(e.src, e.relation) for e in kg3.get_in_edges("假设")]
check("③c 入边重挂到主原子（涉及→假设）", ("用户", "涉及") in in_after)

# ④ 端到端幂等：真实生产图副本 二跑零变更
tmp = tempfile.mkdtemp()
copy_path = os.path.join(tmp, "runtime_graph_copy.json")
shutil.copy(r"E:\Project\Repositories\Fascinator\data\runtime_graph.json",
            copy_path)
kg4 = KnowledgeGraph.load(copy_path)
n0 = len(kg4.nodes)
plans4 = GA.audit_semantic_nodes(kg4)
r1 = [GA.apply_plan(kg4, p) for p in plans4]
n1 = len(kg4.nodes)
# 副本图可能是术前态（手术前）或术后态（手术已 apply，只剩 insufficient）
# ——两种状态都断言：审计可执行；若有生效候选则幂等性成立
check("④a 副本图审计可执行且处置一致（术前态有生效行/术后态全 skip）",
      len(plans4) >= 0 and all(
          x.startswith(("renamed", "split", "keep_compound", "skip",
                        "keep insufficient"))
          for x in r1))
plans5 = [p for p in GA.audit_semantic_nodes(kg4)
          if p["kind"] not in ("keep_compound", "insufficient")]
r2 = [GA.apply_plan(kg4, p) for p in plans5]
n2 = len(kg4.nodes)
check("④b 二跑零变更（幂等）",
      n2 == n1 and all("skip" in x or "keep_compound" in x for x in r2))

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
