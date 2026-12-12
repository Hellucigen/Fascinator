# -*- coding: utf-8 -*-
"""知识治理管线回归（2026-11-11）：语义查重/合并/新建挂钩/来源投票。
零真实 LLM（stub）、零真实嵌入（stub embed_fn）、零生产数据。"""
import sys, os, time
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.basicConfig(level=logging.CRITICAL)
from graph_model import KnowledgeGraph, Node
from knowledge_intake import (normalize, extract_entities, govern_one,
                              find_ungoverned, _semantic_dedup)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

# ① 归一
check("①a NFKC+casefold", normalize(" Ｃｌａｕｄｅ Fable！") == "claude fable")

# ② LLM 抽取：正常 / 坏输出 fail-open
class LLM:
    def __init__(self, out): self.out = out
    def __call__(self, msgs):
        t = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if self.out == "boom": raise RuntimeError("x")
        return type("R", (), {"content": self.out})()
r = extract_entities(LLM('废话{"entities": ["Claude Fable 5.2", "孤独"]}'), "逛到个东西")
check("②a 抽出命名物（stub 绕过 prompt 引导，抽象词由调用方滤）",
      r == ["claude fable 5.2", "孤独"])
check("②b 坏输出 fail-open 空", extract_entities(LLM("boom"), "x") == [])

kg = KnowledgeGraph()
kg.add_node(Node(id="Claude Fable", graph_space="semantic",
                 activation=0.6, extra_attrs={}))
kg.add_node(Node(id="特斯拉", graph_space="semantic",
                 activation=0.9, extra_attrs={}))

class Emb:
    """stub 嵌入器：查 "fable 5.2" 撞已有 Claude Fable（同一物）。"""
    def __init__(self): self.called = 0
    def ready(self): return True
    def search(self, q, top_k=3, min_similarity=0.4):
        self.called += 1
        cands = []
        if "fable" in q.lower(): cands.append(("Claude Fable", 0.95))
        if q == "新概念X": cands.append(("特斯拉", 0.6))
        # 遵守接口契约：min_similarity 由实现方过滤（生产 faiss 同语义）
        return [(i, s_) for i, s_ in cands if s_ >= min_similarity]
emb = (lambda: _e) if False else None
emb = Emb()

# ③ 新建：出处边+初建联想边+conf 基线——孤概念禁止
exp1 = Node(id="Activity_sim_1", graph_space="episodic",
            extra_attrs={"text": "逛到 Claude Fable"})
kg.add_node(exp1)
r1 = govern_one(kg, lambda: emb, exp1, ["Claude Fable 5.2"])
cn = kg.get_node("claude fable 5.2")
check("③a 语义查重撞中已有 → 合并不新建",
      r1["created"] == 0 and r1["merged"] == 1 and cn is None)
merged_node = kg.get_node("Claude Fable")
check("③b 合并：提及边+来源计数+conf 抬升",
      any(e.dst == "Claude Fable" and e.relation == "涉及"
          for e in kg.get_out_edges("Activity_sim_1"))
      and len((merged_node.extra_attrs or {}).get("sources") or []) == 1
      and abs(float(merged_node.confidence) - 0.65) < 1e-6)

# ④ 真新概念：新建+出生证+最近邻挂钩（孤概念禁止）
exp2 = Node(id="Activity_sim_2", graph_space="episodic",
            extra_attrs={"text": "看到 新概念X"})
kg.add_node(exp2)
r2 = govern_one(kg, lambda: emb, exp2, ["新概念X"])
cn2 = kg.get_node("新概念X")
outs_c = {(e.dst, e.relation) for e in kg.get_out_edges("新概念X")}
outs_e = {(e.dst, e.relation) for e in kg.get_out_edges("Activity_sim_2")}
check("④a 新建：出处边（体验→概念）+初建联想边（保底生存线）",
      ("新概念X", "涉及") in outs_e and ("特斯拉", "相关") in outs_c)
check("④b 新建 conf=基线 0.5",
      abs(float(cn2.confidence) - 0.5) < 1e-6)

# ⑤ 来源投票：第二个独立体验提同一概念 → conf 再抬
exp3 = Node(id="Activity_sim_3", graph_space="episodic",
            extra_attrs={"text": "又见 新概念X"})
kg.add_node(exp3)
govern_one(kg, lambda: emb, exp3, ["新概念X"])
check("⑤ 多源投票 conf=0.8（0.5+0.15×2 源）",
      abs(float(kg.get_node("新概念X").confidence) - 0.8) < 1e-6
      and len(kg.get_node("新概念X").extra_attrs["sources"]) == 2)

# ⑥ 治理盖章 + find_ungoverned 只找没治过的
check("⑥a governed_ts 盖章", bool(exp1.extra_attrs.get("governed_ts")))
todo = find_ungoverned(kg, 8)
check("⑥b 待治理队列排除已挂边的体验",
      all(str(n.id) not in ("Activity_sim_1", "Activity_sim_2",
                            "Activity_sim_3") for n in todo))

# ⑦ 字面先行：已有同名节点直接命中，不烧嵌入
emb2 = Emb()
same = _semantic_dedup(lambda: emb2, "Claude Fable", kg)
check("⑦ 字面命中先行（嵌入器零调用）",
      same == "Claude Fable" and emb2.called == 0)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
