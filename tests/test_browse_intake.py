# -*- coding: utf-8 -*-
"""browse 漏斗侧治理原语回归（2026-11-11/12）：语义查重、标题启发式、
吸收幂等、独立来源投票、孤儿出生救援。零 LLM/零网络/零生产数据。
与 test_knowledge_intake.py（夜间批核心）互补：本套测 browse/漏斗原语。"""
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

# ① 语义查重归并：fuzzy 落空 → 语义档撞已有，不新建
kg = KnowledgeGraph()
kg.add_node(Node(id="Claude Fable", graph_space="semantic"))
calls = [0]
def sem(name):
    calls[0] += 1
    return "Claude Fable" if "Fable" in name else None
r = B._upsert_entity(kg, None, "Claude Fable 5.2", "u",
                     fuzzy_match=lambda x: x, seen_ids=set(),
                     semantic_match=sem)
check("① 语义档归并变体名（不新建 'Claude Fable 5.2'）",
      r == "Claude Fable" and "Claude Fable 5.2" not in kg.nodes)

# ② 语义档落空 → 正常新建（原行为不回归）
r2 = B._upsert_entity(kg, None, "某个全新事物", "u",
                      fuzzy_match=lambda x: x, seen_ids=set(),
                      semantic_match=sem)
check("② 语义未命中照常新建", r2 == "某个全新事物"
      and kg.get_node("某个全新事物") is not None)

# ③ 启发式实体（规则只认《》，标题新闻空手的实测补丁）
check("③a 中文品牌+空格+事件词",
      "杀戮尖塔2" in B.title_entities_heuristic(
          "杀戮尖塔2 补丁 0.112：新遗物与平衡性调整"))
check("③b 拉丁专名段",
      "Claude Fable 5.2" in B.title_entities_heuristic(
          "Claude Fable 5.2 发布了"))
check("③c 虚词截断（Are 不进实体）",
      B.title_entities_heuristic(
          "AOSP Source Releases Are So Late")[0]
      == "AOSP Source Releases")
check("③d 空标题", B.title_entities_heuristic("") == [])

# ④ absorb：新实体入册 + 体验—涉及→实体 + 幂等 + 枢纽拒绝
kg2 = KnowledgeGraph()
kg2.add_node(Node(id="Activity_digest_t", graph_space="episodic",
                  extra_attrs={"text": "t"}))
res = B.absorb_entity_clues(
    kg2, None, "Activity_digest_t",
    [("Claude Fable 5.2 发布了新模型", "", "http://x/1"),
     ("《黑神话悟空2》公布新预告", "", "http://x/2")],
    fuzzy_match=lambda q: q)
ents = set(res["absorbed"])
check("④a 吸收产出实体", any("Claude" in e for e in ents)
      and any("黑神话" in e for e in ents))
dsts = {e.dst for e in kg2.get_out_edges("Activity_digest_t")}
check("④b 来源边（体验→涉及→实体）：新实体生而不孤",
      any("Claude" in d or "黑神话" in d for d in dsts))
res2 = B.absorb_entity_clues(kg2, None, "Activity_digest_t",
                             [("任意 发布了", "", "")])
check("④c 幂等（absorb_done 哨兵）",
      res2["absorbed"] == [] and "already done" in res2["skipped"])
# 枢纽保护：实体对齐到"用户"→ 拒建涉及边
kg3 = KnowledgeGraph()
kg3.add_node(Node(id="用户", graph_space="semantic"))
kg3.add_node(Node(id="Activity_x", graph_space="episodic", extra_attrs={}))
B.absorb_entity_clues(kg3, None, "Activity_x",
                      [("小王发布新款车型", "", "")],
                      fuzzy_match=lambda q: "用户" if "小王" in q else q)
check("④d 枢纽端点拒建涉及边（10-19 教训沿用）",
      kg3.get_edge("Activity_x", "用户", "涉及") is None)

# ⑤ 独立来源投票
kg4 = KnowledgeGraph()
kg4.add_node(Node(id="特斯拉", graph_space="semantic", confidence=0.5,
                  extra_attrs={"srcs": ["self_search"]}))
v_new = B.bump_src_vote(kg4, "特斯拉", "browse")
v_same = B.bump_src_vote(kg4, "特斯拉", "browse")
check("⑤a 独立新来源才涨置信", v_new is True)
check("⑤b 同源重复不叠（反假证据积累）",
      v_same is False
      and kg4.nodes["特斯拉"].extra_attrs["srcs"].count("browse") == 1)

# ⑥ 孤儿出生救援
kg5 = KnowledgeGraph()
kg5.add_node(Node(id="新词孤岛", graph_space="semantic",
                  label="declarative-semantic"))
kg5.add_node(Node(id="邻近A", graph_space="semantic"))
kg5.add_node(Node(id="邻近B", graph_space="semantic"))
def fake_search(q):
    return [{"node_id": "邻近A", "similarity": 0.61},
            {"node_id": "邻近B", "similarity": 0.55},
            {"node_id": "低相关C", "similarity": 0.20}]
m = B.rescue_orphan_births(kg5, fake_search, "新词孤岛")
check("⑥a 零边孤儿接最近邻弱联想边（低相关被阈值滤）", m == 2)
check("⑥b 边语义标注（初生未验证，weight 0.22）",
      kg5.get_edge("新词孤岛", "邻近A", "联想（初生）") is not None)
# 已有边的既有概念不重复挂同一条
m2 = B.rescue_orphan_births(kg5, fake_search, "新词孤岛")
check("⑥c 幂等：同 relation 已有边不重复（本次仅剩B补挂或0）", m2 <= 1)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
