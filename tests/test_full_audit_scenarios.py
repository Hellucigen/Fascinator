# -*- coding: utf-8 -*-
"""全面审计补充场景（2026-11-12）：审计任务书 §三 的 1/2/4/5 场景实测
（3/6/7/8 已由既有测试覆盖：comm_state 冲突/E1 commitment/B1 duplicate/
hotgap 判定表）。每个场景记录实际经过的闸与最终结果。零 LLM 零生产。"""
import sys, os, time, json
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from continuous_cognition import ContinuousCognition
from graph_model import KnowledgeGraph, Node, Edge
from chat_log import ChatLog

PASS = json.dumps({"claims": [{"s": "x", "kind": "inner",
                               "source": None, "grounded": True}],
                   "verdict": "pass"}, ensure_ascii=False)

class NLP:
    def __init__(self):
        self.audit_calls = 0
    @property
    def chat_llm(self):
        return self._c
    def system_prompt(self, name):
        return "T"
    def _c(self, msgs):
        t = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if "事实核查器" in t:
            self.audit_calls += 1
            return type("R", (), {"content": PASS, "response_metadata":
                                  {"finish_reason": "stop"}})()
        return type("R", (), {"content": "今天刷到个帖子，topicX 的说法挺有意思的。",
                              "response_metadata": {"finish_reason": "stop"}})()

def make():
    kg = KnowledgeGraph()
    cl = ChatLog(path=os.path.join(os.getcwd(), "data",
                                   f"cl_{time.time_ns()}.json"))
    cl.record(user_input="探针", system_response="回")
    cfg = {"citation_ledger_enabled": True, "grounded_voice": True,
           "expression_dedup_window_s": 3,
           "continuous_cognition": {"citation_ledger_enabled": True,
                                    "expression_audit_enabled": True}}
    return ContinuousCognition(kg, None, None, None, cfg,
                               chat_log=cl, channels=[])

cc = make()
kg = cc.kg
for nid in ("用户", "Self", "特斯拉", "新观点料", "修正证据"):
    kg.add_node(Node(id=nid, graph_space="semantic", activation=1.1))

calls = []
_o = cc._log_express_eval
cc._log_express_eval = lambda ci, ev, now: (
    calls.append((ci.id[-6:], ev.get("verdict"), ev.get("reason"))),
    _o(ci, ev, now))[1]

NOW = time.time()
def mk_on(ccx, basis, born=1.0):
    kgx = ccx.kg
    n = Node(id=f"CI_A_{time.time_ns()}", weight=0.5, label="intention",
             graph_space="self",
             extra_attrs={"type": "communication_intention",
                          "kind": "communication", "status": "ready",
                          "activation": 0.9, "score": 0.9,
                          "rehearsal_base": 0.9, "basis": list(basis),
                          "goal": None, "illocutionary_act": None,
                          "dialogue_act": None,
                          "reply_goal": "share_related_knowledge",
                          "explain": {}, "created": "t", "born_ts": born,
                          "last_change_ts": born, "born_pulse": 1})
    kgx.add_node(n)
    return n

def mk(basis, born=1.0):
    n = Node(id=f"CI_A_{time.time_ns()}", weight=0.5, label="intention",
             graph_space="self",
             extra_attrs={"type": "communication_intention",
                          "kind": "communication", "status": "ready",
                          "activation": 0.9, "score": 0.9,
                          "rehearsal_base": 0.9, "basis": list(basis),
                          "goal": None, "illocutionary_act": None,
                          "dialogue_act": None,
                          "reply_goal": "share_related_knowledge",
                          "explain": {}, "created": "t", "born_ts": born,
                          "last_change_ts": born, "born_pulse": 1})
    kg.add_node(n)
    return n

# ── 场景 1：无新材料 → 同 basis 新 CI（生产的复读实体）→ 压制 ──
cc.nlp = NLP()
S1 = mk(["特斯拉"])
r = cc._express(S1)
cc._stamp_shared(S1, NOW)             # 送达回执语义：材料节点盖戳
check("场景1-预 S1 表达成功且材料盖戳",
      r is True and float((kg.get_node("特斯拉").extra_attrs or {})
                          .get("last_shared_ts") or 0) > 0)
S1b = mk(["特斯拉"], born=NOW + 5)    # 同 basis 新 CI（剪枝后复活形态）
r1 = cc._evaluate_expression_v2(NOW + 10, True, 0)
v1 = [c for c in calls if c[0] == S1b.id[-6:]]
check("场景1 无新材料 → duplicate_recent 压制（不重播旧话）",
      v1 and v1[-1][1] == "suppress")

# ── 场景 2：同一材料产生新的观点（新料入 basis）────────────
S2 = mk(["特斯拉", "新观点料"], born=NOW + 15)   # 新观点料未分享=新原料
r2 = cc._evaluate_expression_v2(NOW + 20, True, 0)
v2r = [c for c in calls if c[0] == S2.id[-6:]]
check("场景2 同材料新观点 → 放行（新原料=延伸不是复读）",
      v2r and v2r[-1][1] == "express")

# ── 场景 4：已表达观点被新证据修正 ─────────────────────────
kg.get_node("特斯拉").extra_attrs["last_shared_ts"] = NOW - 50
kg.get_node("特斯拉").extra_attrs["last_shared_goal"] =     "share_related_knowledge"
kg.get_node("特斯拉").extra_attrs["born_ts"] = NOW - 10   # 分享后材料更新
S4 = mk(["特斯拉"], born=NOW + 25)
r4 = cc._evaluate_expression_v2(NOW + 30, True, 0)
v4 = [c for c in calls if c[0] == S4.id[-6:]]
check("场景4 分享后材料自我更新 → _has_new_evidence 放行（修正可表达）",
      v4 and v4[-1][1] == "express")

# ── 场景 5：长时间独处（独立实例：无任何新输入、无 EXPRESSED 干扰）─
cc5 = make()
S5 = mk_on(cc5, ["用户"])
_calls5 = []
_o5 = cc5._log_express_eval
cc5._log_express_eval = lambda ci, ev, now: (
    _calls5.append((ci.id[-6:], ev.get("verdict"), ev.get("reason"))),
    _o5(ci, ev, now))[1]
r5 = cc5._evaluate_expression_v2(NOW + 40, True, 0)
v5 = [c for c in _calls5 if c[0] == S5.id[-6:]]
check("场景5 纯枢纽/自述独处 → hub_only defer（安静是设计）",
      r5[0] is None and v5 and v5[-1][2] == "hub_only_basis")

# ── 交叉验证：defer/suppress 冷却键互不污染（全场景汇总）───
crossed = [n for n in kg.nodes.values()
           if (n.extra_attrs or {}).get("last_defer_ts")
           and (n.extra_attrs or {}).get("last_suppress_ts")]
check("交叉 无念头同时带 defer+suppress 双戳（键隔离在真实池成立）",
      not crossed)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
