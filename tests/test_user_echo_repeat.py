# -*- coding: utf-8 -*-
"""2026-11-18 凌晨复读实修回归：用户话语不是她的表达素材。
真实链验证（chat_log → _spoken_ledger → 回声闸）+ 判定层三处排除。
零 LLM 零网络零生产。"""
import sys, os, time
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from continuous_cognition import ContinuousCognition
from graph_model import KnowledgeGraph, Node
from chat_log import ChatLog

NOW = time.time()
kg = KnowledgeGraph()
cl = ChatLog(path=os.path.join(os.getcwd(), "data",
                               f"cl_echo_{time.time_ns()}.json"))
cl.record(user_input="嗯，玩一会", system_response="好，去吧。")   # 复读案现场
cl.record(user_input="(主动)", system_response="刚才翻到尖塔2的界面了。")
cc = ContinuousCognition(kg, None, None, None,
                         {"citation_ledger_enabled": True, "grounded_voice": True,
                          "continuous_cognition": {"citation_ledger_enabled": True,
                                                   "expression_audit_enabled": True}},
                         chat_log=cl, channels=[])
kg = cc.kg
for nid in ("特斯拉", "Self"):
    kg.add_node(Node(id=nid, graph_space=("semantic" if nid == "特斯拉"
                                          else "self"), activation=1.1))

# ① 回声账本含用户近窗话语
led = cc._spoken_ledger()
texts = " ".join(str(t) for _ts, t in led)
check("① 回声账本含用户话语（'嗯，玩一会'）", "玩一会" in texts)

# ② _express 复读用户话 → 回声闸拦截
def mk(basis):
    n = Node(id=f"CI_E_{time.time_ns()}", weight=0.5, label="intention",
             graph_space="self",
             extra_attrs={"type": "communication_intention",
                          "kind": "communication", "status": "ready",
                          "activation": 0.9, "score": 0.9,
                          "rehearsal_base": 0.9, "basis": list(basis),
                          "goal": None, "illocutionary_act": None,
                          "dialogue_act": None,
                          "reply_goal": "share_related_knowledge",
                          "explain": {}, "created": "t",
                          "born_ts": NOW - 60, "last_change_ts": NOW - 60,
                          "born_pulse": 1})
    kg.add_node(n)
    return n

class NLP:
    def __init__(self, draft):
        self.draft = draft
    @property
    def chat_llm(self):
        return self._c
    def system_prompt(self, name):
        return "T"
    def _c(self, msgs):
        return type("R", (), {"content": self.draft,
                              "response_metadata": {"finish_reason": "stop"}})()

S_echo = mk(["特斯拉"])
cc.nlp = NLP("嗯，玩一会。")             # 她想复读用户的话
r = cc._express(S_echo)
check("② 复读用户话语 → 回声闸弃权（不发送）", r is False)

# ③ 正常新话 → 不误伤
S_ok = mk(["特斯拉"])
# 新话题（与账本内"尖塔2界面"观察完全不同的事件——验证不误伤真新话）
kg.add_node(Node(id="新桌面便签", graph_space="semantic", activation=1.1))
S_ok.extra_attrs["basis"] = ["特斯拉", "新桌面便签"]
cc.nlp = NLP("桌面上多了个新便签，写着明天的安排，看着挺紧凑。")
r2 = cc._express(S_ok)
check("③ 真新话题照常发送（不误伤）", r2 is True)

# ④ 判定层三处排除：用户话语不算她的新料
dup = cc._is_duplicate_recent(mk(["话语_x_用户玩一会"]), NOW + 10, 1800.0)
check("④a 判重层：用户话语不构成她的新料判定障碍（过滤后空→False）",
      dup is False)
has_new = cc._has_new_evidence(mk(["话语_x_用户玩一会"]), NOW - 30)
check("④b _has_new_evidence：纯用户话语 → False（无可说的新料）",
      has_new is False)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
