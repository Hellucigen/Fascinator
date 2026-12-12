# -*- coding: utf-8 -*-
"""思想发酵单元回归（2026-11-12 认知发展系统）：Cognitive Delta 各类、
状态机转换、续命/衰减保护/伪增量不可能性。零 LLM/零网络/零生产数据。"""
import sys
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)
from graph_model import KnowledgeGraph, Node, Edge
import thought_fermentation as TF

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

def build():
    kg = KnowledgeGraph()
    kg.add_node(Node(id="特斯拉", graph_space="semantic", confidence=0.6))
    kg.add_node(Node(id="储能", graph_space="semantic", confidence=0.5))
    kg.add_node(Node(id="CI_T", graph_space="self", extra_attrs={
        "type": "communication_intention", "kind": "communication",
        "status": "ready", "basis": ["特斯拉", "储能"], "activation": 0.8,
        "score": 0.8, "rehearsal_base": 0.8, "reply_goal": None,
        "last_change_ts": 1.0, "born_ts": 1.0}))
    return kg, ci_of(kg), kg.nodes["特斯拉"], kg.nodes["储能"]

def ci_of(kg):
    return kg.nodes["CI_T"]

# ⓪ 基线 tick：空快照期不计增量（首拍=建立基线）
kg, ci, tesla, chun = build()
ea = ci.extra_attrs
r0 = TF.tick(kg, ci, ea, now=900.0)
check("⓪ 首拍=建立基线（无旧快照则零增量）", r0["delta_score"] == 0.0)

# ── ① 新关联 delta（边在基线之后加入才算"新"）──────────────
kg.add_edge(Edge(src="特斯拉", dst="储能", relation="相关", weight=0.5))
r = TF.tick(kg, ci, ea, now=1000.0)
check("① 新关联边 → new_edge 增量", "new_edge" in r["kinds"]
      and r["delta_score"] >= TF.DELTA_T)
check("② 增量=续命（hold_until 已设 + developing）",
      (ea["ferm"]["hold_until"] or 0) >= 1000.0 + TF.HOLD_T - 1
      and ea["ferm"]["state"] == TF.S_DEV)
r2 = TF.tick(kg, ci, ea, now=1005.0)
check("③ 同状态重复检查=零增量（伪增量不可能）",
      r2["delta_score"] == 0.0 and ea["ferm"]["deltas"] == 1)

# ── ④ 知识固化 / 邻边强化 / 新事实 / 推翻（各一次真事件）────
tesla.confidence = 0.66                      # +0.06 → conf_gain
r3 = TF.tick(kg, ci, ea, now=1010.0)
check("④ 知识固化 → conf_gain", "conf_gain" in r3["kinds"])
kg.add_node(Node(id="电网储能", graph_space="semantic"))
kg.add_node(Node(id="新邻域X", graph_space="semantic"))
kg.add_node(Node(id="新邻域Y", graph_space="semantic"))
kg.add_node(Node(id="新邻域Z", graph_space="semantic"))
e_old = kg.get_edge("特斯拉", "储能", "相关")
e_old.weight = 0.9                           # 强化 +0.4 → weight_gain
kg.add_edge(Edge(src="储能", dst="电网储能", relation="类型", weight=0.5,
                 extra_attrs={"evidence": ["expX"]}))   # 新事实沉淀
r4 = TF.tick(kg, ci, ea, now=1020.0)
check("⑤ 邻边强化+新事实同时发生",
      "weight_gain" in r4["kinds"] and "new_fact" in r4["kinds"])
tesla.confidence = 0.50                      # 回落 0.16 → 被推翻
r6 = TF.tick(kg, ci, ea, now=1040.0)
check("⑥ 置信回落 → conf_drop（发展中被推翻=已被修正）",
      "conf_drop" in r6["kinds"]
      and ea["ferm"]["state"] == TF.S_REVISED)

# ── ⑦ 修正后继续发展 → 累计达标 → 已形成观点 ────────────────
kg.add_edge(Edge(src="特斯拉", dst="新邻域X", relation="相关", weight=0.5))
r7 = TF.tick(kg, ci, ea, now=1050.0)
kg.add_edge(Edge(src="特斯拉", dst="新邻域Y", relation="相关", weight=0.5))
r8 = TF.tick(kg, ci, ea, now=1060.0)
check("⑦ 被修正后新关联可继续积累",
      ea["ferm"]["state"] in (TF.S_DEV, TF.S_FORMED)
      and ea["ferm"]["score"] >= TF.FORMED_T)
check("⑧ 累计增量达标 → 已形成观点（formed）",
      ea["ferm"]["state"] == TF.S_FORMED)

# ── ⑨ 已分享仍可继续发展 ────────────────────────────────────
TF.mark_shared(ea, now=1070.0)
check("⑨a mark_shared → shared", ea["ferm"]["state"] == TF.S_SHARED)
kg.add_edge(Edge(src="特斯拉", dst="新邻域Z", relation="相关", weight=0.5))
r9 = TF.tick(kg, ci, ea, now=1080.0)
check("⑨b 已分享的思想仍可继续发展（离开 shared 回活跃循环）",
      ea["ferm"]["state"] in (TF.S_DEV, TF.S_FORMED)
      and r9["delta_score"] > 0
      and ea["ferm"]["deltas"] >= 5)

# ── ⑩ 等待更多信息 → 失去价值（无增量的思想）────────────────
kg2 = KnowledgeGraph()
kg2.add_node(Node(id="特斯拉", graph_space="semantic", confidence=0.6))
kg2.add_node(Node(id="孤念", graph_space="self", extra_attrs={
    "type": "communication_intention", "status": "ready",
    "basis": ["特斯拉"], "activation": 0.5, "kind": "communication"}))
ea2 = kg2.nodes["孤念"].extra_attrs
TF.tick(kg2, kg2.nodes["孤念"], ea2, now=1000.0)         # 建基线
TF.tick(kg2, kg2.nodes["孤念"], ea2,
        now=1000.0 + TF.WAIT_T + 10)                      # 无增量超时
state_wait = ea2["ferm"]["state"]
check("⑩a 无增量超时 → 等待更多信息", state_wait == TF.S_WAIT)
TF.tick(kg2, kg2.nodes["孤念"], ea2,
        now=1000.0 + TF.WAIT_T + TF.FADE_T + 100)         # 等待再超时
check("⑩b 等待再超时 → 已失去价值（faded）",
      ea2["ferm"]["state"] == TF.S_FADED)
check("⑩c faded 不再续命（hold_multiplier 回 1，估值出局）",
      TF.hold_multiplier(ea2) == 1.0 and not TF.is_valuable(ea2))

# ── ⑪ 衰减保护三钩 ─────────────────────────────────────────
ea["ferm"]["state"] = TF.S_DEV                # 回到发展中
ea["ferm"]["hold_until"] = 2000.0
check("⑪a stale 窗口倍率：发展中 ×4", TF.hold_multiplier(ea) == 4.0)
check("⑪b damp 下限：发展中 0.7", TF.damp_floor(ea) == 0.7)
check("⑪c discard_hold：hold 期内托底", TF.discard_hold(ea, now=1500.0))
check("⑪d hold 过期不托底（买时间不买永生）",
      not TF.discard_hold(ea, now=2500.0))

# ── ⑫ 快照不含 activation（注意力不是认知）────────────────
snap = TF._snapshot(kg, ["特斯拉"])
act_before = kg.nodes["特斯拉"].activation
kg.nodes["特斯拉"].activation = 0.01
snap2 = TF._snapshot(kg, ["特斯拉"])
kg.nodes["特斯拉"].activation = act_before
check("⑫ 激活变化不进快照（衰减不会被误计为认知增量）", snap == snap2)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
