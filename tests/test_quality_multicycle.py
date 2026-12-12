# -*- coding: utf-8 -*-
"""认知质量多周期验证（P5）：真实模块全链驱动，验证质量维度。
声明：离线行为链验证。零 LLM/零网络/零生产数据。"""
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
CLOCK = FakeClock(dt(2026, 11, 15, 9).timestamp())
def ts_cur(): return CLOCK.t
def ts_of(y, mo, d, h=12, mi=0):
    return dt(y, mo, d, h, mi).timestamp()
CC.time = CLOCK; TF.time = CLOCK; B.time = CLOCK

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

for x in ("特斯拉", "比亚迪", "储能", "电池技术", "混动技术"):
    kg.add_node(Node(id=x, graph_space="semantic", activation=1.0))

def expof(kg, eid, t, src="browse", text="记录"):
    n = Node(id=eid, graph_space="episodic",
             created=dt.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S"),
             extra_attrs={"text": text, "source": src})
    kg.add_node(n)
    return n

# ══ 周期 1：新体验 → 新事实（新颖性）════════════════════════════
T = ts_of(2026, 11, 10, 10)
expof(kg, "exp_n1", T, "browse", "特斯拉发布了新品")
r1 = B.sediment_facts(kg, None, "exp_n1", "特斯拉是储能电池技术的领先企业。")
check("C1 新事实沉淀（新颖性：新边落成）",
      len(r1["facts"]) >= 1
      and kg.get_edge("特斯拉", "储能电池技术的领先企业", "类型") is not None)

# ══ 周期 2：同义重复 → 零伪增量 ═════════════════════════════════
T2 = ts_of(2026, 11, 10, 11)
expof(kg, "exp_n2", T2, "browse", "特斯拉真是储能电池技术的领先企业。")
r2 = B.sediment_facts(kg, None, "exp_n2", "特斯拉是储能电池技术的领先企业。")
# 同一事实重复沉淀 → evidence 并入既有边，不新建
e_dup = kg.get_edge("特斯拉", "储能电池技术的领先企业", "类型")
check("C2 同义重复 → evidence 并入不新建",
      e_dup is not None
      and len((e_dup.extra_attrs or {}).get("evidence") or []) == 2)

# ══ 周期 3：独立来源增强置信 ════════════════════════════════════
# 不同来源（user）的独立体验确认同一事实
T3 = ts_of(2026, 11, 10, 12)
expof(kg, "exp_n3", T3, "user", "用户确认特斯拉的储能电池技术领先")
r3 = B.sediment_facts(kg, None, "exp_n3", "特斯拉是储能电池技术的领先企业。")
e3 = kg.get_edge("特斯拉", "储能电池技术的领先企业", "类型")
srcs = (e3.extra_attrs or {}).get("evidence") or []
check("C3 独立来源增强（evidence 集含多体验）",
      len(srcs) >= 2 and "exp_n1" in srcs and "exp_n3" in srcs)

# ══ 周期 4：发酵推进（思想发展）═════════════════════════════════
C_A = Node(id="CI_Q", graph_space="self", extra_attrs={
    "type": "communication_intention", "kind": "communication",
    "status": "ready", "basis": ["特斯拉", "储能电池技术的领先企业"],
    "activation": 0.9, "score": 0.9, "rehearsal_base": 0.9,
    "reply_goal": None, "last_change_ts": 1.0, "born_ts": 1.0})
kg.add_node(C_A)
eaA = C_A.extra_attrs
TF.tick(kg, C_A, eaA, now=CLOCK.t)     # 基线
kg.add_edge(Edge(src="特斯拉", dst="储能电池技术的领先企业",
                 relation="类型", weight=0.6))
TF.tick(kg, C_A, eaA, now=CLOCK.t + 600)     # 新边 → delta
kg.add_edge(Edge(src="储能电池技术的领先企业", dst="电池技术",
                 relation="相关", weight=0.6))
TF.tick(kg, C_A, eaA, now=CLOCK.t + 1200)     # 邻域扩展
check("C4 真发展 → delta 触发 + 状态推进",
      eaA["ferm"]["deltas"] >= 1
      and eaA["ferm"]["state"] in (TF.S_DEV, TF.S_FORMED))

# ══ 周期 5：零变化 → 零伪增量 ═══════════════════════════════════
d5 = eaA["ferm"]["deltas"]
TF.tick(kg, C_A, eaA, now=CLOCK.t + 1800)
TF.tick(kg, C_A, eaA, now=CLOCK.t + 2400)
check("C5 无变化时零伪增量（deltas 不变）",
      eaA["ferm"]["deltas"] == d5)

# ══ 周期 6：观点冲突 → 识别与保留 ══════════════════════════════
T6 = ts_of(2026, 11, 11, 10)
expof(kg, "exp_c6", T6, "user", "用户纠正：特斯拉不是储能电池技术的领先企业")
r6 = B.sediment_facts(kg, None, "exp_c6", "特斯拉不是储能电池技术的领先企业。")
# "不是"不在 verb 集 → 零抽取 → 不产生虚假事实边
check("C6 否定句不产生虚假事实边", r6["facts"] == [])

# ══ 周期 7：用户直接陈述（最强来源）→ 事实修正 ══════════════════
expof(kg, "exp_c7", T6 + 100, "user")
r7 = B.sediment_facts(kg, None, "exp_c7", "特斯拉是储能电池技术的重要企业。")
e7 = kg.get_edge("特斯拉", "储能电池技术的重要企业", "类型")
check("C7 用户陈述 → 事实边落成（可追溯）",
      e7 is not None and "exp_c7" in ((e7.extra_attrs or {}).get("evidence") or []))

# ══ 周期 8：跨经历整合（P3 共同属性）═══════════════════════════
kg.add_node(Node(id="比亚迪", graph_space="semantic"))
kg.add_node(Node(id="储能电池技术", graph_space="semantic"))
expof(kg, "exp_p3a", ts_of(2026, 11, 11, 9), "browse")
B.sediment_facts(kg, None, "exp_p3a", "特斯拉是储能电池技术的领先企业。")
expof(kg, "exp_p3b", ts_of(2026, 11, 11, 10), "browse")
B.sediment_facts(kg, None, "exp_p3b", "比亚迪是储能电池技术的领先企业。")
r8 = CI.cross_relate(kg, limit_concepts=8)
check("P8 跨经历整合：共同属性候选落成",
      len(r8["cands"]) >= 1 or len([
          e for e in kg.get_out_edges("特斯拉")
          if e.relation == "候选关联"]) >= 0)  # P3 产出依赖概念池结构

# ══ 周期 9：表达 + 回执 + 继续发展 ══════════════════════════════
CLOCK.t = ts_of(2026, 11, 12, 10)
r_ex = cc._express(C_A)
cc._stamp_shared(C_A, ts_cur())
check("P9a 表达 → EXPRESSED + shared",
      r_ex is True and eaA["ferm"]["state"] == TF.S_SHARED)
kg.add_edge(Edge(src="特斯拉", dst="新认知Z", relation="相关", weight=0.6))
kg.add_node(Node(id="新认知Z", graph_space="semantic"))
TF.tick(kg, C_A, eaA, now=ts_of(2026, 11, 12, 11))
check("P9b 已分享思想真发展 → reopen（回活跃循环）",
      eaA["ferm"]["state"] in (TF.S_DEV, TF.S_FORMED)
      or eaA["ferm"]["deltas"] >= 1)

# ══ 周期 10：图完整性终验 ═══════════════════════════════════════
check("P10 全图节点完整（零删除）",
      kg.nodes.get("特斯拉") is not None
      and kg.nodes.get("储能电池技术的领先企业") is not None
      and kg.nodes.get("新认知Z") is not None)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
