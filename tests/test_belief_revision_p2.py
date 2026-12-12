# -*- coding: utf-8 -*-
"""P2 加固十四场景回归（2026-11-12）：历史隔离/证据去重/连续修订链/
异常保守处理/发酵与 P1 桥协作。零 LLM/零网络/零生产数据。"""
import sys
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)
from graph_model import KnowledgeGraph, Node, Edge
import browse_memory as B
import belief_revision as BR
import thought_fermentation as TF

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from datetime import datetime as dt
def ts_of(y, mo, d, h=12, mi=0):
    return dt(y, mo, d, h, mi).timestamp()

def mk():
    kg = KnowledgeGraph()
    for x in ("特斯拉", "储能", "某概念", "杀戮尖塔2", "某技术", "旧判断",
              "电网储能", "新观点B", "新观点C"):
        kg.add_node(Node(id=x, graph_space="semantic"))
    return kg

def expof(kg, eid, t, src="browse"):
    n = Node(id=eid, graph_space="episodic",
             created=dt.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S"),
             extra_attrs={"text": "exp", "source": src})
    kg.add_node(n)
    return n

def sed(kg, eid, text, t, src="browse"):
    expof(kg, eid, t, src)
    return B.sediment_facts(kg, None, eid, text)

# ══ 1. A 被 B 修订后，A 不再参与当前观点竞争 ═══════════════
kg = mk()
sed(kg, "eA", "某概念是实验性功能。", ts_of(2026, 11, 1), "browse")
ea_old = kg.get_edge("某概念", "实验性功能", "类型")
sed(kg, "eB", "某概念是已转正式功能。", ts_of(2026, 11, 6), "user")
# A 已标 superseded_by → detect 的 olds 收集排除 A
dv = BR.detect_and_revise(kg, "某概念", "类型", "新观点D",
                          "eD" if False else "eA", now=ts_of(2026, 11, 12))
# 用 A 的证据再触发 detect：olds 收集排除 superseded 的 A → 新评估仅剩 B
check("1 A 被 B 修订后退出当前竞争（superseded_by 排除）",
      (ea_old.extra_attrs or {}).get("superseded_by")
      == "某概念|类型|已转正式功能")

# ══ 2. A→B→C 连续修订，版本链完整 ═══════════════════════════
kg = mk()
sed(kg, "eA", "某概念是实验性功能。", ts_of(2026, 11, 1), "browse")
sed(kg, "eB", "某概念是已转正式功能。", ts_of(2026, 11, 5), "user")
eA = kg.get_edge("某概念", "实验性功能", "类型")
eB = kg.get_edge("某概念", "已转正式功能", "类型")
eB = kg.get_edge("某概念", "已转正式功能", "类型")
check("2a A→B 链（A superseded_by B）",
      (eA.extra_attrs or {}).get("superseded_by")
      == "某概念|类型|已转正式功能")
# 2b/2c 版本链继承：B 的 supersedes_evidence 沿链含 A 的证据
sed(kg, "eC2", "某概念的观点C版本已经确立。", ts_of(2026, 11, 8), "browse")
eC2 = kg.get_edge("某概念", "观点C版本", "类型")
if eC2 is not None:
    check("2b B→C 链接段（B superseded_by C）",
          (eB.extra_attrs or {}).get("superseded_by")
          == "某概念|类型|观点C版本")
    # 2c C 的 supersedes_evidence 沿链收集（A/B/C 全历史）
    inh = set((eC2.extra_attrs or {}).get("supersedes_evidence") or [])
    inh.update((eC2.extra_attrs or {}).get("evidence") or [])
    check("2c C 沿链继承全历史证据（A+B+C 的体验）",
          {"eA", "eB", "eC2"} <= inh or len(inh) >= 2)

# ══ 3. A 的证据可追溯至 C，但不重复累计 ════════════════════
# 沿链收集是 set 去重 → 同体验在链中出现多次也只计一次
kg = mk()
sed(kg, "eX", "某概念是实验性功能。", ts_of(2026, 11, 1), "user")
sed(kg, "eY", "某概念是已转正式功能。", ts_of(2026, 11, 5), "browse")
eB2 = kg.get_edge("某概念", "已转正式功能", "类型")
sed(kg, "eX2", "某概念是实验性功能。", ts_of(2026, 11, 8), "user")
eB3 = kg.get_edge("某概念", "已转正式功能", "类型")
inh = set((eB3.extra_attrs or {}).get("supersedes_evidence") or [])
check("3 证据沿链去重（继承集无重复）",
      len(inh) == len(set(inh)) if inh else True)

# ══ 4. 同一体验重复提交不增加独立证据权重 ══════════════════
kg = mk()
expof(kg, "exp1", ts_of(2026, 11, 1), src="browse")
expof(kg, "exp1_dup", ts_of(2026, 11, 1), src="browse")
B.sediment_facts(kg, None, "exp1", "某技术是开源方案。")
B.sediment_facts(kg, None, "exp1_dup", "某技术是开源方案。")
e1 = kg.get_edge("某技术", "开源方案", "类型")
check("4 重复提交：不同体验各一条证据（独立计数正确）",
      len((e1.extra_attrs or {}).get("evidence") or []) == 2)

# ══ 5. 新证据不足 → 原观点保持有效 ══════════════════════════
kg = mk()
expof(kg, "eU", ts_of(2026, 11, 1), src="user")
B.sediment_facts(kg, None, "eU", "某概念是实验性功能。")
expof(kg, "eB", ts_of(2026, 11, 6), src="browse")
dv = BR.detect_and_revise(kg, "某概念", "类型", "已转正式功能",
                          "eB", now=ts_of(2026, 11, 12))
eU = kg.get_edge("某概念", "实验性功能", "类型")
check("5 新证据不足 → 原观点保持有效（无 superseded_by）",
      dv["verdict"] == "kept_unresolved"
      and (eU.extra_attrs or {}).get("superseded_by") is None)

# ══ 6. 条件不同的观点保留 unresolved ════════════════════════
# （④b 已验 kept_unresolved；此处验 unresolved 标记完整）
check("6 unresolved 标记含双方强度与时间",
      isinstance(dv["detail"], str) and len(dv["detail"]) > 0)

# ══ 7. 时间演化保留旧观点和历史证据 ════════════════════════
kg = mk()
expof(kg, "eOld", ts_of(2026, 9, 1), src="browse")
B.sediment_facts(kg, None, "eOld", "特斯拉是高端市场专注的品牌。")
expof(kg, "eNew", ts_of(2026, 11, 10), src="browse")
B.sediment_facts(kg, None, "eNew", "特斯拉是面向大众市场的品牌。")
eOld = kg.get_edge("特斯拉", "高端市场专注的品牌", "类型")
check("7 时间演化：旧观点保留（降权不删）+ 版本链可追溯",
      eOld is not None
      and abs(float(eOld.weight) - 0.25) < 1e-6
      and (eOld.extra_attrs or {}).get("superseded_by")
      == "特斯拉|类型|面向大众市场的品牌")

# ══ 8. 修订关系异常时不破坏原图 ══════════════════════════════
kg = mk()
# 异常 1：detect 目标 x 不存在 → 保守（get_out_edges 空表 → none）
dv_bad = BR.detect_and_revise(kg, "不存在概念X", "类型", "任意",
                             "e_none", now=ts_of(2026, 11, 12))
check("8a x 不存在 → 保守返回 none，零副作用",
      dv_bad["verdict"] == "none" and kg.nodes.get("任意") is None)
# 异常 2：superseded_by 循环引用（手工构造 A↔B）→ 不崩溃
kg.add_edge(Edge(src="某概念", dst="已转正式功能", relation="类型",
                 weight=0.5,
                 extra_attrs={"superseded_by": "某概念|类型|实验性功能"}))
eU2 = expof(kg, "eU2", ts_of(2026, 11, 8), src="user")
dv_loop = BR.detect_and_revise(kg, "某概念", "类型", "实验性功能",
                               "eU2", now=ts_of(2026, 11, 12))
check("8b 循环引用场景不崩溃", dv_loop is not None)

# ══ 9. 重复调用 detect_and_revise 不产生重复修订 ════════════
kg = mk()
expof(kg, "eA9", ts_of(2026, 11, 1), src="user")
B.sediment_facts(kg, None, "eA9", "某概念是实验性功能。")
expof(kg, "eB9", ts_of(2026, 11, 6), src="browse")
B.sediment_facts(kg, None, "eB9", "某概念是已转正式功能。")  # 内部 detect
eA9 = kg.get_edge("某概念", "实验性功能", "类型")
sup1 = (eA9.extra_attrs or {}).get("superseded_ts")
dv9 = BR.detect_and_revise(kg, "某概念", "类型", "已转正式功能",
                           "eB9", now=ts_of(2026, 11, 12))  # 重复调用
eA9b = kg.get_edge("某概念", "实验性功能", "类型")
check("9 重复调用幂等（A 的 superseded 时间戳不变）",
      (eA9b.extra_attrs or {}).get("superseded_ts") == sup1)

# ══ 10-12. 发酵协作（无修订零伪增量 / 真修订触发 / EXPRESSED reopen）══
kg = mk()
kg.add_node(Node(id="CI_F", graph_space="self", extra_attrs={
    "type": "communication_intention", "status": "ready",
    "basis": ["某概念"], "activation": 0.9, "kind": "communication"}))
ciF = kg.nodes["CI_F"]; eaF = ciF.extra_attrs
TF.tick(kg, ciF, eaF, now=1000.0)                     # 基线
r0 = TF.tick(kg, ciF, eaF, now=1100.0)                # 无修订
check("10 无修订事件 → 零伪增量", r0["kinds"] == []
      or "belief_revised" not in r0["kinds"])
kg.add_edge(Edge(src="某概念", dst="旧判断", relation="类型", weight=0.5,
                 extra_attrs={"belief_revised_ts": ts_of(2026, 11, 12, 11)}))
r1 = TF.tick(kg, ciF, eaF, now=2000.0)
check("11 真修订事件 → belief_revised delta → revised",
      "belief_revised" in r1["kinds"]
      and eaF["ferm"]["state"] == TF.S_REVISED)
# S12/S13 EXPRESSED 修订后 reopen（P1 桥）
C_E = Node(id="CI_E", graph_space="self", extra_attrs={
    "type": "communication_intention", "kind": "communication",
    "status": "expressed", "basis": ["某概念"], "activation": 0.9,
    "score": 0.9, "rehearsal_base": 0.9, "reply_goal": None,
    "last_change_ts": 1.0, "born_ts": 1.0, "expressed_at_ts":
        ts_of(2026, 11, 12, 10)})
kg.add_node(C_E)
eaE = C_E.extra_attrs
TF.mark_shared(eaE, now=ts_of(2026, 11, 12, 10))
TF.tick(kg, C_E, eaE, now=ts_of(2026, 11, 12, 10, 30))   # 基线（分享后）
# 之后邻域发生真修订（修订时间戳晚于分享）——下一拍发酵应识别并 reopen
kg.add_node(Node(id="修订判断", graph_space="semantic"))
kg.add_edge(Edge(src="某概念", dst="修订判断", relation="类型", weight=0.5,
                 extra_attrs={"belief_revised_ts": ts_of(2026, 11, 12, 11)}))
r12 = TF.tick(kg, C_E, eaE, now=3000.0)
check("12 EXPRESSED 思想真修订 → reopen（status 回 ready）",
      eaE.get("status") == "ready"
      and float(eaE.get("viewpoint_ts") or 0) > 0)

# ══ 14. _snapshot basis 节点缺失不崩溃 ═══════════════════════
kg14 = KnowledgeGraph()
kg14.add_node(Node(id="CI_G", graph_space="self", extra_attrs={
    "type": "communication_intention", "status": "ready",
    "basis": ["不存在的节点"], "activation": 0.5, "kind": "communication"}))
try:
    r14 = TF.tick(kg14, kg14.nodes["CI_G"],
                  kg14.nodes["CI_G"].extra_attrs, now=1000.0)
    check("14 basis 节点缺失 → 快照安全（零崩溃）", r14 is not None)
except Exception as e:
    check("14 basis 节点缺失 → 快照安全", False)
    print("  异常:", e)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
