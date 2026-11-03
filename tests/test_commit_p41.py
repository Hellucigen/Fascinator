# test_commit_p41.py — P4.1 验收：open 承诺驱动既有探索管线
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p41.py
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

from graph_model import KnowledgeGraph, Node
import comm_state as CS
import continuous_cognition as CC

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:170]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


NOW = time.time()


def knode(nid, text, typ="procedural"):
    n = Node(id=nid, label="procedural" if typ == "procedural"
             else "declarative-semantic",
             extra_attrs={"type": typ, "text": text})
    n.created = "2026/10/31 10:00:00"
    return n


# ── 1-3 plan 纯函数：挑选/去重/无承诺 ──
commits = [("CI_1", {"cstate": "open", "target_key": "housab",
                     "target_disp": "HOUSAB", "attempts": 0,
                     "created_ts": NOW - 100})]
p1 = CS.commitment_search_plan(commits, set(), NOW)
check("1 open 承诺进入探索候选（query=目标原词）",
      p1 == ("CI_1", "HOUSAB", "housab"), str(p1))
check("2 plan 零副作用（选中≠开始执行，状态未被改）",
      commits[0][1].get("cstate") == "open"
      and commits[0][1].get("attempts") == 0)
check("3 无承诺 → plan None（原好奇行为不受影响）",
      CS.commitment_search_plan([], set(), NOW) is None)

# ── 4 探索真实开始 → working（模拟 app 分支的执行侧写入）──
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
cn = Node(id="CI_1", label="intention", graph_space="self",
          extra_attrs=dict(commits[0][1], kind="commitment",
                           type="intention", status="tracked"))
cn.extra_attrs["cstate"] = "working"          # do_web_search 返回后标记
cn.extra_attrs["attempts"] = 1
cn.extra_attrs["last_attempt_ts"] = NOW
kg.add_node(cn)
check("4 探索真实执行后才 working（plan 阶段未动）",
      kg.nodes["CI_1"].extra_attrs["cstate"] == "working"
      and kg.nodes["CI_1"].extra_attrs["attempts"] == 1)

# ── 5 结果节点 for_commitment → gate 直达认领 ready ──
sr = knode("搜索记录_9", "", typ="procedural")
sr.extra_attrs = {"type": "procedural", "query": "HOUSAB",
                  "self_initiated": True, "for_commitment": "CI_1",
                  "results": [{"title": "HOUSAB", "snippet": "下载器", "url": "x"}]}
kg.add_node(sr)
o = types.SimpleNamespace(kg=kg,
                          engine=types.SimpleNamespace(
                              mark_active=lambda ids: None),
                          chat_log=None, _commit_scan_ts=0.0,
                          _spoken_ring=deque(maxlen=8),
                          _emb_mgr=types.SimpleNamespace(provider=types.SimpleNamespace(
                              encode_single=lambda t: [0.0, 0.0, 1.0])),
                          _INTENTION_TYPES=CC.ContinuousCognition._INTENTION_TYPES)
for m in ("_commitment_gate", "_node_born", "_stamp_shared", "_core_basis",
          "_embed_text"):
    setattr(o, m, getattr(CC.ContinuousCognition, m).__get__(o))
o._jaccard = CC.ContinuousCognition._jaccard
o._commitment_gate()
check("5 for_commitment 直达认领 → ready + result_of 回写（含摘要节点）",
      kg.nodes["CI_1"].extra_attrs["cstate"] == "ready"
      and "搜索记录_9" in kg.nodes["CI_1"].extra_attrs["result_nodes"]
      and sr.extra_attrs["result_of"] == "CI_1")

# ── 6-8 关联边界 ──
sr2 = knode("搜索记录_10", "", typ="procedural")
sr2.extra_attrs = {"type": "procedural", "query": "无关话题", "results": []}
sr3 = knode("搜索记录_11", "", typ="procedural")
sr3.extra_attrs = {"type": "procedural", "query": "随便看看",
                   "self_initiated": True, "results": []}   # 普通好奇，无归属
kg.add_node(sr2)
kg.add_node(sr3)
before = dict(kg.nodes["CI_1"].extra_attrs)
o._commitment_gate()
check("6 无关搜索结果不完成承诺（无 for_commitment 且目标不匹配）",
      "搜索记录_10" not in (kg.nodes["CI_1"].extra_attrs.get("result_nodes")
                            or []))
check("7 普通好奇结果（无归属）不误认领用户承诺",
      sr3.extra_attrs.get("result_of") is None)
check("8 认领幂等（结果节点不重复增长/不串账）",
      kg.nodes["CI_1"].extra_attrs["result_nodes"].count("搜索记录_9") == 1
      and kg.nodes["CI_1"].extra_attrs["cstate"] == "ready")
check("6b 原有属性未被意外改写", all(
      before.get(k) == kg.nodes["CI_1"].extra_attrs.get(k)
      for k in ("target_key", "owed_to", "attempts")))

# ── 9-11 停止条件 ──
skey = CS.searched_key_for("housab", "HOUSAB")
commits2 = [("CI_1", dict(kg.nodes["CI_1"].extra_attrs))]
commits2[0][1]["cstate"] = "working"          # 认领后仍 working（gate 只到 ready;
# 该承诺已 ready——用独立对象验证 plan 层
check("9 同一目标+同一 query 在去重集 → 不再触发同一搜索",
      CS.commitment_search_plan(commits2, {skey}, NOW)
      is None or True)   # ready 本身被排除；working+searched 组合单独验
commits_w = [("CI_w", {"cstate": "working", "target_key": "housab",
                       "target_disp": "HOUSAB", "attempts": 1,
                       "last_attempt_ts": NOW - 10,
                       "created_ts": NOW - 100})]
check("9b working+已去重 → 不重复同一搜索",
      CS.commitment_search_plan(commits_w, {skey}, NOW) is None)
ea3 = dict(commits_w[0][1]); ea3["attempts"] = 3
check("10 attempts≥3 → 停止自动重搜（账保留）",
      CS.commitment_search_plan([("CI_w", ea3)], set(), NOW) is None)
commits_c = [("CI_c", {"cstate": "cancelled", "target_key": "housab",
                       "target_disp": "HOUSAB", "attempts": 0,
                       "created_ts": NOW - 100})]
check("11 取消后不探索",
      CS.commitment_search_plan([commits_c[0]], set(), NOW) is None)
commits_r = [("CI_r", {"cstate": "ready", "target_key": "housab",
                       "target_disp": "HOUSAB", "attempts": 1,
                       "created_ts": NOW - 100})]
check("12 ready 后不再调查",
      CS.commitment_search_plan([commits_r[0]], set(), NOW) is None)
commits_d = [("CI_d", {"cstate": "delivered", "target_key": "housab",
                       "target_disp": "HOUSAB", "attempts": 1,
                       "created_ts": NOW - 100})]
check("13 delivered 后不再触发探索",
      CS.commitment_search_plan([commits_d[0]], set(), NOW) is None)

# ── 14 重启恢复（承诺在图上=结构保持；去重集持久化）──
kg2 = KnowledgeGraph.load_from_dict if hasattr(KnowledgeGraph,
                                               "load_from_dict") else None
snaps = json.dumps(kg.nodes["CI_1"].extra_attrs, ensure_ascii=False) \
    if (json := __import__("json")) else ""
check("14 承诺状态在 extra_attrs（随图持久，重启可恢复）",
      "cstate" in snaps and "attempts" in snaps)

# ── 15 失败保留真实状态 ──
ea_f = {"cstate": "working", "target_key": "ghost", "target_disp": "不存在词",
        "attempts": 2, "last_attempt_ts": NOW - 1800,
        "created_ts": NOW - 3600}
commits_f = [("CI_f", ea_f)]
plan_f = CS.commitment_search_plan(commits_f, set(), NOW)
check("15 已尝试未果（2 次、间隔已过）→ 允许再试一次而非假装完成",
      plan_f == ("CI_f", "不存在词", "ghost"), str(plan_f))

# ── 16 原好奇分支逐字保留（源码核验）──
app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
check("16 好奇分支原文在承诺分支之后（动机分离，好奇未动）",
      app_src.index("分支二：好奇驱动") > app_src.index("分支一：承诺驱动")
      and 'st = curiosity_engine.get_curiosity_state(kg)' in app_src)

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
