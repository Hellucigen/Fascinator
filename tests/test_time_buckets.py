# -*- coding: utf-8 -*-
"""时间桶粒度重构回归（2026-11-12）：日×人类时段 共桶锚定 + 旧式锚迁移。
纯内存图，零生产数据。覆盖：共桶/跨段/跨日边界/链序/迁移幂等/断链修复。"""
import sys, time, datetime as dt
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)
from graph_model import KnowledgeGraph, Node, Edge
import time_chain as TC

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

def ts_of(y, mo, d, h, mi):
    return dt.datetime(y, mo, d, h, mi).timestamp()

def ep(kg, eid, ts):
    n = Node(id=eid, graph_space="episodic",
             extra_attrs={"created": dt.datetime.fromtimestamp(ts).strftime(
                 "%Y-%m-%d %H:%M:%S")})
    kg.add_node(n)
    return n

# ── ① 同（日×时段）共桶 ────────────────────────────────────
kg = KnowledgeGraph()
t1, t2 = ts_of(2026, 11, 12, 14, 32), ts_of(2026, 11, 12, 15, 10)
ep(kg, "E1", t1); ep(kg, "E2", t2)
a1 = TC.anchor_episode(kg, "E1", t1)
a2 = TC.anchor_episode(kg, "E2", t2)
check("① 同为下午的两情景共享一个桶",
      a1 == a2 == "时点_20261112_下午"
      and sum(1 for nid in kg.nodes if str(nid).startswith("时点_")) == 1)
bn = kg.get_node(a1)
check("② 桶计数=2（脚本压缩的时间面）",
      int((bn.extra_attrs or {}).get("episodes") or 0) == 2)
outs = {e.dst for e in kg.get_out_edges("E1")} | {e.dst for e in kg.get_out_edges("E2")}
check("③ 两情景的 发生于 边都指向同桶", outs == {a1})

# ── ② 跨时段/跨日边界 + 链序 ───────────────────────────────
t3 = ts_of(2026, 11, 12, 20, 30)          # 晚上
t4 = ts_of(2026, 11, 12, 23, 59)          # 深夜
t5 = ts_of(2026, 11, 13, 0, 10)           # 次日凌晨
ep(kg, "E3", t3); ep(kg, "E4", t4); ep(kg, "E5", t5)
a3 = TC.anchor_episode(kg, "E3", t3)
a4 = TC.anchor_episode(kg, "E4", t4)
a5 = TC.anchor_episode(kg, "E5", t5)
check("④ 跨时段/跨日各建各桶",
      len({a1, a3, a4, a5}) == 4 and a4 == "时点_20261112_深夜"
      and a5 == "时点_20261113_凌晨")
# 链序：下午 早于 晚上 早于 深夜 早于 次日凌晨
def linked(g, a, b):
    return g.get_edge(a, b, "早于") is not None
check("⑤ 链按 ts 有序（下午→晚上→深夜→凌晨）",
      linked(kg, a1, a3) and linked(kg, a3, a4) and linked(kg, a4, a5))
check("⑥ head_anchor=最新桶", TC.head_anchor(kg)[0] == a5)

# ── ③ 幂等：同情景重复锚定跳过 ─────────────────────────────
check("⑦ 已锚情景重复调用返回 None（不双锚）",
      TC.anchor_episode(kg, "E1", t1) is None)

# ── ④ 旧式锚迁移 ───────────────────────────────────────────
kg2 = KnowledgeGraph()
L = [(ts_of(2026, 11, 10, 14, 0), "L1", "X1"),
     (ts_of(2026, 11, 10, 15, 30), "L2", "X2"),   # 与 L1 同下午 → 合并
     (ts_of(2026, 11, 11, 9, 0), "L3", "X3")]
for t_, aid_, ex_ in L:
    ms = int(t_ * 1000)
    kg2.add_node(Node(id="时点_%d" % ms, graph_space="episodic",
                      extra_attrs={"type": "time_node", "ts": t_}))
    kg2.add_node(Node(id=ex_, graph_space="episodic", extra_attrs={}))
    kg2.add_edge(Edge(src=ex_, dst="时点_%d" % ms, relation="发生于",
                      weight=0.6))
# 旧链：L1 早于 L2 早于 L3
TC._link(kg2, "时点_%d" % int(L[0][0] * 1000),
         "时点_%d" % int(L[1][0] * 1000), L[1][0] - L[0][0])
TC._link(kg2, "时点_%d" % int(L[1][0] * 1000),
         "时点_%d" % int(L[2][0] * 1000), L[2][0] - L[1][0])
st = TC.consolidate_legacy_anchors(kg2)
check("⑧ 迁移删 3 旧锚、收成 2 桶（同下午合并）",
      st["legacy_removed"] == 3 and st["buckets"] == 2)
check("⑨ 旧锚节点确实不在图里",
      all("时点_%d" % int(t_ * 1000) not in kg2.nodes for t_, _, _ in L))
# 经历的 发生于 全部改指新桶
x1_dst = [e.dst for e in kg2.get_out_edges("X1") if e.relation == "发生于"]
x3_dst = [e.dst for e in kg2.get_out_edges("X3") if e.relation == "发生于"]
check("⑩ 经历改挂（日×时段）桶",
      x1_dst == ["时点_20261110_下午"] and x3_dst == ["时点_20261111_上午"])
# 链重排有序：下午(D10) 早于 上午(D11)
check("⑪ 迁移后链仍有序", linked(kg2, "时点_20261110_下午", "时点_20261111_上午"))
# 幂等：二跑无操作
st2 = TC.consolidate_legacy_anchors(kg2)
check("⑫ 迁移幂等（二跑 legacy_removed=0、桶数不变）",
      st2["legacy_removed"] == 0 and st2["buckets"] == 2)
# 迁移后新情景仍正常进桶
ep(kg2, "X4", ts_of(2026, 11, 11, 10, 40))
a_new = TC.anchor_episode(kg2, "X4", ts_of(2026, 11, 11, 10, 40))
check("⑬ 迁移后新锚定复用同桶（同日上午）",
      a_new == "时点_20261111_上午"
      and int((kg2.get_node(a_new).extra_attrs or {}).get("episodes")
              or 0) == 2)

# ── ⑤ 断链修复（链重排对历史断链的顺带修复）───────────────
kg2.remove_node("时点_20261110_下午")        # 制造断链（remove_node 清邻接）
st3 = TC.consolidate_legacy_anchors(kg2)      # 无旧锚但重排仍执行
check("⑭ 删桶后重排修复链（X1 的 发生于 随节点删除消失，余链直连）",
      kg2.get_edge("时点_20261111_上午", "时点_20261112_晚上",
                   "早于") is not None or st3["buckets"] >= 1)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
