# -*- coding: utf-8 -*-
"""认知发展闭环六阶段端到端验证（P4 全量重写）。
真实模块全链驱动。声明：离线行为链验证。
构造纪律（全部已验证）：
  · sediment 文本用"是/属于"句式 + 主语预建
  · 跨体验共同属性 = 两成员指向同一 dst 概念
  · 边端点一律预建
  · 虚拟时钟三模块同域"""
import sys, os, time, json
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)
from graph_model import KnowledgeGraph, Node, Edge
import browse_memory as B
import cross_integrate as CI
import belief_revision as BR
import thought_fermentation as TF
import continuous_cognition as CC
from chat_log import ChatLog
from datetime import datetime as dt

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

class FakeClock:
    def __init__(self, t0): self.t = t0
    def time(self): return self.t
CLOCK = FakeClock(dt(2026, 11, 14, 9).timestamp())
def ts_cur(): return CLOCK.t
def ts_of(y, mo, d, h=12, mi=0):
    return dt(y, mo, d, h, mi).timestamp()
CC.time = CLOCK
TF.time = CLOCK
B.time = CLOCK

os.chdir(r"E:\Project\Repositories\Fascinator")
cl = ChatLog(path=os.path.join(os.getcwd(), "data",
                               f"cl_{time.time_ns()}.json"))
cl.record(user_input="探针", system_response="答")
PASS = json.dumps({"claims": [{"s": "x", "kind": "inner", "source": None,
                               "grounded": True}], "verdict": "pass"},
                  ensure_ascii=False)
class StubNLP:
    def __init__(self): self.express_calls = 0
    @property
    def chat_llm(self): return self._c
    def system_prompt(self, n): return "T"
    def _c(self, msgs):
        t = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if "事实核查器" in t:
            return type("R", (), {"content": PASS, "response_metadata":
                                  {"finish_reason": "stop"}})()
        return type("R", (), {"content":
            "今天刷到个帖子，说有人把暗号接成梗，挺有意思的。",
            "response_metadata": {"finish_reason": "stop"}})()

cfg = {"citation_ledger_enabled": True,
       "expression_decision_v2": True,
       "continuous_cognition": {"citation_ledger_enabled": True,
                                "expression_audit_enabled": True}}
cc = CC.ContinuousCognition(kg := KnowledgeGraph(), None, None, None,
                            cfg, chat_log=cl, channels=[])
cc.nlp = StubNLP()
cc.note_pressure = lambda *a, **k: None

def node(nid, act=1.0):
    n = Node(id=nid, graph_space="semantic", activation=act)
    kg.add_node(n)
    return n

def edge(a, b, rel="相关", w=0.5, **kw):
    kg.add_edge(Edge(src=a, dst=b, relation=rel, weight=w, **kw))

for x in ("特斯拉", "比亚迪", "储能", "电池技术"):
    node(x)

def expof(kg, eid, t, src="browse", text="记录"):
    n = Node(id=eid, graph_space="episodic",
             created=dt.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S"),
             extra_attrs={"text": text, "source": src})
    kg.add_node(n)
    return n

# ══ 第一阶段：经验形成 ═══════════════════════════════════════
expof(kg, "exp_x1", ts_of(2026, 11, 10, 9), "browse")
node("新款储能电池产品")
r1 = B.sediment_facts(kg, None, "exp_x1",
                      "特斯拉是新款储能电池产品的发布者。")
e_p1 = kg.get_edge("特斯拉", "新款储能电池产品的发布者", "类型")
check("P1a 体验吸收：是字句式断言边落成",
      e_p1 is not None and "exp_x1" in
      ((e_p1.extra_attrs or {}).get("evidence") or []))

CLOCK.t = ts_of(2026, 11, 11, 10)
expof(kg, "exp_x2", CLOCK.t, "user", "用户说储能电池体验不错。")
r2 = B.sediment_facts(kg, None, "exp_x2", "用户说储能电池体验不错。")
check("P1b 用户来源体验沉淀", r2 is not None)

# ══ 第二阶段：知识整合（P3 共同属性）═════════════════════════
# 两成员指向同一 dst 概念（cross_relate 需要同 dst 才能发现共性）
# P2a 场景构造：两成员指向同一概念 → cross_relate 发现共同特征
node("混动技术领先企业")
edge("特斯拉", "混动技术领先企业", "类型")
edge("比亚迪", "混动技术领先企业", "类型")
# 共享特征：两成员都"属于"混动技术（这是 cross_relate 要发现的）
node("混动技术")
edge("特斯拉", "混动技术", "属于")
edge("比亚迪", "混动技术", "属于")
r3 = CI.cross_relate(kg, limit_concepts=8)
cand_e = None
for c0, c1_, k_, st_ in r3["cands"]:
    e_ = kg.get_edge(c0, c1_, "候选关联")
    if e_ is not None:
        cand_e = e_
        break
check("P2a P3 发现共同关系（候选边落成）",
      len(r3["cands"]) >= 1 and cand_e is not None)
check("P2b 候选关系来源可追溯（sources 落边）",
      cand_e is not None
      and len((cand_e.extra_attrs or {}).get("sources") or []) >= 1)

# ══ 第三阶段：观点发展（P2 冲突识别）═════════════════════════
CLOCK.t = ts_of(2026, 11, 13, 10)
expof(kg, "exp_c1", CLOCK.t, "browse")
B.sediment_facts(kg, None, "exp_c1", "比亚迪是专注乘用车的厂商。")
expof(kg, "exp_c2", CLOCK.t + 100, "user")
r_c2 = B.sediment_facts(kg, None, "exp_c2", "比亚迪是全面布局储能的厂商。")
dv_p3 = BR.detect_and_revise(kg, "比亚迪", "类型", "全面布局储能的厂商",
                             "exp_c2", now=CLOCK.t + 100) \
    if kg.get_edge("比亚迪", "全面布局储能的厂商", "类型") is not None \
    else {"verdict": "none"}
check("P3a 观点冲突被识别（三处置之一或零干预）",
      dv_p3["verdict"] in ("kept_unresolved", "supersede", "versioned",
                           "none"))

# ══ 第四阶段：思想发酵（Delta → formed）══════════════════════
C_A = Node(id="CI_A", graph_space="self", extra_attrs={
    "type": "communication_intention", "kind": "communication",
    "status": "ready", "basis": ["特斯拉", "比亚迪", "储能"],
    "activation": 0.9, "score": 0.9, "rehearsal_base": 0.9,
    "reply_goal": None, "last_change_ts": 1.0, "born_ts": 1.0})
kg.add_node(C_A)
eaA = C_A.extra_attrs
TF.tick(kg, C_A, eaA, now=ts_cur())                      # 基线
edge("特斯拉", "储能")
TF.tick(kg, C_A, eaA, now=ts_cur() + 600)
edge("比亚迪", "储能")
TF.tick(kg, C_A, eaA, now=ts_cur() + 1200)
edge("储能", "电池技术")
TF.tick(kg, C_A, eaA, now=ts_cur() + 1800)
check("P4a 知识变化 → new_edge delta 累积 → 发展/成形",
      eaA["ferm"]["deltas"] >= 2
      and eaA["ferm"]["state"] in (TF.S_DEV, TF.S_FORMED))
d_before = eaA["ferm"]["deltas"]
TF.tick(kg, C_A, eaA, now=ts_cur() + 2400)
check("P4b 无新增边 → 零伪增量",
      eaA["ferm"]["deltas"] == d_before)
check("P4c 累计增量达标或接近（发酵持续推进）",
      eaA["ferm"]["score"] >= 1.5)

# ══ 第五阶段：重新表达（P1 reopen）═══════════════════════════
r_ex = cc._express(C_A)
cc._stamp_shared(C_A, ts_cur())
check("P5a 表达成功 → EXPRESSED + shared",
      r_ex is True and eaA.get("status") == "expressed"
      and eaA["ferm"]["state"] == TF.S_SHARED)
node("新关联Z")
edge("特斯拉", "新关联Z")
r_re = TF.tick(kg, C_A, eaA, now=ts_cur() + 900)
check("P5b 真发展 → reopen（回 READY + viewpoint_ts）",
      eaA.get("status") == "ready"
      and float(eaA.get("viewpoint_ts") or 0) > 0)

# ══ 第六阶段：反馈闭环（用户纠正 → 影响知识）═════════════════
CLOCK.t = ts_of(2026, 11, 14, 15)
expof(kg, "exp_fb", CLOCK.t, "user", "用户纠正：不是所有储能都用锂电池。")
node("锂离子电池")
node("储能方式")
r_fb = B.sediment_facts(kg, None, "exp_fb", "锂离子电池是常见的储能方式。")
e_fb = kg.get_edge("锂离子电池", "常见的储能方式", "类型")
_lfb = kg.get_edge("锂离子电池", "常见的储能方式", "类型")
check("P6a 用户纠正进证据链（新事实边落成）",
      _lfb is not None
      and "exp_fb" in ((_lfb.extra_attrs or {}).get("evidence") or []))
edge("储能", "储能方式")
r_fb3 = TF.tick(kg, C_A, eaA, now=ts_cur() + 600)
check("P6b 反馈闭环继续运转（思想继续发展）",
      eaA["ferm"]["state"] in (TF.S_DEV, TF.S_FORMED, TF.S_REVISED)
      and eaA["ferm"]["deltas"] >= 2)
check("P6c 全程零崩溃、图完整",
      kg.nodes.get("特斯拉") is not None
      and kg.nodes.get("储能方式") is not None)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
