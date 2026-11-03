# test_commit_p58.py — P5.8 层3方案b 验收：调查记录→概念 挂接（内源复活路）
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p58.py
import os
import sys
import time
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node, Edge
import continuous_cognition as CC

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:170]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


def mkcc(kg, saves):
    o = types.SimpleNamespace()
    o.kg = kg
    o.engine = types.SimpleNamespace(mark_active=lambda ids: None)
    o._save_fn = lambda: saves.append(1)
    o._commitment_enrich = CC.ContinuousCognition._commitment_enrich.__get__(o)
    return o


def setup(title):
    """承诺 CI + 带结果的搜索记录（enrich 的最小真实输入形态）。"""
    kg = KnowledgeGraph()
    c = Node(id="CI_t", label="intention", graph_space="self",
             extra_attrs={"type": "intention", "kind": "commitment",
                          "cstate": "working", "target_key": "氦闪",
                          "target_disp": "氦闪"})
    kg.add_node(c)
    sr = Node(id="搜索记录_1", label="procedural",
              extra_attrs={"type": "procedural", "query": "氦闪",
                           "results": [{"title": title,
                                        "snippet": "氦闪是红巨星表面的热核爆炸"
                                                   "现象，会突然增亮。",
                                        "url": "http://e"}]})
    kg.add_node(sr)
    c.extra_attrs["result_nodes"] = ["搜索记录_1"]
    return kg, c


# ── a 首轮：概念+摘要出生，记录-[关于0.5]→概念 挂接 ──
kg, c = setup("氦闪之谜_百科")
saves = []
mkcc(kg, saves)._commitment_enrich([(c, dict(c.extra_attrs))])
rec = next((x for x in c.extra_attrs.get("result_nodes") or []
            if str(x).startswith("调查记录_")), None)
link = kg.get_edge(rec, "氦闪之谜", "关于") if rec else None
check("a1 首轮建摘要节点", rec is not None)
check("a2 概念挂上调查记录（0.5 关于边，cognitive_relation）",
      link is not None and abs(link.weight - 0.5) < 1e-6
      and link.relation_category == "cognitive_relation",
      str(link.__dict__)[:150] if link else "no edge")
check("a3 关键写入落盘（save 被调）", len(saves) >= 1)

# ── b 后续轮：摘要已在→不重建；新概念挂既有记录 ──
kg2, c2 = setup("氦闪假说_科普")
kg2.add_node(Node(id="调查记录_9", label="declarative-episodic",
                  graph_space="semantic",
                  extra_attrs={"type": "activity_experience",
                               "text": "调查「氦闪」：找到 1 条相关资料。",
                               "for_commitment": "CI_t"}))
kg2.nodes["CI_t"].extra_attrs["result_nodes"].append("调查记录_9")
saves2 = []
mkcc(kg2, saves2)._commitment_enrich([(c2, dict(c2.extra_attrs))])
check("b1 已有摘要不重建（result_nodes 不新增调查记录）",
      sum(1 for x in c2.extra_attrs["result_nodes"]
          if str(x).startswith("调查记录_")) == 1)
check("b2 新概念挂既有记录",
      kg2.get_edge("调查记录_9", "氦闪假说", "关于") is not None)

# ── c 幂等：重复 enrich 不产生平行边（get_edge 命中即跳） ──
n_before = len(kg2.edges)
mkcc(kg2, saves2)._commitment_enrich([(c2, dict(c2.extra_attrs))])
check("c1 再跑一遍不加重复边", len(kg2.edges) == n_before,
      f"{n_before}→{len(kg2.edges)}")

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
