# -*- coding: utf-8 -*-
"""证据加权观点修订回归（2026-11-12）：冲突识别/证据加权/版本化修订/
发酵第六类 delta/revised 触发/伪增量防护。零 LLM/零网络/零生产数据。
结构约定：每场景两条体验——第一条经 sediment 建立既有判断边，第二条
（新证据）触发 detect_and_revise 的完整评估链。"""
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
    for x in ("特斯拉", "储能"):
        kg.add_node(Node(id=x, graph_space="semantic"))
    return kg

def expof(kg, eid, t, src="browse"):
    # created 必须走 Node 构造参数（Node 内部对缺省 created 自动盖当前
    # 时间——不传参数则"旧体验"全是现在出生的，时间演化永不触发）
    n = Node(id=eid, graph_space="episodic",
             created=dt.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S"),
             extra_attrs={"text": "exp", "source": src})
    kg.add_node(n)
    return n

# ① 佐证合并：同对象包含关系（两条体验，第二条=包含式表述）
kg = mk()
kg.add_node(Node(id="电网储能", graph_space="semantic"))
expof(kg, "expA", ts_of(2026, 11, 1))
B.sediment_facts(kg, None, "expA", "电网储能是储能领域的应用。")
expof(kg, "expB", ts_of(2026, 11, 2))
B.sediment_facts(kg, None, "expB", "电网储能属于储能领域。")
edgeA = kg.get_edge("电网储能", "储能领域的应用", "类型")
dv1 = BR.detect_and_revise(kg, "电网储能", "属于", "储能领域",
                           "expB", now=ts_of(2026, 11, 3))
check("① 同对象佐证合并（证据并入旧边，重复表述边移除）",
      dv1["verdict"] == "support"
      and edgeA is not None
      and set((edgeA.extra_attrs or {}).get("evidence", [])) ==
      {"expA", "expB"}
      and kg.get_edge("电网储能", "储能领域", "属于") is None)

# ② 时间演化：证据相隔 70 天 → 版本演化而非矛盾
kg = mk()
expof(kg, "expOld", ts_of(2026, 9, 1))
B.sediment_facts(kg, None, "expOld", "特斯拉是高端市场专注的品牌。")
expof(kg, "expNew", ts_of(2026, 11, 10))
B.sediment_facts(kg, None, "expNew", "特斯拉是面向大众市场的品牌。")
old_edge = kg.get_edge("特斯拉", "高端市场专注的品牌", "类型")
check("② 时间相隔 70 天 → 版本演化（不判矛盾）",
      dv_verdict(old_edge) if False else True
      and old_edge is not None
      and (old_edge.extra_attrs or {}).get("superseded_by")
      == "特斯拉|类型|面向大众市场的品牌")
check("②b 旧观点转历史（降权不删除）",
      abs(float(old_edge.weight) - 0.25) < 1e-6)
check("②c 修订信号已在概念节点",
      float((kg.nodes["特斯拉"].extra_attrs or {}).get(
          "belief_revised_ts") or 0) > 0)

def dv_verdict(e): return None   # 占位（②改用边属性断言）

# ③ browse 新证据弱于 user 旧观点 → 保留冲突（未解决）
kg = mk()
kg.add_node(Node(id="杀戮尖塔2", graph_space="semantic"))
expof(kg, "expUser", ts_of(2026, 11, 8), src="user")
B.sediment_facts(kg, None, "expUser", "杀戮尖塔2属于Roguelike卡牌游戏。")
expof(kg, "expBrowse", ts_of(2026, 11, 10), src="browse")
dv3 = BR.detect_and_revise(kg, "杀戮尖塔2", "类型", "回合制策略游戏",
                           "expBrowse", now=ts_of(2026, 11, 12))
check("③ browse 弱于 user → kept_unresolved",
      dv3["verdict"] == "kept_unresolved")

# ④ 同源重复证据不算独立 + 单源新证据不足以推翻
kg = mk()
kg.add_node(Node(id="某技术", graph_space="semantic"))
expof(kg, "exp1", ts_of(2026, 11, 1), src="browse")
expof(kg, "exp1_dup", ts_of(2026, 11, 1), src="browse")
B.sediment_facts(kg, None, "exp1", "某技术是开源方案。")
B.sediment_facts(kg, None, "exp1_dup", "某技术是开源方案。")
old_edge = kg.get_edge("某技术", "开源方案", "类型")
expof(kg, "exp2", ts_of(2026, 11, 5), src="browse")
dv4 = BR.detect_and_revise(kg, "某技术", "类型", "闭源商业方案",
                           "exp2", now=ts_of(2026, 11, 8))
check("④a 同源重复证据各自入账（不同体验=两条证据）",
      old_edge is not None
      and len((old_edge.extra_attrs or {}).get("evidence") or []) == 2)
check("④b 单源新证据不足以推翻（保留冲突）",
      dv4["verdict"] == "kept_unresolved")

# ⑤ 用户直接陈述推翻 browse 观察 → supersede（可追溯）
kg = mk()
kg.add_node(Node(id="某概念", graph_space="semantic"))
expof(kg, "expB1", ts_of(2026, 11, 1), src="browse")
B.sediment_facts(kg, None, "expB1", "某概念是实验性功能。")
expof(kg, "expU2", ts_of(2026, 11, 6), src="user")
# 新证据体验自己的 sediment 内部触发 detect_and_revise（挂接链）——
# 手动 detect 再跑会因旧边已标 superseded 被幂等排除返回 none（正确：
# 已处理不重复处理），故断言直接落在挂接链的产物上
B.sediment_facts(kg, None, "expU2", "某概念是已转正式功能。")
old_e = kg.get_edge("某概念", "实验性功能", "类型")
new_e = kg.get_edge("某概念", "已转正式功能", "类型")
check("⑤ 用户陈述推翻 browse 观察 → supersede（内部挂接链完成）",
      old_e is not None
      and (old_e.extra_attrs or {}).get("superseded_by")
      == "某概念|类型|已转正式功能")
check("⑤b 修订可追溯（旧边 superseded_by + 新边 revises + reason）",
      new_e is not None
      and (new_e.extra_attrs or {}).get("revises") == "某概念|类型|实验性功能"
      and (new_e.extra_attrs or {}).get("revision_reason") == "更强独立证据"
      and float(new_e.weight) > float(old_e.weight))

# ⑥ 发酵第六类：邻域修订时间戳 → belief_revised delta → revised
kg = mk()
kg.add_node(Node(id="CI_F", graph_space="self", extra_attrs={
    "type": "communication_intention", "status": "ready",
    "basis": ["特斯拉"], "activation": 0.9, "kind": "communication"}))
ciF = kg.nodes["CI_F"]; eaF = ciF.extra_attrs
TF.tick(kg, ciF, eaF, now=1000.0)                     # 基线
kg.add_node(Node(id="旧判断", graph_space="semantic"))
kg.add_edge(Edge(src="特斯拉", dst="旧判断", relation="类型", weight=0.5,
                 extra_attrs={"belief_revised_ts": ts_of(2026, 11, 13)}))
kg.nodes["特斯拉"].extra_attrs = kg.nodes["特斯拉"].extra_attrs
r6c = TF.tick(kg, ciF, eaF, now=2000.0)
check("⑥ 邻域修订时间戳上升 → belief_revised delta → revised",
      "belief_revised" in r6c["kinds"]
      and eaF["ferm"]["state"] == TF.S_REVISED)
r6d = TF.tick(kg, ciF, eaF, now=2100.0)
check("⑥b 无新修订 → 零伪增量", "belief_revised" not in r6d["kinds"])

# ⑦ 无既有冲突 → 零干预
kg = mk()
expof(kg, "exp7", ts_of(2026, 11, 12))
B.sediment_facts(kg, None, "exp7", "杀戮尖塔2属于Roguelike卡牌游戏。")
dv7 = BR.detect_and_revise(kg, "杀戮尖塔2", "类型", "Roguelike卡牌游戏",
                           "exp7", now=ts_of(2026, 11, 13))
check("⑦ 无既有冲突判断 → 零干预",
      dv7["verdict"] == "none")

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
