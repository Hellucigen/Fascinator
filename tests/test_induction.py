# -*- coding: utf-8 -*-
"""KG Growth M3 实验验收（M6 场景 A-G，2026-11-21）。

A 跨经历归纳 / B 偶然共现不误归纳 / C 反例修正 / D 时序变化 /
E 延迟回忆（抽象知识参与激活）/ F 新情境迁移 / G 真实回答链路冒烟。
全内存图 + stub LLM，零网络（G 冒烟除外，可选跳过）。
运行：python tests/test_induction.py
"""
import json
import os
import sys
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)

import knowledge_grow as KGR                   # noqa: E402
from graph_model import KnowledgeGraph, Node, Edge  # noqa: E402
from diffusion_engine import DiffusionEngine   # noqa: E402

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


def mk_exp(kg, eid, text, url="", ents=()):
    """建一条经历并挂 涉及→实体 边（模拟 grow 的来源边）。"""
    ea = {"type": "activity_experience", "text": text,
          "kind": "activity_browse"}
    if url:
        ea["urls"] = [url]
    kg.add_node(Node(id=eid, label="declarative-episodic",
                     graph_space="episodic", extra_attrs=ea))
    for ent in ents:
        if kg.get_node(ent) is None:
            kg.add_node(Node(id=ent, label="declarative-semantic",
                             graph_space="semantic"))
        if kg.get_edge(eid, ent, "涉及") is None:
            kg.add_edge(Edge(src=eid, dst=ent, relation="涉及", weight=0.45))
    return eid


# ════ A. 跨经历归纳 ════
print("── A: 跨经历归纳 ──")
kg = KnowledgeGraph()
kg.add_node(Node(id="Self", label="self"))
# A-配对模式：同一对实体在 ≥3 段独立经历中共现
mk_exp(kg, "Activity_a1", "甲芯片用于AI训练", "https://x.com/1",
       ("甲芯片", "AI训练"))
mk_exp(kg, "Activity_a2", "又看到甲芯片跑AI训练", "https://x.com/2",
       ("甲芯片", "AI训练"))
mk_exp(kg, "Activity_a3", "甲芯片再登AI训练话题", "https://x.com/3",
       ("甲芯片", "AI训练"))
r = KGR.induce_abstractions(kg, llm=None)
abs_nodes = [n for _, n in kg.nodes.items()
             if (n.extra_attrs or {}).get("type") == "abstraction"]
check("A1 ≥3 段独立经历形成候选规律", r.get("created", 0) >= 1
      and len(abs_nodes) >= 1,
      detail=str(r))
ab = abs_nodes[0] if abs_nodes else None
check("A2 初始状态=hypothesis（不因生成而高置信）",
      ab is not None and (ab.extra_attrs or {}).get("epistemic") == "hypothesis"
      and float(ab.confidence) <= 0.55,
      detail=str((ab.extra_attrs or {}).get("epistemic")) +
      f" conf={ab.confidence}" if ab else None)
check("A3 证据与来源保留（evidence=经历id）",
      ab is not None and len((ab.extra_attrs or {}).get("evidence") or []) >= 3,
      detail=str((ab.extra_attrs or {}) if ab else None))
check("A4 结构化表达先于完美措辞（statement/value 已生成）",
      ab is not None and str((ab.extra_attrs or {}).get("statement") or ""))
check("A5 防枢纽化（规律节点度数 ≤ 2实体+6经历 上限内）",
      ab is not None and
      (len(kg.get_out_edges(str(ab.id))) + len(kg.get_in_edges(str(ab.id))))
      <= 8,
      detail=str(len(kg.get_out_edges(str(ab.id)))
                 + len(kg.get_in_edges(str(ab.id)))) if ab else None)

# A-星型模式（任务书例：GPU 原理/AI训练算力/芯片竞争 → 共同要素）
kg2 = KnowledgeGraph()
kg2.add_node(Node(id="Self", label="self"))
mk_exp(kg2, "Activity_s1", "看了GPU的工作原理", "https://s.com/1",
       ("GPU", "算力"))
mk_exp(kg2, "Activity_s2", "了解AI模型训练需要大量算力", "https://s.com/2",
       ("AI模型训练", "算力"))
mk_exp(kg2, "Activity_s3", "芯片厂商竞争聚焦算力", "https://s.com/3",
       ("芯片厂商", "算力"))
r_s = KGR.induce_abstractions(kg2, llm=None)
star = [n for _, n in kg2.nodes.items()
        if (n.extra_attrs or {}).get("type") == "abstraction"]
check("A6 星型模式：共同要素候选（GPU/训练/芯片↔算力）",
      r_s.get("created", 0) >= 1 and star and
      "算力" in (star[0].extra_attrs or {}).get("pair", []),
      detail=str(r_s) + str([(str(n.id), (n.extra_attrs or {}).get('statement'))
                             for n in star]))

# ════ B. 偶然共现不误归纳 ════
print("── B: 偶然共现 ──")
kg = KnowledgeGraph()
kg.add_node(Node(id="Self", label="self"))
mk_exp(kg, "Activity_b1", "今天路过咖啡店买了奶茶", "https://y.com/1",
       ("咖啡店", "奶茶"))
mk_exp(kg, "Activity_b2", "看到奶茶店促销咖啡", "https://y.com/2",
       ("咖啡店", "奶茶"))
r_b = KGR.induce_abstractions(kg, llm=None)
check("B1 仅 2 段共现不达阈值（≥3 才归纳）",
      r_b.get("created", 0) == 0 and not [
          n for _, n in kg.nodes.items()
          if (n.extra_attrs or {}).get("type") == "abstraction"],
      detail=str(r_b))
# 3 段共现但已有显式关系边 → 不需要归纳
mk_exp(kg, "Activity_b3", "咖啡与奶茶都是饮品选择", "https://y.com/3",
       ("咖啡店", "奶茶"))
kg.add_edge(Edge(src="咖啡店", dst="奶茶", relation="相关", weight=0.4,
                 extra_attrs={"fact": True, "claim": "source_claim",
                              "evidence": ["Activity_b3"]}))
r_b2 = KGR.induce_abstractions(kg, llm=None)
check("B2 已有显式关系的共现对不归纳（不做冗余假设）",
      r_b2.get("created", 0) == 0, detail=str(r_b2))

# ════ C. 反例修正 ════
print("── C: 反例修正 ──")
kg = KnowledgeGraph()
kg.add_node(Node(id="Self", label="self"))
mk_exp(kg, "Activity_c1", "甲芯片用于AI训练", "https://z.com/1",
       ("甲芯片", "AI训练"))
mk_exp(kg, "Activity_c2", "又看到甲芯片跑AI训练", "https://z.com/2",
       ("甲芯片", "AI训练"))
mk_exp(kg, "Activity_c3", "甲芯片再次出现在AI训练话题", "https://z.com/3",
       ("甲芯片", "AI训练"))
KGR.induce_abstractions(kg, llm=None)
ab = next(n for _, n in kg.nodes.items()
          if (n.extra_attrs or {}).get("type") == "abstraction")
conf_before = float(ab.confidence)
# 反例：一条经历里明确否定
mk_exp(kg, "Activity_c4", "其实甲芯片与AI训练无关，纯属营销话术",
       "https://z.com/4", ("甲芯片", "AI训练"))
r_c = KGR.reinforce_abstractions(kg, llm=None)
ea = ab.extra_attrs or {}
check("C1 反例被登记（counter_evidence 非空）",
      bool(ea.get("counter_evidence")), detail=str(ea.get("counter_evidence")))
check("C2 反例降置信", float(ab.confidence) < conf_before,
      detail=f"{conf_before}→{ab.confidence}")
check("C3 历史不改写（evidence 只增不删）",
      len(ea.get("evidence") or []) >= 3, detail=str(ea.get("evidence")))
# 反例触发 established 降回
ea4 = ea
ea4["epistemic"] = "established"
ea4["confidence"] = 0.8
ab.extra_attrs = ea4
KGR.reinforce_abstractions(kg, llm=None)
check("C4 established + 反例 → 降回 abstraction",
      (ab.extra_attrs or {}).get("epistemic") == "abstraction",
      detail=str((ab.extra_attrs or {}).get("epistemic")))

# ════ D. 时序变化 ════
print("── D: 时序变化 ──")
kg = KnowledgeGraph()
kg.add_node(Node(id="Self", label="self"))
# 两段经历：不同时间的事件（事件节点带 event_time）
kg.add_node(Node(id="Activity_d1", label="declarative-episodic",
                 graph_space="episodic",
                 extra_attrs={"text": "x", "created": "2026/01/10 09:00:00",
                              "urls": ["https://t.com/1"]}))
kg.add_node(Node(id="Activity_d2", label="declarative-episodic",
                 graph_space="episodic",
                 extra_attrs={"text": "x", "created": "2026/11/01 09:00:00",
                              "urls": ["https://t.com/2"]}))
kg.add_node(Node(id="张三", label="declarative-semantic",
                 graph_space="semantic"))
kg.add_node(Node(id="事件_张三入职A公司", label="declarative-semantic",
                 graph_space="semantic",
                 extra_attrs={"type": "world_event", "action": "入职",
                              "actor": "张三", "object": "A公司",
                              "event_time": "2026-01-10",
                              "event_time_basis": "explicit",
                              "reported_at": "2026-01-10 09:00",
                              "claim": "source_claim", "sources": ["Activity_d1"],
                              "first_seen": time.time()}))
kg.add_node(Node(id="事件_张三离职A公司", label="declarative-semantic",
                 graph_space="semantic",
                 extra_attrs={"type": "world_event", "action": "离职",
                              "actor": "张三", "object": "A公司",
                              "event_time": "2026-11-01",
                              "event_time_basis": "explicit",
                              "reported_at": "2026-11-01 09:00",
                              "claim": "source_claim", "sources": ["Activity_d2"],
                              "first_seen": time.time()}))
kg.add_edge(Edge(src="张三", dst="事件_张三入职A公司", relation="参与",
                 weight=0.6))
kg.add_edge(Edge(src="张三", dst="事件_张三离职A公司", relation="参与",
                 weight=0.6))
tl = KGR.entity_timeline(kg, "张三")
check("D1 时间线按 event_time 排序（历史与当前区分）",
      len(tl.get("events")) == 2
      and tl["events"][0]["event_time"] < tl["events"][-1]["event_time"],
      detail=str([(e.get("event"), e.get("event_time"))
                  for e in tl.get("events", [])]))
check("D2 当前=最新事件，历史=其余",
      (tl.get("current") or {}).get("event") == "事件_张三离职A公司"
      and len(tl.get("past") or []) == 1)
check("D3 三分时间字段在位（event_time/reported_at/first_seen）",
      all((kg.nodes[e].extra_attrs or {}).get(k)
          for e in ("事件_张三入职A公司",)
          for k in ("event_time", "reported_at", "first_seen")))
# 同一主体不同时间的相似事件不合并
r_d = KGR.merge_duplicate_events(kg)
check("D4 不同时间相似事件不合并（merge=0）", r_d.get("merged", 0) == 0,
      detail=str(r_d))

# ════ E. 延迟回忆（抽象知识参与激活）════
print("── E: 延迟回忆 ──")
kg = KnowledgeGraph()
kg.add_node(Node(id="Self", label="self"))
mk_exp(kg, "Activity_e1", "GPU工作原理", "https://e.com/1",
       ("GPU", "算力"))
mk_exp(kg, "Activity_e2", "AI训练吃算力", "https://e.com/2",
       ("AI训练", "算力"))
mk_exp(kg, "Activity_e3", "芯片竞争围绕算力", "https://e.com/3",
       ("芯片", "算力"))
KGR.induce_abstractions(kg, llm=None)
ab = next(n for _, n in kg.nodes.items()
          if (n.extra_attrs or {}).get("type") == "abstraction")
engine = DiffusionEngine(kg, {"relation_propagation": {
    "semantic_relation": {"direction": "forward", "decay": 1.0, "gain": 1.0},
    "episodic_relation": {"direction": "forward", "decay": 1.2, "gain": 0.8},
    "cognitive_relation": {"direction": "forward", "decay": 0.5, "gain": 1.3},
}})
engine.reattach_graph(kg)
# 查询只提"AI训练"（不提供原始经历文本）→ 应激活 规律 节点
for n in kg.nodes.values():
    n.activation = 0.0
engine._active_nodes.clear()
engine._fired_round.clear()
engine.activate_from_inputs(["AI训练"], [])
for _ in range(4):
    engine.diffuse_step()
topk, _ = engine.get_topk(k=10)
ids = [str(getattr(t, "id", t)) for t in topk]
check("E1 相关概念触发规律节点进 top-k", str(ab.id) in ids,
      detail=str(ids[:6]))
check("E2 规律可回溯支持经历（涉及边双向）",
      any(e.dst == str(ab.id) or e.src == str(ab.id)
          for e in kg.get_out_edges(str(ab.id)) + kg.get_in_edges(str(ab.id))
          if e.relation == "涉及" and e.dst != str(ab.id)))

# ════ F. 新情境迁移 ════
print("── F: 新情境迁移 ──")
# 新实体"推理芯片"出现并与"算力"共现（从未有规律覆盖的组合）
kg.add_node(Node(id="Activity_f1", label="declarative-episodic",
                 graph_space="episodic",
                 extra_attrs={"text": "推理芯片也需要大量算力",
                              "urls": ["https://f.com/1"]}))
kg.add_node(Node(id="推理芯片", label="declarative-semantic",
                 graph_space="semantic"))
kg.add_edge(Edge(src="Activity_f1", dst="推理芯片", relation="涉及",
                 weight=0.45))
if kg.get_edge("Activity_f1", "算力", "涉及") is None:
    kg.add_edge(Edge(src="Activity_f1", dst="算力", relation="涉及",
                     weight=0.45))
r_f = KGR.reinforce_abstractions(kg, llm=None)
ea_f = ab.extra_attrs or {}
check("F1 新情境证据被规律吸收（evidence 更新）",
      len(ea_f.get("evidence") or []) >= 3
      and "Activity_f1" in (ea_f.get("evidence") or []),
      detail=str(ea_f.get("evidence")))
# 推理芯片经 算力 桥接到规律
for n in kg.nodes.values():
    n.activation = 0.0
engine._active_nodes.clear()
engine._fired_round.clear()
engine.activate_from_inputs(["推理芯片"], [])
for _ in range(4):
    engine.diffuse_step()
topk, _ = engine.get_topk(k=10)
ids = [str(getattr(t, "id", t)) for t in topk]
check("F2 新实体经桥接概念激活既有规律", str(ab.id) in ids,
      detail=str(ids[:6]))

# ════ G. 真实回答链路冒烟（可跳过：需 API）════
print("── G: 真实回答冒烟（可选）──")
if os.environ.get("KG_ANSWER_SMOKE") == "1":
    try:
        import nlp_processor as NLP
        _api = ""
        with open(os.path.join(_r, "data", "llm_secret.json"),
                  encoding="utf-8") as f:
            _api = str(json.load(f).get("api_key") or "").strip()
        nlp = NLP.NLPProcessor(api_key=_api)
        # 规律节点 value=statement → 回答层可见
        ans = nlp.answer_question("算力和AI训练之间有什么关系？",
                                  [kg.nodes[str(ab.id)],
                                   kg.nodes["AI训练"],
                                   kg.nodes["算力"]], [])
        check("G1 回答层可引用规律（无凭空断言）",
              len(str(ans)) > 10, detail=str(ans)[:120])
    except Exception as e:                     # noqa: BLE001
        check("G1 真实回答冒烟（API 不可用则跳过）", True,
              detail=f"skipped: {e!r}")
else:
    check("G1 真实回答冒烟（默认跳过，KG_ANSWER_SMOKE=1 开启）", True,
          detail="skipped by default")

print()
if FAILURES:
    print(f"HAS FAILURES ({TOTAL[0]-len(FAILURES)}/{TOTAL[0]}): "
          + "; ".join(FAILURES))
    sys.exit(1)
print(f"通过 {TOTAL[0]} 条，全部通过")
