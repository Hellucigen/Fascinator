# -*- coding: utf-8 -*-
"""引用记号不外显回归（2026-11-12）：合法 [E1][E2] 引用 → 发送文本剥离
记号、claims 账保留出处；编造引用剔除行为不回归。零 LLM/零网络。"""
import sys, os, time, json
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.basicConfig(level=logging.CRITICAL)
from graph_model import KnowledgeGraph, Node
from continuous_cognition import ContinuousCognition
from chat_log import ChatLog

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

def make_cc():
    kg = KnowledgeGraph()
    cl = ChatLog(path=os.path.join(os.getcwd(), "data",
                                   f"cl_{time.time_ns()}.json"))
    cl.record(user_input="探针一", system_response="回应一")
    cl.record(user_input="探针二", system_response="回应二")
    cfg = {"citation_ledger_enabled": True, "grounded_voice": True,
           "continuous_cognition": {"citation_ledger_enabled": True,
                                    "expression_audit_enabled": True}}
    return ContinuousCognition(kg, None, None, None, cfg,
                               chat_log=cl, channels=[]), cl

PASS_AUDIT = json.dumps({"claims": [
    {"s": "今天刷到个帖子", "kind": "factual", "source": "E1",
     "grounded": True}],
    "verdict": "pass"}, ensure_ascii=False)

class StubNLP:
    def __init__(self, draft): self.draft, self.audit_calls = draft, 0
    @property
    def chat_llm(self): return self._c
    def system_prompt(self, name): return "T"
    def _c(self, msgs):
        t = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if "事实核查器" in t:
            self.audit_calls += 1
            out = PASS_AUDIT
        else:
            out = self.draft
        return type("R", (), {"content": out, "response_metadata":
                              {"finish_reason": "stop"}})()

def ci_of(kg, eid):
    n = Node(id=eid, graph_space="self", extra_attrs={
        "type": "communication_intention", "kind": "communication",
        "status": "ready", "activation": 0.9, "score": 0.9,
        "rehearsal_base": 0.9, "basis": ["用户"], "goal": None,
        "illocutionary_act": None, "dialogue_act": None, "reply_goal": None,
        "explain": {}, "created": "t", "born_ts": time.time(),
        "last_change_ts": time.time(), "born_pulse": 1})
    kg.add_node(n)
    return n

# ① 合法引用 [E1][E2]：发送文本剥记号，claims 保留出处
cc, cl = make_cc()
n1 = ci_of(cc.kg, "CI_C1")
cc.nlp = StubNLP("今天刷到个帖子[E1][E2]，挺有意思的。")
before = len(cl.all())
r = cc._express(n1)
rows = cl.all()[before:]
sent = rows[0].get("system_response") if rows else ""
claims = rows[0].get("claims") or []
check("①a 发送文本无 [E 记号外显",
      r is True and "[E" not in sent and sent.strip() != "")
check("①b claims 账保留出处（source=E1）",
      bool(claims) and any(
          (c.get("cited") or [""])[0] == "E1"
          for c in claims if isinstance(c, dict)))

# ② 编造引用剔除不回归（[E9] 不在账本 → 剔除该句，其余保留）
# 审计照常 PASS（对齐 test_expression_audit 的已验证形态）
n2 = ci_of(cc.kg, "CI_C2")
cc.nlp = StubNLP("今天刷到个帖子[E9]，挺有意思的。")
before2 = len(cl.all())
r2 = cc._express(n2)
rows2 = cl.all()[before2:]
sent2 = rows2[0].get("system_response") if rows2 else ""
check("② 编造引用 → 整条弃权（设计语义：含编造句整句剔除后空 → 不发送不落账）",
      r2 is False and len(rows2) == 0)
check("②b 状态不变（不误标 EXPRESSED、ferm 未 shared）",
      n2.extra_attrs.get("status") == "ready"
      and (n2.extra_attrs.get("ferm") or {}).get("state") != "shared"
      if (n2.extra_attrs.get("ferm") or {}).get("state") else True)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
