# -*- coding: utf-8 -*-
"""C-1 回归（2026-11-11）：分享饱已撤销——表达不再改写任何节点激活；
既有三层机制（_stamp_shared/_has_new_evidence）原样。
行为级：真实 KnowledgeGraph + stub llm 跑完整 _express pass 路径。
（自带精简 harness：test_expression_audit 是直跑脚本，import 即执行，
不可复用——见该文件尾部 sys.exit。）"""
import sys, os, time, json
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.basicConfig(level=logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

SRC = open(os.path.join(r"E:\Project\Repositories\Fascinator",
                        "FAS-Cognitive", "continuous_cognition.py"),
           encoding="utf-8").read()
check("① 分享饱激活改写零残留",
      "basis 概念激活×0.5" not in SRC
      and "_bn.activation = float(_bn.activation or 0.0) * 0.5" not in SRC)

from continuous_cognition import ContinuousCognition
from graph_model import KnowledgeGraph, Node
from chat_log import ChatLog

PASS_JSON = json.dumps({"claims": [
    {"s": "今天刷到个帖子", "kind": "factual", "source": "E1", "grounded": True},
    {"s": "挺有意思的", "kind": "inner", "source": None, "grounded": True}],
    "verdict": "pass"}, ensure_ascii=False)
DRAFT = "今天刷到个帖子，挺有意思的。"

def make_cc():
    kg = KnowledgeGraph()
    cl = ChatLog(path=os.path.join(
        os.getcwd(), "data", f"cl_{time.time_ns()}.json"))
    cl.record(user_input="探针消息", system_response="回答")
    cfg = {"citation_ledger_enabled": True, "grounded_voice": True,
           "continuous_cognition": {"citation_ledger_enabled": True,
                                    "expression_audit_enabled": True}}
    return ContinuousCognition(kg, None, None, None, cfg,
                               chat_log=cl, channels=[])

class StubNLP:
    def __init__(self):
        self.audit_calls = 0
    @property
    def chat_llm(self):
        return self._call
    def system_prompt(self, name):
        return "（测试模板）"
    def _call(self, msgs):
        txt = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if "事实核查器" in txt:
            self.audit_calls += 1
            out = PASS_JSON
        else:
            out = DRAFT
        return type("R", (), {"content": out, "response_metadata":
                              {"finish_reason": "stop"}})()

cc = make_cc()
kg = cc.kg
# 生产空间形态：用户=semantic，Self=self，话题=semantic
for nid, space, act in (("用户", "semantic", 0.84), ("Self", "self", 0.61),
                        ("特斯拉", "semantic", 1.2)):
    kg.add_node(Node(id=nid, graph_space=space, activation=act,
                     extra_attrs={}))
n = Node(id=f"CI_C1_{time.time_ns()}", weight=0.5, label="intention",
         graph_space="self",
         extra_attrs={"type": "communication_intention", "kind": "communication",
                      "status": "ready", "activation": 0.9, "score": 0.9,
                      "rehearsal_base": 0.9, "basis": ["用户", "Self", "特斯拉"],
                      "goal": None, "illocutionary_act": None,
                      "dialogue_act": None, "reply_goal": None, "explain": {},
                      "created": "t", "born_ts": time.time(),
                      "last_change_ts": time.time(), "born_pulse": 1})
kg.add_node(n)
before = {nid: float(kg.get_node(nid).activation)
          for nid in ("用户", "Self", "特斯拉")}
stub = StubNLP()
cc.nlp = stub
r = cc._express(n)
after = {nid: float(kg.get_node(nid).activation)
         for nid in ("用户", "Self", "特斯拉")}
check("② pass 表达成功且三节点激活不变（含用户/Self）",
      r is True and before == after)
check("③ 审计确实跑过（pass 路径完整）", stub.audit_calls >= 1)

# 既有三层机制原样工作（_stamp_shared 按设计盖在 **basis 节点**上——
# "长生话题才是复读检测的记忆"，CI 会被剪枝；见 cc:1661 docstring）
cc._stamp_shared(n, time.time())
shared_ts = float((kg.get_node("特斯拉").extra_attrs or {})
                  .get("last_shared_ts") or 0)
check("④ _stamp_shared 仍生效（basis 节点特斯拉盖上 last_shared_ts）",
      shared_ts > 0)
# 新证据的主形态：basis 里出现"从未分享过"的新节点（新概念入 basis）
kg.add_node(Node(id="新概念X", graph_space="semantic", activation=1.0,
                 extra_attrs={}))
n.extra_attrs["basis"] = ["用户", "Self", "特斯拉", "新概念X"]
check("⑤ 新证据（未分享过的 basis 节点）→ _has_new_evidence=True",
      cc._has_new_evidence(n, shared_ts) is True)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
