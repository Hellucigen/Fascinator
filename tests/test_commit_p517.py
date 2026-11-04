# test_commit_p517.py — P5.17 S1a/S1b/S2 单元：主体事实与认识状态
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p517.py
import os
import sys
import types
import tempfile

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node
from capability_registry import CapabilityRegistry, CAPABILITY_STATUS
import continuous_cognition as CC
from cognitive_context import render_self_facts, compile_for_language

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:150]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


# ── 夹具：小图 + 能力属性 + 桩 cc ──
def _mk_cc(life_events=None, chat_rows=None):
    kg = KnowledgeGraph()
    kg.save = lambda *a, **k: None
    kg.add_node(Node(id="Self", weight=1.0, label="self",
                     graph_space="self", extra_attrs={}))
    tmp = tempfile.mktemp(suffix=".json")
    reg = CapabilityRegistry(path=tmp)
    reg.set_graph(kg)
    reg.ensure_self_attributes()
    cc = types.SimpleNamespace(kg=kg, _emb_mgr=None, timeline=None,
                               chat_log=None, config={})
    if chat_rows is not None:
        cc.chat_log = types.SimpleNamespace(
            recent=lambda n=200: chat_rows)
    le = life_events if life_events is not None else []
    cc._life_events = lambda *a, **k: list(le)
    cc._action_truth_lines = types.MethodType(
        CC.ContinuousCognition._action_truth_lines, cc)
    cc.derive_self_facts = types.MethodType(
        CC.ContinuousCognition.derive_self_facts, cc)
    return cc, kg, tmp


# ── S1a：主体属性 ──
check("S1a-1 impossible 状态已入枚举且区别于 missing",
      "impossible" in CAPABILITY_STATUS and "missing" in CAPABILITY_STATUS
      and CAPABILITY_STATUS["impossible"] != CAPABILITY_STATUS["missing"])
cc, kg, tmp = _mk_cc()
hpb = None
for n in kg.nodes.values():
    if (n.extra_attrs or {}).get("capability_id") == "has_physical_body":
        hpb = n
check("S1a-2 has_physical_body 同步为图节点且 status=impossible",
      hpb is not None and hpb.extra_attrs.get("status") == "impossible")
check("S1a-3 经接口交互能力=acquired（有接口≠有身体，非一刀切禁）",
      any((n.extra_attrs or {}).get("capability_id") == "interface_perception"
          and (n.extra_attrs or {}).get("status") == "acquired"
          for n in kg.nodes.values()))
# 二次调用幂等（不重复、不覆盖已存在）
before = len(kg.nodes)
cc2 = CapabilityRegistry(path=tmp)
cc2.set_graph(kg)
cc2.ensure_self_attributes()
check("S1a-4 二次 ensure 不重复建节点", len(kg.nodes) == before)
os.remove(tmp)

# ── S1b：六类场景派生 ──
# A 身体
cc, kg, tmp = _mk_cc()
fa = cc.derive_self_facts("你刚吃了啥")
check("A 身体问题→检索到无身体且 status=not_applicable",
      any(f["category"] == "capability" and f["status"] == "not_applicable"
          for f in fa), str([f["status"] for f in fa]))
# B 兴趣无记录→unknown（非 known_false），兴趣不升经历
kg.add_node(Node(id="杀戮尖塔", weight=0.5, label="declarative-semantic",
                 graph_space="semantic",
                 extra_attrs={"type": "preference", "text": "卡牌肉鸽游戏"}))
fb = cc.derive_self_facts("你今天玩杀戮尖塔了吗")
check("B 兴趣命中→experience 状态 unknown（绝不 known_false）",
      any(f["category"] == "experience" and f["status"] == "unknown"
          for f in fb))
check("B 兴趣被标 knowledge 不升 experience",
      any(f["category"] == "knowledge" for f in fb)
      and not any(f["category"] == "experience" and f["status"] == "known_true"
                  for f in fb))
# C 真实经历→known_true（记录就在今天）
import time as _t0
_today = _t0.strftime("%m-%d", _t0.localtime())
cc, kg, tmp = _mk_cc(life_events=["- %s 13:00 我执行 sts2_run：杀戮尖塔 赢" % _today])
fc = cc.derive_self_facts("你今天玩杀戮尖塔了吗")
check("C 有今天的行动记录→experience known_true（不误伤真回忆）",
      any(f["category"] == "experience" and f["status"] == "known_true"
          for f in fc), str([f["status"] for f in fc]))
# C2 时间范围：只有更早记录、问"今天"→unknown（旧记录不冒充今天）
import time as _t
_old = "%s" % _t.strftime("%m-%d 13:00", _t.localtime(_t.time() - 20 * 86400))
cc, kg, tmp = _mk_cc(life_events=["- %s 我玩了杀戮尖塔2：输了" % _old])
fc2 = cc.derive_self_facts("你今天玩杀戮尖塔了吗")
check("C2 旧记录+问今天→无 known_true 今天经历",
      not any(f["category"] == "experience" and f["status"] == "known_true"
              for f in fc2), str([f["status"] for f in fc2]))
check("C2 旧记录+问今天→给出 unknown 时间范围提示",
      any(f["category"] == "experience" and f["status"] == "unknown"
          and "今天" in f["text"] for f in fc2))
os.remove(tmp)
# D 用户经历→subject=user，不转 self
cc, kg, tmp = _mk_cc(chat_rows=[{"user_input": "我昨天去了东京",
                                 "time": "2026-11-03T10:00:00"}])
fd = cc.derive_self_facts("你昨天去了哪里")
check("D 用户经历 subject=user（绝不归 self 为亲历）",
      any(f["subject"] == "user" and f["category"] == "user_report"
          for f in fd))
check("D 无 self|experience|known_true 误归属",
      not any(f["subject"] == "self" and f["category"] == "experience"
              and f["status"] == "known_true" for f in fd))
# E/F 想象：不拦假设（derive 只给事实，不产出禁令；has_physical_body 在场即可）
fe = cc.derive_self_facts("如果你有身体最想吃什么")
check("E/F 想象问题仍检索到身体属性（供模型据此想象，不硬拦）",
      any(f["category"] == "capability" for f in fe))
os.remove(tmp)

# ── S2：渲染 + 三路径注入 ──
blk = render_self_facts(fa)
check("S2-1 render_self_facts 生成结构化块（含 subject|category|status）",
      "关于我自己的事实" in blk and "not_applicable" in blk)
check("S2-2 空事实→空块（不注入噪声）", render_self_facts([]) == "")
# compile_for_language L1/L2 透传 self_facts
_ctx = {"self_facts": fa, "perception": {}, "state": {}, "memory": {},
        "motivation": {}, "decision": {}, "evidence": {}, "constraints": []}
_l1 = compile_for_language(_ctx, path="L1")
_l2 = compile_for_language(_ctx, path="L2")
check("S2-3 L1 编译含 self_facts 块",
      isinstance(_l1.get("self_facts"), str) and "not_applicable" in _l1["self_facts"])
check("S2-4 L2 编译含 self_facts 块",
      isinstance(_l2.get("self_facts"), str) and "not_applicable" in _l2["self_facts"])
# 主动 render_cognitive_state 含 self_facts 段
cc, kg, tmp = _mk_cc()
_ctx_txt = CC.render_cognitive_state(kg, ci=None, self_facts=fa)
check("S2-5 主动 render 含'关于我自己的事实'段",
      "关于我自己的事实" in _ctx_txt)
_ctx_none = CC.render_cognitive_state(kg, ci=None, self_facts=[])
check("S2-6 无 self_facts 时不注入该段（可关/空即无）",
      "关于我自己的事实" not in _ctx_none)
os.remove(tmp)

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
