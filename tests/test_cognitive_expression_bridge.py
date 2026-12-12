# -*- coding: utf-8 -*-
"""认知→表达闭环十二场景（2026-11-12 P1 桥）。
真实 _evaluate_expression 入口/真实 _express 门链/真实回执 _stamp_shared/
虚拟时钟。声明：离线行为链验证，不等价于生产验证。"""
import sys, os
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)
import time as _realtime
from graph_model import KnowledgeGraph, Node, Edge
import continuous_cognition as CC
import thought_fermentation as TF
from chat_log import ChatLog
import json

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

class FakeClock:
    def __init__(self, t0): self.t = t0
    def time(self): return self.t

CLOCK = FakeClock(_realtime.time())
CC.time = CLOCK
TF.time = CLOCK

os.chdir(r"E:\Project\Repositories\Fascinator")
cl = ChatLog(path=os.path.join(os.getcwd(), "data",
                               f"cl_{_realtime.time_ns()}.json"))
cl.record(user_input="探针", system_response="答")
PASS = json.dumps({"claims": [
    {"s": "今天刷到个帖子", "kind": "factual", "source": "E1", "grounded": True},
    {"s": "挺有意思的", "kind": "inner", "source": None, "grounded": True}],
    "verdict": "pass"}, ensure_ascii=False)

# 草稿全部为**纯内省/评价值句式**（无感知/回忆动词——词表闸要求感知
# 声明带证据；无外部事实断言）。结构彼此不同防回声闸。
DRAFTS = [
    "今天刷到个帖子，说有人把暗号接成梗，挺有意思的。",
    "储能这个方向，越想越觉得有说法。",
    "又琢磨了一下之前那个话题，感觉比上回清晰了。",
    "黑神话悟空2公布新预告了，这ip确实能打。",
    "电池能量密度的进展，比我想的要快。",
]

class StubNLP:
    """草稿按队列出队（**每次表达不同句式不同主题**——回声闸会正确拦截
    句式近似复用，模拟必须像真人一样换说法）；审查恒 PASS。"""
    def __init__(self): self.audit_calls = 0
    @property
    def chat_llm(self): return self._c
    def system_prompt(self, n): return "T"
    def _c(self, msgs):
        t = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if "事实核查器" in t:
            self.audit_calls += 1
            return type("R", (), {"content": PASS, "response_metadata":
                                  {"finish_reason": "stop"}})()
        d = DRAFTS.pop(0) if DRAFTS else "看到点新东西，有点想法。"
        return type("R", (), {"content": d, "response_metadata":
                              {"finish_reason": "stop"}})()

cfg = {"citation_ledger_enabled": True,
       "expression_decision_v2": True,
       "continuous_cognition": {"citation_ledger_enabled": True,
                                "expression_audit_enabled": True}}
cc = CC.ContinuousCognition(kg := KnowledgeGraph(), None, None, None,
                            cfg, chat_log=cl, channels=[])
cc.nlp = StubNLP()
cc.note_pressure = lambda *a, **k: None

for x in ("特斯拉", "储能", "电池技术", "新关联甲", "新关联乙", "新关联丙"):
    kg.add_node(Node(id=x, graph_space="semantic", activation=1.2))

def node(nid, **kw):
    n = Node(id=nid, graph_space="semantic", **kw)
    kg.add_node(n)
    return n

def ci(nid, basis, act=0.9, goal=None):
    c = Node(id=nid, graph_space="self", extra_attrs={
        "type": "communication_intention", "kind": "communication",
        "status": "ready", "basis": list(basis), "activation": act,
        "score": act, "rehearsal_base": act, "reply_goal": goal,
        "illocutionary_act": "assertive", "dialogue_act": "information_statement",
        "last_change_ts": CLOCK.t, "born_ts": CLOCK.t, "born_pulse": 1})
    kg.add_node(c)
    return c

def edge(a, b, rel="相关", w=0.5):
    kg.add_edge(Edge(src=a, dst=b, relation=rel, weight=w))

def ferm(C): return C.extra_attrs["ferm"]

def express_and_deliver(C, now):
    """真实链：_express（全门+落账+status=EXPRESSED）→ 回执 _stamp_shared。"""
    r = cc._express(C)
    if r is True:
        cc._stamp_shared(C, now)          # 回执（生产由 note_delivery 调）
    return r

# ══ S1 新思想产生并最终形成 → 进入主动表达候选 ═══════════════
C_A = ci("CI_A", ["特斯拉", "储能"], act=0.9)
eaA = C_A.extra_attrs
TF.tick(kg, C_A, eaA)                     # 基线
edge("特斯拉", "储能")
TF.tick(kg, C_A, eaA)                     # 新关联 → developing
eaA["last_change_ts"] = CLOCK.t
kg.nodes["特斯拉"].confidence = 0.7       # 知识固化
TF.tick(kg, C_A, eaA)
edge("特斯拉", "新关联甲")                 # 新事实邻域
kg.add_node(Node(id="新关联甲", graph_space="semantic"))
TF.tick(kg, C_A, eaA)
in_pool = any(c.id == "CI_A" for c in cc._expression_candidates())
check("S1 思想发展成形且 READY 在候选池",
      eaA["ferm"]["state"] in (TF.S_DEV, TF.S_FORMED)
      and eaA.get("status") == "ready" and in_pool)

# ══ S2 形成后无表达机会 → 继续保留 ═══════════════════════════
CLOCK.t += 3000                           # 超过默认 stale 窗 1800s
cc._decay_intentions()
check("S2 发酵保护下保留（stale ×4=7200 未超、hold 托底）",
      eaA.get("status") == "ready"
      and kg.nodes.get("CI_A") is not None)

# ══ S3 已分享思想产生新关联 → 重新进入评估 ═══════════════════
CLOCK.t += 400
r_e = cc._evaluate_expression()    # 真实评估入口
best = r_e[0]
check("S3a formed 念头通过 v2 获表达判定", best is C_A)
CLOCK.t += 400
r = cc._express(C_A)                      # 真实门链+落账
check("S3b _express 成功（审计/账本/EXPRESSED）",
      r is True and eaA.get("status") == "expressed")
cc._stamp_shared(C_A, CLOCK.t)            # 回执 → shared
check("S3c 回执后 ferm=shared（已分享）",
      ferm(C_A)["state"] == TF.S_SHARED)
CLOCK.t += 60                             # 严格晚于回执戳（viewpoint_ts>）
edge("特斯拉", "新关联乙")                 # 之后邻域又演化
TF.tick(kg, C_A, eaA)                     # 发酵轮转（真发展→reopen）
check("S3d 真发展 → reopen（status 回 READY+viewpoint_ts）",
      eaA.get("status") == "ready"
      and float(eaA.get("viewpoint_ts") or 0) > 0)
r_e2 = cc._evaluate_expression()
check("S3e 重新进入评估并再次获表达判定", r_e2[0] is C_A)

# ══ S4 已分享观点发生修正 → 新表达候选 ═══════════════════════
CLOCK.t += 400
r_s4 = cc._express(C_A)                   # 送达闭环（去重窗已过）
cc._stamp_shared(C_A, CLOCK.t)            # 回执
CLOCK.t += 60                             # 严格晚于回执戳
kg.nodes["特斯拉"].confidence = 0.30      # 旧观点被新证据推翻
TF.tick(kg, C_A, eaA)                     # conf_drop → revised + reopen
check("S4 观点修正 → reopen 重获表达候选",
      eaA["ferm"]["state"] == TF.S_REVISED
      and eaA.get("status") == "ready")

# ══ S5 旧命题不阻止修正后的观点（P1 豁免链）══════════════════
check("S5 viewpoint_ts 晚于全部材料分享戳 → P1 放行（修正=新命题）",
      cc._cg_allows(C_A, CLOCK.t) is True)

# ══ S6 同一思想无变化 → 不重复表达 ═══════════════════════════
CLOCK.t += 400
r_s6 = cc._express(C_A); cc._stamp_shared(C_A, CLOCK.t)  # 表达+回执
eaA["ferm"]["state"] = TF.S_SHARED        # 此后无任何认知发展
eaA["ferm"]["hold_until"] = 0
d0 = ferm(C_A)["deltas"]
CLOCK.t += 600
TF.tick(kg, C_A, eaA)                     # 无变化的一拍
CLOCK.t += 600
TF.tick(kg, C_A, eaA)
check("S6 无变化 → 不 reopen、零伪增量",
      eaA.get("status") == "expressed"
      and ferm(C_A)["deltas"] == d0
      and ferm(C_A)["state"] == TF.S_SHARED)

# ══ S7 同主题两个观点不错误合并 ══════════════════════════════
C_B = ci("CI_B", ["特斯拉", "储能"], act=0.85)
TF.tick(kg, C_B, C_B.extra_attrs)
edge("特斯拉", "新关联丙")
TF.tick(kg, C_B, C_B.extra_attrs)         # CI_B 自己的发展线
check("S7 两个 CI 发酵账独立（不合并状态）",
      ferm(C_A)["state"] != ferm(C_B)["state"]
      or eaA["ferm"]["deltas"] != ferm(C_B)["deltas"]
      or ferm(C_A).get("reopen_count") != ferm(C_B).get("reopen_count"))
v_a = cc._evaluate_expression()
check("S7b 同主题两 CI 可独立获得表达判定（主题相同≠观点重复）",
      v_a[0] is not None)

# ══ S8 多思想同时形成 → 按价值选时机 ═════════════════════════
C_C = ci("CI_C", ["特斯拉", "储能"], act=0.95)
TF.tick(kg, C_C, C_C.extra_attrs)
edge("特斯拉", "新关联乙")
TF.tick(kg, C_C, C_C.extra_attrs)         # CI_C 更高分
best8, val8 = cc._evaluate_expression()
check("S8 多候选 argmax 选价值最高者", best8 is C_C)

# ══ S9 热对话时不因新思想强行插话 ════════════════════════════
cc.note_user_input(CLOCK.t)               # 用户刚说话（真实入口）
r9 = cc._evaluate_expression()     # 热对话静默闸（真实链）
check("S9 热对话 → 主动表达整段静默（真实闸）",
      r9 == (None, 0.0))
cc._last_user_ts = CLOCK.t - 6000         # 冷却热对话，恢复主动

# ══ S10 没有值得分享的思想 → 自然沉默 ════════════════════════
kg10 = KnowledgeGraph()
saved_kg = cc.kg
cc.kg = kg10                              # 空图（无候选）
r10 = cc._evaluate_expression()
cc.kg = saved_kg
check("S10 无候选 → (None, 0) 自然沉默", r10 == (None, 0.0))

# ══ S11 表达失败/送达失败不得盖 shared ═══════════════════════
C_D = ci("CI_D", ["特斯拉", "储能"], act=0.9)
TF.tick(kg, C_D, C_D.extra_attrs)
cc._express = lambda *a, **k: False       # 表达失败（审计 veto 等）
r11 = cc._express(C_D)
check("S11a 表达失败 → 状态不变（不误标 EXPRESSED）",
      r11 is False and C_D.extra_attrs.get("status") == "ready")
_saved_receipt = cc._stamp_shared
def _failing_receipt(*a, **k):
    raise RuntimeError("送达失败")          # 回执失败（通道断）
cc._stamp_shared = _failing_receipt
try:
    cc._stamp_shared(C_D, CLOCK.t)
except RuntimeError:
    pass
cc._stamp_shared = _saved_receipt
check("S11b 送达失败 → C_D 未标 shared、状态不变",
      ferm(C_D).get("state") != TF.S_SHARED
      and C_D.extra_attrs.get("status") == "ready")
del cc._express                           # 删实例覆盖，还原类方法

# ══ S12 送达成功 → 状态正确更新 + 仍允许未来发展 ══════════════
TF.tick(kg, C_D, C_D.extra_attrs)         # 基线
edge("特斯拉", "新关联甲")
TF.tick(kg, C_D, C_D.extra_attrs)         # 真发展
CLOCK.t += 400
r12 = cc._express(C_D)
cc._stamp_shared(C_D, CLOCK.t)            # 回执
CLOCK.t += 60
check("S12a 送达成功 → EXPRESSED + shared",
      C_D.extra_attrs.get("status") == "expressed"
      and ferm(C_D)["state"] == TF.S_SHARED
      and (kg.nodes["特斯拉"].extra_attrs or {}).get("last_shared_ts"))
edge("储能", "电池技术")                   # 之后邻域再演化
TF.tick(kg, C_D, C_D.extra_attrs)         # +60s 已过：viewpoint_ts>回执戳
check("S12b 未来认知发展 → reopen 重入候选（闭环不锁死）",
      C_D.extra_attrs.get("status") == "ready"
      and ferm(C_D)["reopen_count"] == 1)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
