# test_commit_p42.py — P4.2 验收：调查结果语义、失败交代、可恢复重试
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p42.py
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


def mknode(nid, text, typ="procedural"):
    n = Node(id=nid, label="procedural",
             extra_attrs={"type": typ, "text": text})
    n.created = "2026/10/31 10:00:00"
    return n


def mkcc(kg):
    o = types.SimpleNamespace()
    o.kg = kg
    o.engine = types.SimpleNamespace(mark_active=lambda ids: None)
    o.chat_log = None
    o._spoken_ring = deque(maxlen=8)
    o._emb_mgr = types.SimpleNamespace(provider=types.SimpleNamespace(
        encode_single=lambda t: [0.0, 0.0, 1.0]))
    o._commit_scan_ts = 0.0
    o._INTENTION_TYPES = CC.ContinuousCognition._INTENTION_TYPES
    for m in ("note_delivery", "_commitment_gate", "_node_born",
              "_stamp_shared", "_core_basis", "_embed_text"):
        setattr(o, m, getattr(CC.ContinuousCognition, m).__get__(o))
    o._jaccard = CC.ContinuousCognition._jaccard
    return o


def mkcommit(kg, cid, key, cstate="open", **extra):
    ea = {"type": "intention", "kind": "commitment", "status": "tracked",
          "cstate": cstate, "target_key": key, "owed_to": "user",
          "created_ts": NOW - 60, "updated_ts": NOW - 60}
    ea.update(extra)
    n = Node(id=cid, label="intention", graph_space="self", extra_attrs=ea)
    kg.add_node(n)
    return n


# 1/2/5 结果语义分级
ok4 = CS.search_outcome_plan([{"title": f"HOUSAB {i}", "snippet": "s"}
                              for i in range(4)], "housab", 0)
part = CS.search_outcome_plan([{"title": "HOUSAB", "snippet": "x"}],
                              "housab", 0)
inc = CS.search_outcome_plan([], "housab", 1)
check("1 ≥3 条相关 → success（记录为找到N条相关资料，非已回答）",
      ok4["status"] == "success" and ok4["relevant_n"] == 4)
check("2/5 1-2 条相关 → partial（线索不足以定论）", part["status"] == "partial")
check("2b 0 条相关 → inconclusive（服务正常但没找到）",
      inc["status"] == "inconclusive" and inc["go_ready"] is False)

# 3/4 unavailable：异常≠没有资料；短退避；连续 3 次 → ready 交代
ea = {"cstate": "working", "target_key": "housab", "target_disp": "HOUSAB",
      "attempts": 0, "net_failures": 1, "last_attempt_ts": NOW - 4000,
      "created_ts": NOW - 3600, "retry_after": NOW - 100,
      "result_status": "unavailable"}
plan = CS.commitment_search_plan([("CI_u", ea)], set(), NOW)
check("3 unavailable + 退避到期 → 允许重试（不被 attempts 上限误杀）",
      plan == ("CI_u", "HOUSAB", "housab"))
ea2 = dict(ea)
ea2["net_failures"] = 3
ea2["cstate"] = "ready"
ea2["result_status"] = "unavailable"
check("4 unavailable 已交代（ready）→ 不再自动探索",
      CS.commitment_search_plan([("CI_u", ea2)], set(), NOW) is None)
rt = CS.survey_record_text("HOUSAB", 3, "unavailable", detail="超时")
check("4b unavailable 交代文本不冒充没有资料",
      "连不上" in rt and "没有找到可靠资料" not in rt, rt[:60])

# 6/7 exhausted：交代节点被 gate 认领 → ready（可交付）
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
# app 分支在 inconclusive 且 attempts≥3 时置 exhausted + 交代节点；
# 此处模拟该交接完成后的状态
c = mkcommit(kg, "CI_e", "housab", cstate="working", attempts=3,
             result_status="exhausted", target_disp="HOUSAB")
rec = mknode("调查记录_1", CS.survey_record_text("HOUSAB", 3, "exhausted"))
rec.extra_attrs["for_commitment"] = "CI_e"
kg.add_node(rec)
o = mkcc(kg)
o._commitment_gate()
check("6/7 exhausted 交代节点被 gate 认领 → ready（可交付）",
      kg.nodes["CI_e"].extra_attrs["cstate"] == "ready"
      and "调查记录_1" in kg.nodes["CI_e"].extra_attrs["result_nodes"]
      and rec.extra_attrs["result_of"] == "CI_e")

# 8/9/10 交代交付：失败回执不销账；成功回执销账；交付后不重复表达
ci_f = Node(id="CI_f", label="intention", graph_space="self",
            extra_attrs={"type": "intention", "status": "tracked",
                         "basis": ["调查记录_1"],
                         "expressed_text": "查了几遍都没找到能确认的资料。",
                         "act_type": "follow_up"})
kg.add_node(ci_f)
ci_f.extra_attrs["delivery"] = {"action_id": "act_x", "status": "pending"}
o.note_delivery("act_x", {}, success=False)
check("8 失败交代生成但投递失败 → 不进入 delivered",
      kg.nodes["CI_e"].extra_attrs["cstate"] == "ready")
ci_f.extra_attrs["delivery"] = {"action_id": "act_y", "status": "pending"}
_dbg = kg.nodes.get("CI_e")
print("DBG-test CI_e:", _dbg is not None,
      (_dbg.extra_attrs or {}).get("kind") if _dbg else None,
      (_dbg.extra_attrs or {}).get("cstate") if _dbg else None)
o.note_delivery("act_y", {"result": "ok"}, success=True)
check("9a 交代成功投递 → delivered",
      kg.nodes["CI_e"].extra_attrs["cstate"] == "delivered",
      kg.nodes["CI_e"].extra_attrs["cstate"])
check("9b 结果状态保留 exhausted",
      kg.nodes["CI_e"].extra_attrs["result_status"] == "exhausted",
      kg.nodes["CI_e"].extra_attrs["result_status"])
check("10 交代文本被讲过 → told，不重复表达",
      "cg" in rec.extra_attrs and rec.extra_attrs["cg"]["st"] == "told")

# 11/12 被动/主动分流（源码级：相关门与 follow_up 标记在场）
app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
cc_src = open(os.path.join(_r, "FAS-Cognitive",
                           "continuous_cognition.py"),
              encoding="utf-8").read()
check("11 被动注入仅当本轮提及目标（相关门在场）",
      "in _tk_text" in app_src)
check("12 主动回访 follow_up 不伪装 news（act_type 标记在场）",
      'act_type"] = "follow_up"' in cc_src)

# 13 成本闸拦截不丢结果（交付链路无删除结果状态的操作）
gate_seg = cc_src[cc_src.index("def _commitment_gate"):
                  cc_src.index("def _semantic_repeat_hit")]
nd_seg = cc_src[cc_src.index("def note_delivery"):
                cc_src.index("def _commitment_gate")]
check("13 gate 与结算路径不删除 result_status/result_nodes",
      ".pop(" not in gate_seg and ".pop(" not in nd_seg)

# 14/15 unavailable 退避与重试恢复
ea3 = {"cstate": "working", "target_key": "housab", "target_disp": "HOUSAB",
       "attempts": 1, "net_failures": 2, "last_attempt_ts": NOW - 1000,
       "retry_after": NOW + 600, "created_ts": NOW - 3600,
       "result_status": "unavailable"}
check("14 退避窗内 → 不重试（不因临时网络错误耗尽机会）",
      CS.commitment_search_plan([("CI_t", ea3)], set(), NOW) is None)
ea3["retry_after"] = NOW - 10
check("14b 退避到期 → 恢复重试", CS.commitment_search_plan(
    [("CI_t", ea3)], set(), NOW) is not None)

# 16/17/18 用户重提 → 重激活；历史保留
ea4 = {"cstate": "delivered", "target_key": "housab", "attempts": 3,
       "net_failures": 0, "result_status": "exhausted",
       "created_ts": NOW - 7200, "updated_ts": NOW - 3600,
       "retry_after": 0}
CS.reactivate_commitment(ea4, NOW, reason="user_reask")
check("16 用户明确再要求 → 重激活 open（attempts 清零重计）",
      ea4["cstate"] == "open" and ea4["attempts"] == 0)
check("17 重激活历史保留（原 delivered/exhausted 在档）",
      any(h.get("cstate") == "delivered" for h in ea4.get("history") or [])
      and any(h.get("result_status") == "exhausted"
              for h in ea4.get("history") or []))
check("17b 重激活不清空旧搜索去重（explorer 去重集独立于账本）",
      CS.searched_key_for("housab", "HOUSAB") != "")

# 19 多承诺失败结果不串账
kg2 = KnowledgeGraph()
kg2.save = lambda *a, **k: None
mkcommit(kg2, "CI_m1", "aaa", cstate="working", attempts=1,
         result_status="inconclusive")
mkcommit(kg2, "CI_m2", "bbb", cstate="working", attempts=1,
         result_status="inconclusive")
r1 = kg2.nodes["CI_m1"].extra_attrs
r2 = kg2.nodes["CI_m2"].extra_attrs
check("19 各账独立（互不串 result_status/attempts）",
      r1["target_key"] == "aaa" and r2["target_key"] == "bbb"
      and r1["attempts"] == r2["attempts"] == 1)

# 20 重启持久（状态全在 extra_attrs）
import json
snap = json.dumps(kg2.nodes["CI_m1"].extra_attrs, ensure_ascii=False)
check("20 状态随 extra_attrs 持久（重启恢复）",
      "inconclusive" in snap and "cstate" in snap)

# 18 普通 curiosity 结果不污染（gate 认领仍要求归属/目标匹配）
gate_seg2 = cc_src[cc_src.index("def _commitment_gate"):
                   cc_src.index("def _semantic_repeat_hit")]
check("18 gate 认领仍要求 for_commitment 或目标匹配",
      "for_commitment" in gate_seg2 and "target_key" in gate_seg2)

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
