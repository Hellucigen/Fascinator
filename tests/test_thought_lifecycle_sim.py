# -*- coding: utf-8 -*-
"""认知发展生命周期模拟（2026-11-12）：九场景端到端。
真实 ContinuousCognition + 虚拟时钟（patch cc/TF 的 time 模块）+
真实 _decay_intentions 驱动衰减/丢弃/托底。声明：离线行为链验证，
不等价于生产验证。零 LLM/零网络/零生产数据。"""
import sys, time as _realtime
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)
from graph_model import KnowledgeGraph, Node, Edge
import continuous_cognition as CC
import thought_fermentation as TF
from chat_log import ChatLog
import os

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

# ── 虚拟时钟（cc 与 TF 共用同一域）────────────────────────────
class FakeClock:
    def __init__(self, t0): self.t = t0
    def time(self): return self.t
    def strftime(self, *a): return _realtime.strftime(*a)

CLOCK = FakeClock(_realtime.time())
CC.time = CLOCK          # cc._decay_intentions 的 time.time()
TF.time = CLOCK          # 发酵模块的 time.time()

os.chdir(r"E:\Project\Repositories\Fascinator")
cl = ChatLog(path=os.path.join(os.getcwd(), "data",
                               f"cl_{_realtime.time_ns()}.json"))
cl.record(user_input="探针", system_response="答")
cfg = {"citation_ledger_enabled": True,
       "expression_decision_v2": True,      # stale 出口在 v2 门后
       "continuous_cognition": {"citation_ledger_enabled": True}}
cc = CC.ContinuousCognition(kg := KnowledgeGraph(), None, None, None,
                            cfg, chat_log=cl, channels=[])
cc.note_pressure = lambda *a, **k: None        # 压力注入与本模拟无关
cc._express = lambda *a, **k: (check("__expr_not_called__", False), False)[1]

def node(nid, space="semantic", **kw):
    n = Node(id=nid, graph_space=space, **kw)
    kg.add_node(n)
    return n

def ci(nid, basis, act=0.8, kind="communication"):
    c = Node(id=nid, graph_space="self", extra_attrs={
        "type": "communication_intention", "kind": kind, "status": "ready",
        "basis": list(basis), "activation": act, "score": act,
        "rehearsal_base": act, "reply_goal": None, "last_change_ts": 1.0,
        "born_ts": 1.0})
    kg.add_node(c)
    return c

def edge(a, b, rel="相关", w=0.5):
    kg.add_edge(Edge(src=a, dst=b, relation=rel, weight=w))

for x in ("特斯拉", "储能", "电池技术", "气候变化", "锂矿"):
    node(x)
T = cc.nodes["CI_A"] if False else None
def step(dt=600.0):
    CLOCK.t += dt
    r = TF.tick(kg, C, eaA)             # 确定性推进目标念头
    if r["delta_score"] > 0:
        # 生产语义镜像：强化/新关联会刷新 last_change_ts（stale 判据
        # 的时钟由认知活动本身推进——见 _decay_intentions 注释）
        eaA["last_change_ts"] = CLOCK.t
    cc._decay_intentions()              # 真实衰减/丢弃/托底
    return r

# ── S1 无新输入：new→waiting→faded→自然衰减出局 ────────────
C1 = ci("CI_S1", ["气候变化"], act=0.5)
ea1 = C1.extra_attrs
TF.tick(kg, C1, ea1)                    # 基线
CLOCK.t += TF.WAIT_T + 100
TF.tick(kg, C1, ea1)
check("S1a 无新输入 → 等待更多信息",
      ea1["ferm"]["state"] == TF.S_WAIT)
CLOCK.t += TF.FADE_T + 100
TF.tick(kg, C1, ea1)
CLOCK.t += 9000                          # stale 窗口（faded 倍率=1）+
cc._decay_intentions()
check("S1b 失去价值的思想自然衰减出局（DISCARDED）",
      ea1.get("status") == CC.ST_DISCARDED
      and ea1.get("discard_reason") == "stale_defer")

# ── S2 同一主题多次访问 → 多次真实增量 ──────────────────────
# CI_A 在 S2 诞生（S1 的长时钟跳跃不该有它陪跑——无发展 11.5h 被
# stale 出局是正确行为）
C = ci("CI_A", ["特斯拉", "储能"], act=0.8)
eaA = C.extra_attrs
eaA["last_change_ts"] = CLOCK.t
TF.tick(kg, C, eaA)                      # 基线
edge("特斯拉", "储能")
TF.tick(kg, C, eaA)                      # 访问1：新关联
eaA["last_change_ts"] = CLOCK.t
d1 = eaA["ferm"]["deltas"]
edge("特斯拉", "电池技术")
TF.tick(kg, C, eaA)                      # 访问2：又一次新关联
eaA["last_change_ts"] = CLOCK.t
check("S2 同一主题多次访问 → 多次增量累积（非伪增量）",
      eaA["ferm"]["deltas"] >= d1 + 1
      and eaA["ferm"]["state"] in (TF.S_DEV, TF.S_FORMED))

# ── S3 新知识改变旧观点（置信回落 → 已被修正）───────────────
kg.nodes["特斯拉"].confidence = 0.30     # 旧判断被新证据打掉
TF.tick(kg, C, eaA)
eaA["last_change_ts"] = CLOCK.t
check("S3 旧观点被推翻 → 已被修正（revised）",
      eaA["ferm"]["state"] == TF.S_REVISED)

# ── S4 不相关知识产生关联 → 新联想增量 ─────────────────────
node("锂矿")
node("气候变化")
edge("特斯拉", "锂矿")
edge("锂矿", "气候变化")                 # 跨域联想链
TF.tick(kg, C, eaA)
eaA["last_change_ts"] = CLOCK.t
check("S4 不相关知识产生关联 → new_edge 增量",
      eaA["ferm"]["kinds"][-1] == "new_edge"
      or "new_edge" in eaA["ferm"]["kinds"])

# ── S5 长期未解决的问题持续保留（发酵续命）─────────────────
eaA["ferm"]["state"] = TF.S_FORMED
eaA["ferm"]["hold_until"] = CLOCK.t + TF.HOLD_T   # 刚有真发展
saved_before = eaA.get("status")
CLOCK.t += 3000                          # 超过默认 stale 窗口 1800s
cc._decay_intentions()
check("S5 长期意图存活（stale ×4 + hold 托底）",
      eaA.get("status") != CC.ST_DISCARDED
      and kg.nodes.get("CI_A") is not None
      and saved_before == "ready")

# ── S6 失去价值自然衰减（对照：无发酵保护者先出局）─────────
C6 = ci("CI_S6", ["锂矿"], act=0.15)     # 低激活、无发展
CLOCK.t += 9000
cc._decay_intentions()
check("S6 无发展念头按原节奏衰减出局（不搭发酵车）",
      C6.extra_attrs.get("status") == CC.ST_DISCARDED)

# ── S7 同一思想不会无限重复生成伪增量 ──────────────────────
d_before = eaA["ferm"]["deltas"]
for _ in range(4):
    TF.tick(kg, C, eaA)                  # 图完全不变地连跑四拍
check("S7 无变化的重复检查=零伪增量",
      eaA["ferm"]["deltas"] == d_before)

# ── S8 思想形成但不表达（表达独立于认知）────────────────────
eaA["ferm"]["state"] = TF.S_FORMED
n_expr_called = [0]
cc._express = lambda *a, **k: (n_expr_called.__setitem__(
    0, n_expr_called[0] + 1), True)[1]
CLOCK.t += 600
TF.tick(kg, C, eaA)
cc._decay_intentions()
check("S8 已形成观点不触发表达（认知≠表达许可）",
      n_expr_called[0] == 0
      and eaA.get("status") != CC.ST_EXPRESSED)

# ── S9 已表达的思想仍然可以继续发展 ────────────────────────
cc._stamp_shared(C, CLOCK.t)             # 送达回执 → 已分享
check("S9a 送达回执同步 → shared",
      eaA["ferm"]["state"] == TF.S_SHARED)
edge("储能", "电池技术", w=0.8)           # 之后邻域又演化了（新边）
TF.tick(kg, C, eaA)
eaA["last_change_ts"] = CLOCK.t
print("S9b-diag:", eaA["ferm"]["state"], eaA["ferm"]["deltas"],
      eaA["ferm"]["score"])
check("S9b 已分享的思想继续发展（回活跃循环）",
      eaA["ferm"]["state"] in (TF.S_DEV, TF.S_FORMED)
      and eaA["ferm"]["deltas"] >= 1)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
