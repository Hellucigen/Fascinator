# -*- coding: utf-8 -*-
"""双置信账本统一回归（2026-11-12）：三种旧数据形态迁移、冲突保守取低、
幂等、govern_one 只写权威字段。零 LLM/零网络/零生产数据。"""
import sys, time
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)
from graph_model import KnowledgeGraph, Node
import knowledge_intake as KI

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

# ① 形态一：只有 extra conf（旧账）→ 迁到权威字段
kg = KnowledgeGraph()
kg.add_node(Node(id="概念A", graph_space="semantic", confidence=0.0,
                 extra_attrs={"conf": 0.65, "sources": ["e1"]}))
st = KI.migrate_conf_ledger(kg)
na = kg.nodes["概念A"]
check("① 仅旧账 → 权威字段接管 0.65",
      abs(na.confidence - 0.65) < 1e-6
      and abs(na.extra_attrs.get("conf_migrated_from") - 0.65) < 1e-6
      and "conf" not in na.extra_attrs and st["moved"] == 1)

# ② 形态二：两者都有且不同 → 保守取低 + 追溯
kg.add_node(Node(id="概念B", graph_space="semantic", confidence=0.75,
                 extra_attrs={"conf": 0.5}))
st2 = KI.migrate_conf_ledger(kg)
nb = kg.nodes["概念B"]
check("② 双账冲突 → 保守取低 0.5 + 追溯记录",
      abs(nb.confidence - 0.5) < 1e-6
      and abs(nb.extra_attrs.get("conf_migrated_from") - 0.5) < 1e-6
      and st2["conflicts"] == 1)

# ③ 形态三：只有权威字段 → 零操作
kg.add_node(Node(id="概念C", graph_space="semantic", confidence=0.7))
before = kg.nodes["概念C"].confidence
KI.migrate_conf_ledger(kg)
check("③ 仅权威字段零操作", abs(kg.nodes["概念C"].confidence - before) < 1e-6
      and "conf" not in (kg.nodes["概念C"].extra_attrs or {}))

# ④ 幂等：重复执行不改已统一数据
v_a, v_b = kg.nodes["概念A"].confidence, kg.nodes["概念B"].confidence
KI.migrate_conf_ledger(kg)
check("④ 幂等（二跑数值不变、无新增迁移）",
      abs(kg.nodes["概念A"].confidence - v_a) < 1e-6
      and abs(kg.nodes["概念B"].confidence - v_b) < 1e-6
      and "conf" not in (kg.nodes["概念A"].extra_attrs or {}))

# ⑤ govern_one 写权威字段（治理批新路径验证）
class Emb:
    def ready(self): return True
    def search(self, q, top_k=3, min_similarity=0.4): return []
kg6 = KnowledgeGraph()
kg6.add_node(Node(id="Act1", graph_space="episodic", extra_attrs={"text": "t"}))
r = KI.govern_one(kg6, lambda: Emb(), kg6.nodes["Act1"], ["全新实体Z"])
cz = kg6.nodes.get("全新实体Z")
check("⑤ govern_one 新建只写权威字段（extra conf 不再产生）",
      cz is not None and abs(cz.confidence - 0.5) < 1e-6
      and "conf" not in (cz.extra_attrs or {}))
r2 = KI.govern_one(kg6, lambda: Emb(), kg6.nodes["Act1"], ["全新实体Z"])
check("⑥ 独立来源投票写权威字段（conf 0.5→0.65）",
      abs(kg6.nodes["全新实体Z"].confidence - 0.65) < 1e-6
      and len(kg6.nodes["全新实体Z"].extra_attrs["sources"]) == 1)

# ⑦ 迁移触发在夜间批（intake_beat 开头调用）
import inspect
src = inspect.getsource(KI.intake_beat)
check("⑦ intake_beat 开头挂幂等迁移", "migrate_conf_ledger" in src)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
