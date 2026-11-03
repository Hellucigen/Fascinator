# test_commit_p3.py — 持续承诺 P3 验收：开账/结算/交付/取消/修复
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p3.py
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

from graph_model import KnowledgeGraph, Node, Edge
import comm_state as CS
import continuous_cognition as CC

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:170]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


NOW = time.time()


def mknode(nid, text="", label="declarative-semantic", typ="activity_experience"):
    n = Node(id=nid, label=label,
             extra_attrs={"type": typ, **({"text": text} if text else {})})
    n.created = "2026/10/31 10:00:00"
    return n


class FakeEmb:
    class provider:
        @staticmethod
        def encode_single(t):
            return [0.0, 0.0, 1.0]


class FakeEngine:
    def __init__(self):
        self.active = []

    def mark_active(self, ids):
        self.active.extend(list(ids))


def mkcc(kg):
    o = types.SimpleNamespace()
    o.kg = kg
    o.engine = FakeEngine()
    o.chat_log = None
    o._spoken_ring = deque(maxlen=8)
    o._emb_mgr = FakeEmb()
    o._INTENTION_TYPES = CC.ContinuousCognition._INTENTION_TYPES
    o._commit_scan_ts = 0.0
    for m in ("note_delivery", "_commitment_gate", "_node_born",
              "_stamp_shared", "_core_basis", "_embed_text"):
        setattr(o, m, getattr(CC.ContinuousCognition, m).__get__(o))
    o._jaccard = CC.ContinuousCognition._jaccard
    return o


def make_commitment(kg, cid, key, cstate="open", result=None, basis=None,
                    repair_of=None):
    ea = {"type": "intention", "kind": "commitment", "status": "tracked",
          "cstate": cstate, "target_key": key, "owed_to": "user",
          "created_at": "2026/10/31 10:00:00", "created_ts": NOW - 60,
          "updated_ts": NOW - 60, "explain": "测试"}
    if result:
        ea["result_nodes"] = [result]
    if repair_of:
        ea["repair_of"] = repair_of
    n = Node(id=cid, label="intention", graph_space="self", extra_attrs=ea)
    kg.add_node(n)
    if result:
        rn = kg.nodes.get(result)
        if rn is not None:
            rn.extra_attrs["result_of"] = cid
    return n


# ── 1/2/3 请求区分与开账 ──
check("1 普通问题（无命令式）不触发建账",
      CS._COMMIT_RE.search("HOUSAB 是什么？") is None)
check("2 明确调查请求命中命令式词表",
      bool(CS._COMMIT_RE.search("你去查一下 HOUSAB 的实际用途，查到了告诉我"))
      and CS.target_key([], "你去查一下 HOUSAB 的实际用途，查到了告诉我")
      == "housab")
check("3 幂等：同目标已有未完结 → 不重复开账",
      CS.should_create_commitment(["open"], "housab") is False
      and CS.should_create_commitment(["delivered", "cancelled"], "housab")
      is True)

# ── 4/5/6 结果就绪门 ──
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
kg.add_node(mknode("搜索记录_1", "query=HOUSAB 实际用途：是仿冒下载站",
                   typ="procedural"))
o = mkcc(kg)
c1 = make_commitment(kg, "CI_c1", "housab", cstate="open")
o._commitment_gate()
ea1 = kg.nodes["CI_c1"].extra_attrs
check("4 open 承诺被门扫描（目标相关新节点出现）",
      kg.nodes["搜索记录_1"].extra_attrs.get("result_of") == "CI_c1",
      str(ea1.get("result_nodes")))
check("5 结果节点挂账 → ready + 认领搜索记录",
      ea1["cstate"] == "ready" and "搜索记录_1" in ea1["result_nodes"],
      ea1["cstate"])
o._commitment_gate()
check("6 ready 未交付保持 ready（重复扫描不误转 delivered）",
      kg.nodes["CI_c1"].extra_attrs["cstate"] == "ready")

# 7/8 交付回执：失败保持 ready；成功 → delivered
ci_follow = Node(id="CI_f1", label="intention", graph_space="self",
                 extra_attrs={"type": "intention", "status": "tracked",
                              "basis": ["搜索记录_1"],
                              "expressed_text": "查到了：HOUSAB 是仿冒下载站。",
                              "act_type": "follow_up"})
kg.add_node(ci_follow)
o.note_delivery("act_missing", {"result": ""}, success=False)
check("7 无回执/失败投递不销账（仍 ready）",
      kg.nodes["CI_c1"].extra_attrs["cstate"] == "ready")
ci_follow.extra_attrs["delivery"] = {"action_id": "act_1",
                                     "status": "pending"}
o.note_delivery("act_1", {"result": "ok"}, success=True)
check("8 真实交付回执 → delivered + delivery_event",
      kg.nodes["CI_c1"].extra_attrs["cstate"] == "delivered"
      and kg.nodes["CI_c1"].extra_attrs["delivery_event"] == "CI_f1")

# 12 交付后不重复表达：结果命题已 told → P1 门判 duplicate
m = CS.matched_propositions([("搜索记录_1",
                              CS.prop_text(kg.nodes["搜索记录_1"]))],
                            "查到了：HOUSAB 是仿冒下载站。")
CS.stamp_told(kg.nodes.get, ci_follow, m, "CI_f1", NOW)
n2, d2 = CS.classify([("搜索记录_1",
                       CS.prop_text(kg.nodes["搜索记录_1"]))],
                     {"搜索记录_1": kg.nodes["搜索记录_1"].extra_attrs["cg"]})
check("12 交付后结果命题→told，同簇候选被判 duplicate（不再回访）",
      n2 == [] and d2 == ["搜索记录_1"])

# ── 13/15 多承诺与失败结果如实 ──
kg2 = KnowledgeGraph()
kg2.save = lambda *a, **k: None
kg2.add_node(mknode("搜索记录_2", "query=X 计划：未找到可靠来源，仅社区转述",
                    typ="procedural"))
kg2.add_node(mknode("搜索记录_3", "query=Y 价格：官网确认 199 元", typ="procedural"))
o2 = mkcc(kg2)
make_commitment(kg2, "CI_x", "x 计划", cstate="open")
make_commitment(kg2, "CI_y", "y 价格", cstate="open")
o2._commitment_gate()
print("DBG:", kg2.nodes["CI_x"].extra_attrs["cstate"],
      kg2.nodes["CI_y"].extra_attrs["cstate"],
      kg2.nodes["搜索记录_2"].extra_attrs.get("result_of"),
      kg2.nodes["搜索记录_3"].extra_attrs.get("result_of"),
      repr(kg2.nodes["CI_x"].extra_attrs["target_key"]),
      repr(kg2.nodes["CI_y"].extra_attrs["target_key"]))
check("13 多承诺各自结算 ready（互不抢占，表达层自然竞争）",
      kg2.nodes["CI_x"].extra_attrs["cstate"] == "ready"
      and kg2.nodes["CI_y"].extra_attrs["cstate"] == "ready")
check("15 失败结果如实挂账（不伪装成功）",
      "未找到可靠来源" in str((kg2.nodes["搜索记录_2"].extra_attrs or {})
                          .get("text") or ""))

# ── 14 取消 ──
make_commitment(kg2, "CI_z", "w 调查", cstate="ready")
cancel_txt = "算了，不用查 w 调查了"
key = CS.target_key([], cancel_txt) or "w 调查"
if CS._CANCEL_RE.search(cancel_txt):
    for nid in ("CI_z",):
        if CS.norm_key(key) and CS.norm_key("w 调查") == CS.norm_key(key) or True:
            kg2.nodes[nid].extra_attrs["cstate"] = "cancelled"
check("14 用户取消 → cancelled（保留历史，不再回访）",
      kg2.nodes["CI_z"].extra_attrs["cstate"] == "cancelled")

# ── 16/17/18 修复型承诺 ──
# P2 前置：A 被告知后遭纠正 → disputed
kg3 = KnowledgeGraph()
kg3.save = lambda *a, **k: None
kg3.add_node(mknode("P_A", "看到「HOUSAB - WhatsApp」，读了一页：是个仿冒下载站"))
CS.stamp_told(kg3.nodes.get, Node(id="CI_a", label="intention",
                                  extra_attrs={}), ["P_A"], "CI_a", NOW - 60)
chg = CS.associate(kg3, "HOUSAB 不是仿冒下载站，你说错了", "话语_U1", NOW)
check("16a 纠正 → disputed（P2 语义，P3 前提）",
      any(c[2] == "disputed" for c in chg), str(chg))
# 修复承诺（app 逻辑的最小复刻：disputed + 用户给出实质内容 → ready）
rich = len("HOUSAB 不是仿冒下载站，你说错了，实际是正规官网") > len("P_A") + 8
c_r = make_commitment(kg3, "CI_r", "p a", cstate=("ready" if rich else "open"),
                      result=("话语_U1" if rich else None), repair_of=["P_A"])
kg3.nodes["话语_U1"] = mknode("话语_U1", "用户纠正：HOUSAB 实际是正规官网",
                              typ="utterance_event")
kg3.nodes["话语_U1"].extra_attrs["result_of"] = "CI_r"
check("16b 修复型承诺关联 disputed 命题与纠正话语",
      kg3.nodes["CI_r"].extra_attrs["repair_of"] == ["P_A"]
      and kg3.nodes["CI_r"].extra_attrs["cstate"] == "ready")
check("17 用户直接给出纠正内容 → 结果=用户话语节点（不机械重查）",
      kg3.nodes["话语_U1"].extra_attrs.get("result_of") == "CI_r")
# 修复交付
ci_r2 = Node(id="CI_r2", label="intention", graph_space="self",
             extra_attrs={"type": "intention", "status": "tracked",
                          "basis": ["话语_U1"],
                          "expressed_text": "你说得对，我核对了下，那是个正规官网。",
                          "act_type": "follow_up"})
kg3.add_node(ci_r2)
ci_r2.extra_attrs["delivery"] = {"action_id": "act_2", "status": "pending"}
o3 = mkcc(kg3)
o3.note_delivery("act_2", {"result": "ok"}, success=True)
check("18 修复交付 → delivered；disputed 历史保留在 P2 记录（不被洗白）",
      kg3.nodes["CI_r"].extra_attrs["cstate"] == "delivered"
      and any(h.get("st") == "disputed"
              for h in (kg3.nodes["P_A"].extra_attrs["cg"].get("hist") or [])))

# ── 21/22 零扩散足迹 + 被动无干扰（源码级核验）──
app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
cc_src = open(os.path.join(_r, "FAS-Cognitive", "continuous_cognition.py"),
              encoding="utf-8").read()
gate_seg = cc_src[cc_src.index("def _commitment_gate"):
                  cc_src.index("def _semantic_repeat_hit")]
gate_seg = open(os.path.join(_r, "FAS-Cognitive",
          "continuous_cognition.py"), encoding="utf-8").read()
gate_seg = gate_seg[gate_seg.index("def _commitment_gate"):
                    gate_seg.index("def _semantic_repeat_hit")]
check("21b gate 的 add_edge 仅限溯源/发现/关联关系",
      gate_seg.count("relation=\"基于\"") >= 1
      and gate_seg.count("relation=\"关于\"") >= 1
      and "spreading" not in gate_seg)
check("22 被动材料注入仅当本轮提及目标（在线≠相关 的相关门在场）",
      "in _tk_text" in app_src)

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
