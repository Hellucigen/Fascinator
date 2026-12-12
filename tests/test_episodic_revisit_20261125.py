# -*- coding: utf-8 -*-
"""旧情景记忆的"有理由重访"回归（2026-11-25）。

用户诉求：有意思、真感兴趣的旧事应该能再拿出来说，而不是被
no_new_proposition 一律埋掉；但无差别放行=复读机。本测试锁住四个
准入条件 + 出口豁免 + 记账节流。
"""
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "FAS-Cognitive"))

import continuous_cognition as CC

OK = []
def check(name, cond):
    OK.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name)


class Node:
    def __init__(self, id, label="declarative-episodic", created=None, ea=None):
        self.id = id
        self.label = label
        self.created = created or "2026/01/01 00:00:00"
        self.extra_attrs = ea or {}
        self.activation = 0.5
        self.graph_space = "episodic"


class Edge:
    """仿真实 graph_model.Edge：只有属性、没有 .get（2026-11-26 回归：
    _revisit_reason 曾按 dict 取边，真实图里每拍 AttributeError 打断表达）。"""
    def __init__(self, src, dst, relation="涉及"):
        self.src, self.dst, self.relation = src, dst, relation


# 最小宿主：只需 kg / cfg / get_preferences 可见
class Host:
    def _node_born(self, n):
        import datetime
        try:
            return datetime.datetime.fromisoformat(
                str(n.created).replace("/", "-").replace(" ", "T")).timestamp()
        except Exception:
            return 0.0


def fake_self_graph(prefs):
    m = types.ModuleType("self_graph")
    m.get_preferences = lambda kg: [{"target": t, "weight": w} for t, w in prefs]
    return m


def build(monkeypatch, prefs, old_ea=None, edges=None):
    sys.modules["self_graph"] = fake_self_graph(prefs)
    kg = types.SimpleNamespace()
    kg._lock = __import__("threading").RLock()
    old = Node("事件: 上次打到17层", ea=old_ea or {})
    kg.nodes = {old.id: old,
                "Self": Node("Self", label="node"),
                "杀戮尖塔": Node("杀戮尖塔", label="node")}
    kg.edges = edges if edges is not None else [
        Edge(old.id, "杀戮尖塔", "涉及")]   # 真实 Edge 对象，覆盖属性取边路径
    h = Host()
    h.kg = kg
    h.cfg = {"revisit_min_age_s": 24 * 3600,
             "revisit_min_gap_s": 12 * 3600,
             "revisit_max_per_week": 2,
             "revisit_interest_min": 0.2}
    ci = types.SimpleNamespace(extra_attrs={"basis": [old.id], "kind": "statement"})
    return h, ci, old


# 需要 monkeypatch is_internal_trace 为可调用（模块里已是函数）
now = time.time()
h, ci, old = build(None, [("杀戮尖塔", 0.5)])
r = CC.ContinuousCognition._revisit_reason(h, ci, now)
check("R1 真旧事+兴趣锚 → 放行", r == "revisit_interest")

h, ci, old = build(None, [])
r = CC.ContinuousCognition._revisit_reason(h, ci, now)
check("R2 无兴趣锚 → 不放行", r == "")

h, ci, old = build(None, [("杀戮尖塔", 0.1)])
r = CC.ContinuousCognition._revisit_reason(h, ci, now)
check("R3 兴趣边低于门槛 → 不放行", r == "")

h, ci, old = build(None, [("杀戮尖塔", 0.5)], edges=[])
old.extra_attrs["self_defining"] = True
r = CC.ContinuousCognition._revisit_reason(h, ci, now)
check("R4 无兴趣边但自我定义记忆 → 放行", r == "revisit_interest")

h, ci, old = build(None, [("杀戮尖塔", 0.5)])
old.created = time.strftime("%Y/%m/%d %H:%M:%S", time.localtime(now - 3600))
r = CC.ContinuousCognition._revisit_reason(h, ci, now)
check("R5 不到24h的新事 → 不放行", r == "")

h, ci, old = build(None, [("杀戮尖塔", 0.5)])
old.extra_attrs["last_revisit_ts"] = now - 3600
r = CC.ContinuousCognition._revisit_reason(h, ci, now)
check("R6 距上次重访不足12h → 不放行", r == "")

h, ci, old = build(None, [("杀戮尖塔", 0.5)])
old.extra_attrs["revisit_hits"] = [now - 1000, now - 2000]
r = CC.ContinuousCognition._revisit_reason(h, ci, now)
check("R7 一周内已达2次上限 → 不放行", r == "")

h, ci, old = build(None, [("杀戮尖塔", 0.5)])
old.extra_attrs["revisit_hits"] = [now - 8 * 24 * 3600]
r = CC.ContinuousCognition._revisit_reason(h, ci, now)
check("R8 超窗旧戳不计入次数 → 放行", r == "revisit_interest")

h, ci, old = build(None, [("杀戮尖塔", 0.5)])
ci.extra_attrs["kind"] = "commitment"
r = CC.ContinuousCognition._revisit_reason(h, ci, now)
check("R9 承诺走 owed 通道，不重复放行", r == "")

h, ci, old = build(None, [("杀戮尖塔", 0.5)])
old.label = "semantic"
r = CC.ContinuousCognition._revisit_reason(h, ci, now)
check("R10 非情景节点 → 不放行", r == "")

# 记账节流：写戳后立刻再判应被挡
h, ci, old = build(None, [("杀戮尖塔", 0.5)])
check("R11 记账前可重访", CC.ContinuousCognition._revisit_reason(h, ci, now) == "revisit_interest")
CC.ContinuousCognition._mark_revisit(h, ci, now)
check("R12 记账写入 last_revisit_ts", float(old.extra_attrs.get("last_revisit_ts") or 0) > 0)
check("R13 记账后同批旧料被间隔闸挡住",
      CC.ContinuousCognition._revisit_reason(h, ci, now) == "")

print("\n%d/%d passed" % (sum(OK), len(OK)))
sys.exit(0 if all(OK) else 1)
