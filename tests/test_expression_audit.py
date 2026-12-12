# -*- coding: utf-8 -*-
"""P5.36 主动表达语义审查回归。
绝不 exec 真实 app.py / 真实 LLM：llm 全为内容感知 stub。
覆盖：①veto（无出处事实断言→弃权，零落账）②pass（claims 账=裁判输出）
③fail-open（裁判坏→退回正则账，表达不被基础设施压死）④parser 容错。"""
import sys, os, json, time, tempfile

os.chdir(tempfile.mkdtemp())
os.makedirs("data", exist_ok=True)
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import logging
logging.basicConfig(level=logging.CRITICAL)

from graph_model import KnowledgeGraph, Node
from chat_log import ChatLog
from continuous_cognition import ContinuousCognition
from expression_audit import _extract_json

ok = []
def check(name, cond):
    ok.append(cond)
    print(("[PASS] " if cond else "[FAIL] ") + name)

# ── ④ parser 容错 ──
d = _extract_json('废话 ```json\n{"claims":[{"s":"x","kind":"factual","source":null,'
                  '"grounded":false}],"verdict":"veto"}\n``` 尾巴')
check("④a JSON 提取容忍围栏/废话", d and d["verdict"] == "veto")
check("④b 坏输入返回 None", _extract_json("没有花括号") is None)

# ── 公共夹具：隔离 cc + 内容感知 stub llm ──
def make_cc(ledger_hints=2):
    kg = KnowledgeGraph()
    kg.add_node(Node(id="用户", weight=0.9, label="self", graph_space="self",
                     activation=0.5, extra_attrs={}))
    cl = ChatLog(path=os.path.join(os.getcwd(), "data", f"cl_{time.time_ns()}.json"))
    for i in range(ledger_hints):
        cl.record(user_input=f"探针消息{i}", system_response=f"回答{i}")
    cfg = {"citation_ledger_enabled": True, "grounded_voice": True,
           "continuous_cognition": {"citation_ledger_enabled": True,
                                    "expression_audit_enabled": True}}
    cc = ContinuousCognition(kg, None, None, None, cfg, chat_log=cl, channels=[])
    return cc, cl

def make_ci(cc):
    n = Node(id=f"CI_TEST_{time.time_ns()}", weight=0.5, label="intention",
             graph_space="self",
             extra_attrs={"type": "communication_intention", "kind": "communication",
                          "status": "ready", "activation": 0.9, "score": 0.9,
                          "rehearsal_base": 0.9, "basis": ["用户"], "goal": None,
                          "illocutionary_act": None, "dialogue_act": None,
                          "reply_goal": None, "explain": {}, "created": "t",
                          "born_ts": time.time(), "last_change_ts": time.time(),
                          "born_pulse": 1})
    cc.kg.add_node(n)
    return n

DRAFT = "今天刷到个帖子，说有人把\"好久不见\"当暗号用，底下全在接梗。"
VETO_JSON = json.dumps({"claims": [
    {"s": "今天刷到个帖子，说有人把\"好久不见\"当暗号用", "kind": "factual",
     "source": None, "grounded": False}], "verdict": "veto"}, ensure_ascii=False)
PASS_JSON = json.dumps({"claims": [
    {"s": "今天刷到个帖子", "kind": "factual", "source": "E1", "grounded": True},
    {"s": "挺有意思的", "kind": "inner", "source": None, "grounded": True}],
    "verdict": "pass"}, ensure_ascii=False)

class StubNLP:
    """chat_llm=可调用（langchain coerce）：按 prompt 内容区分生成/审查两路。"""
    def __init__(self, draft=DRAFT, audit_out=None):
        self.draft, self.audit_out = draft, audit_out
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
            if self.audit_out == "boom":
                raise RuntimeError("裁判故障")
            out = self.audit_out or VETO_JSON
        else:
            out = self.draft
        return type("R", (), {"content": out, "response_metadata":
                              {"finish_reason": "stop"}})()

# ── ① veto：无出处事实断言 → 弃权、零落账 ──
cc, cl = make_cc()
stub = StubNLP(audit_out=VETO_JSON)
cc.nlp = stub
before = len(cl.all())
res = cc._express(make_ci(cc))
check("①a veto → _express False", res is False)
check("①b veto 不落新行", len(cl.all()) == before)
check("①c 审查确实被调用", stub.audit_calls == 1)

# ── ② pass：claims 账 = 裁判输出（正则退役） ──
cc, cl = make_cc()
stub = StubNLP(audit_out=PASS_JSON)
cc.nlp = stub
res = cc._express(make_ci(cc))
new = cl.all()[-1] if cl.all() else {}
claims = new.get("claims") or []
check("②a pass → 落行", res is True and bool(new))
check("②b claims 来自裁判（factual+E1 cited）",
      any(c.get("cited") == ["E1"] for c in claims))
check("②c inner 句不入账", not any("挺有意思" in str(c.get("s")) for c in claims))

# ── ③ fail-open：裁判抛异常 → 退回旧路径（表达不被压死） ──
cc, cl = make_cc()
stub = StubNLP(audit_out="boom")
cc.nlp = stub
res = cc._express(make_ci(cc))
check("③a 裁判故障不 veto（fail-open）", res is True)
check("③b 裁判被调用过且退回正则（无主语草稿正则不记=已知盲区，如实断言为空）",
      stub.audit_calls == 1 and not (cl.all()[-1].get("claims")))

# ── ⑤ 开关关=零变化（默认 false，不触裁判） ──
cc, cl = make_cc()
cc.cfg["expression_audit_enabled"] = False
stub = StubNLP(audit_out=VETO_JSON)
cc.nlp = stub
res = cc._express(make_ci(cc))
check("⑤ flag 关 → 裁判不被调用", stub.audit_calls == 0 and res is True)


# ══ 观测四态（2026-11-11 收尾）：结构断言——三段观测代码存在于
# _express 的正确位置；运行级验证=部署后 grep logs/cognition.jsonl
# 的 express_gate 事件（audit_ran / skipped_empty_ledger / degraded_exception）。
_SRC = open(os.path.join(r"E:\Project\Repositories\Fascinator",
                         "FAS-Cognitive", "continuous_cognition.py"),
            encoding="utf-8").read()
check("⑧a audit_ran 观测行（verdict+kinds+n_claims）在 _au 分支内",
      'outcome="audit_ran"' in _SRC
      and 'verdict=str(_au.get("verdict"))' in _SRC)
check("⑧b ledger 空 → skipped_empty_ledger 观测（六类审查缺席可统计）",
      'outcome="skipped_empty_ledger"' in _SRC
      and "and text and not _led_text" in _SRC)
check("⑧c 裁判异常 → degraded_exception 观测（fail-open 不再静默）",
      'outcome="degraded_exception"' in _SRC)
print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
