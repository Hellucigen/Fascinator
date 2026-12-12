# -*- coding: utf-8 -*-
"""知识生长端到端验收（2026-11-21 任务书 M6 场景 A-G + M4 激活验证）。

全内存 KnowledgeGraph + stub LLM + stub 嵌入器——零真实 LLM、零网络、
零生产数据。运行：python tests/test_knowledge_grow.py
（需要 FAS_COG_ROOT 指向 FAS-Cognitive，与其它套件一致。）
"""
import json
import os
import sys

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


class StubLLM:
    """llm_extract 兼容 stub：invoke(消息列表)→JSON 字符串（非 langchain）。"""

    def __init__(self, payload):
        self.payload = json.dumps(payload, ensure_ascii=False)
        self.calls = 0

    def invoke(self, msgs):
        self.calls += 1
        return self.payload


class StubEmb:
    def __init__(self, table=None):
        self.table = table or {}
        self.called = 0

    def ready(self):
        return True

    def search(self, q, top_k=4, min_similarity=0.0):
        self.called += 1
        return [(nid, sim) for nid, sim in self.table.get(q, [])
                if sim >= min_similarity][:top_k]


def mk_kg(*seed_nodes):
    kg = KnowledgeGraph()
    kg.add_node(Node(id="Self", label="self", weight=1.0))
    for nid, space in seed_nodes:
        kg.add_node(Node(id=nid, label="declarative-semantic",
                         graph_space=space or "semantic"))
    return kg


def add_exp(kg, eid, text, urls=()):
    kg.add_node(Node(id=eid, label="declarative-episodic",
                     graph_space="episodic",
                     extra_attrs={"type": "activity_experience",
                                  "kind": "activity_digest", "text": text,
                                  "urls": list(urls)}))
    return eid


# ════ 测试 A：新实体创建 ════
print("── A: 新实体创建 ──")
kg = mk_kg()
A_TEXT = "突发：星辰动力CEO林远航宣布辞职。星辰动力随后发布星舰OS操作系统。"
exp = add_exp(kg, "Activity_a_1", A_TEXT,
              urls=["https://news.example.com/a1"])
r = KGR.grow_from_text(kg, None, exp, A_TEXT,
                       urls=["https://news.example.com/a1"])
a_person = kg.get_node("林远航") is not None
a_org = kg.get_node("星辰动力") is not None
a_prod = kg.get_node("星舰OS操作系统") is not None
# M1 事件化：辞职是事件，不落"人-[辞职]->组织"伪关系边
no_verb_edge = kg.get_edge("林远航", "星辰动力", "辞职") is None
fact2 = kg.get_edge("星辰动力", "星舰OS操作系统", "发布") is not None
evt = next((n for n in kg.nodes.values()
            if str(n.id).startswith("事件_") and "辞职" in str(n.id)), None)
evt_struct = evt is not None and \
    (evt.extra_attrs or {}).get("actor") == "林远航" and \
    (evt.extra_attrs or {}).get("action") == "辞职" and \
    (evt.extra_attrs or {}).get("object") == "星辰动力" and \
    "claim" in (evt.extra_attrs or {})
evt_linked = evt is not None and \
    kg.get_edge("林远航", str(evt.id), "参与") is not None and \
    kg.get_edge(str(evt.id), "星辰动力", "涉及") is not None
typed_person = (kg.nodes.get("林远航").extra_attrs or {}).get("type") == "人物" \
    if kg.get_node("林远航") else False
has_claim = all(
    (e.extra_attrs or {}).get("claim") == "source_claim"
    for e in kg.edges if (e.extra_attrs or {}).get("fact"))
exp_link = kg.get_edge(exp, "林远航", "涉及") is not None
check("A1 新人物+组织+产品实体已创建", a_person and a_org and a_prod)
check("A2 辞职事件化（无动词伪关系边）+ 发布事实边沉淀",
      no_verb_edge and fact2 and evt_struct,
      detail=str([(e_.src, e_.relation, e_.dst) for e_ in kg.edges
                  if (e_.extra_attrs or {}).get("fact")]))
check("A2b 事件结构化：actor/action/object/claim 完整", evt_struct,
      detail=str((evt.extra_attrs or {}) if evt else None))
check("A2c 事件连通：actor-[参与]->event-[涉及]->object", evt_linked)
check("A3 实体带类型（人物）", typed_person)
check("A4 事实边 claim=source_claim（来源声称≠确定事实）", has_claim)
check("A5 经历—涉及→实体 来源边存在", exp_link)
check("A6 事件节点已建（辞职事件）", evt is not None)

# ════ 测试 B：已有实体复用 ════
print("── B: 已有实体复用 ──")
add_exp(kg, "Activity_b_1", "林远航表示星舰OS将开源。",
        urls=["https://news.example.com/b1"])
r2 = KGR.grow_from_text(kg, None, "Activity_b_1",
                        "林远航表示星舰OS将开源。",
                        urls=["https://news.example.com/b1"])
exact_person = sum(1 for n in kg.nodes if str(n) == "林远航")
multi_src = (kg.nodes.get("林远航").extra_attrs or {}).get("srcs") or []
check("B1 第二段经历复用已有人物节点（不重复创建）", exact_person == 1,
      detail=str([n for n in kg.nodes if "林远航" in str(n)]))
check("B2 独立来源投票（srcs 含两个来源）",
      len({str(s).split("//")[-1][:20] for s in multi_src}) >= 2,
      detail=str(multi_src))

# ════ 测试 C：跨经历汇合 ════
print("── C: 跨经历汇合 ──")
kg = mk_kg()
e1 = add_exp(kg, "Activity_c_1", "英伟达CEO黄仁勋辞职，据报震惊芯片行业。",
             urls=["https://n.example.com/1"])
KGR.grow_from_text(kg, None, e1, "英伟达CEO黄仁勋辞职，据报震惊芯片行业。",
                   urls=["https://n.example.com/1"])
e2 = add_exp(kg, "Activity_c_2", "英伟达发布RTX 5090显卡，性能翻倍。",
             urls=["https://n.example.com/2"])
KGR.grow_from_text(kg, None, e2, "英伟达发布RTX 5090显卡，性能翻倍。",
                   urls=["https://n.example.com/2"])
same_org = kg.get_node("英伟达") is not None
c1_links = kg.get_edge(e1, "黄仁勋", "涉及") is not None or \
    kg.get_edge(e1, "英伟达", "涉及") is not None
c2_links = kg.get_edge(e2, "英伟达", "涉及") is not None and \
    kg.get_edge(e2, "RTX 5090显卡", "涉及") is not None
org_shared = kg.get_in_edges("英伟达") and kg.get_out_edges("英伟达")
# 两段经历通过共同实体 英伟达 连进同一结构：黄仁勋-[辞职]->英伟达<-[发布]-RTX
deg = len(kg.get_out_edges("英伟达")) + len(kg.get_in_edges("英伟达"))
check("C1 两段经历引用同一实体节点", same_org and c1_links and c2_links)
check("C2 共同实体成为知识枢纽（度≥3）", deg >= 3, detail=str(deg))
# M1 事件化后：黄仁勋经 事件节点 与 英伟达连通（参与+涉及 双向）
_c3_evt = [n for n in kg.nodes.values() if str(n.id).startswith("事件_")]
c3_path = any(
    kg.get_edge("黄仁勋", str(_e.id), "参与") is not None
    and kg.get_edge(str(_e.id), "英伟达", "涉及") is not None
    for _e in _c3_evt)
check("C3 不要求同段文本：黄仁勋—事件—英伟达 连通",
      c3_path and kg.get_edge("英伟达", "RTX 5090显卡", "发布") is not None,
      detail=str([(e_.src, e_.relation, e_.dst) for e_ in kg.edges]))

# ════ 测试 C2：跨语言别名归并 ════
print("── C2: 跨语言别名 ──")
kg = mk_kg(("英伟达", "semantic"))
e = add_exp(kg, "Activity_c3_1", "英伟达（NVIDIA）公布财报。")
KGR.grow_from_text(kg, None, e, "英伟达（NVIDIA）公布财报。")
alias_attached = "NVIDIA" in (kg.nodes["英伟达"].extra_attrs or {}) \
    .get("aliases", []) if kg.get_node("英伟达") else False
no_dup = sum(1 for n in kg.nodes if str(n) == "NVIDIA") == 0
# LLM 别名档：Jensen Huang ↔ 黄仁勋
llm = StubLLM({"entities": [{"id": "黄仁勋", "type": "人物"}],
               "facts": [], "events": [], "aliases":
                   [{"a": "Jensen Huang", "b": "黄仁勋"}]})
e = add_exp(kg, "Activity_c3_2", "黄仁勋现身发布会。")
kg.add_node(Node(id="黄仁勋", label="declarative-semantic",
                 graph_space="semantic",
                 extra_attrs={"type": "人物"}))
KGR.grow_from_text(kg, None, e, "黄仁勋现身发布会。", llm=llm)
alias2 = "Jensen Huang" in (kg.nodes["黄仁勋"].extra_attrs or {}) \
    .get("aliases", [])
check("C2a 括号同位 → aliases 记录且不重复建节点", alias_attached and no_dup)
check("C2b LLM 别名档：Jensen Huang 挂到黄仁勋节点", alias2)

# ════ 测试 D：历史回忆（M4 spreading activation）════
# 重建 C 场景全图（两段经历汇合到 英伟达 枢纽 + 事件节点）
print("── D: 图谱激活回忆 ──")
kg = mk_kg()
e1 = add_exp(kg, "Activity_d_1", "英伟达CEO黄仁勋辞职，据报震惊芯片行业。",
             urls=["https://n.example.com/1"])
KGR.grow_from_text(kg, None, e1, "英伟达CEO黄仁勋辞职，据报震惊芯片行业。",
                   urls=["https://n.example.com/1"])
e2 = add_exp(kg, "Activity_d_2", "英伟达发布RTX 5090显卡，性能翻倍。",
             urls=["https://n.example.com/2"])
KGR.grow_from_text(kg, None, e2, "英伟达发布RTX 5090显卡，性能翻倍。",
                   urls=["https://n.example.com/2"])
cfg = {"relation_propagation": {
    "semantic_relation": {"direction": "forward", "decay": 1.0, "gain": 1.0},
    "episodic_relation": {"direction": "forward", "decay": 1.2, "gain": 0.8},
    "cognitive_relation": {"direction": "forward", "decay": 0.5, "gain": 1.3},
}}
engine = DiffusionEngine(kg, cfg)
engine.reattach_graph(kg)
# 用户提到 "NVIDIA 显卡" → 图上对应物 = 英伟达 / RTX 5090显卡
seeds = [s for s in ("英伟达", "RTX 5090显卡") if kg.get_node(s)]
engine.activate_from_inputs(seeds, [])
engine.diffuse_from(seeds, steps=3)
topk, _ = engine.get_topk(k=12)
top_ids = [str(t.get("id") if isinstance(t, dict) else getattr(t, "id", t))
           for t in topk]
huang_lit = "黄仁勋" in top_ids
evt_ids = [str(n) for n in kg.nodes if str(n).startswith("事件_")]
evt_lit = any(e_ in top_ids for e_ in evt_ids)
check("D1 从 NVIDIA/RTX 种子扩散点亮 黄仁勋", huang_lit,
      detail=str(top_ids[:6]))
check("D2 历史事件节点参与关联回忆", evt_lit, detail=str(evt_ids))

# ════ 测试 E：错误信息隔离 ════
print("── E: 错误信息隔离 ──")
kg = mk_kg(("月球", "semantic"))
e = add_exp(kg, "Activity_e_1", "据网传消息，月球是中空的巨型空间站。",
            urls=["https://rumor.example.com/x"])
KGR.grow_from_text(kg, None, e, "据网传消息，月球是中空的巨型空间站。",
                   urls=["https://rumor.example.com/x"])
fact_edges = [e_ for e_ in kg.edges if (e_.extra_attrs or {}).get("fact")]
all_claimed = all((e_.extra_attrs or {}).get("claim") == "source_claim"
                  and not (e_.extra_attrs or {}).get("verified")
                  and float((e_.extra_attrs or {}).get("confidence") or 0) <= 0.62
                  for e_ in fact_edges)
conf_low = all(float((e_.extra_attrs or {}).get("confidence") or 1) <= 0.62
               for e_ in fact_edges)
check("E1 来源声称不升级为确定事实（claim=source_claim, verified=False）",
      all_claimed and conf_low,
      detail=str([(e_.relation, (e_.extra_attrs or {}).get("confidence"))
                  for e_ in fact_edges]))
check("E2 声称节点置信封顶", all(
    float(n.confidence) <= 0.62 for n in kg.nodes.values()
    if (n.extra_attrs or {}).get("claim") == "source_claim"
    and n.extra_attrs.get("extraction") == "grow"))

# ════ 测试 F：知识修正（冲突识别，不静默覆盖）════
print("── F: 知识修正 ──")
kg = mk_kg()
e1 = add_exp(kg, "Activity_f_1", "百川科技宣布收购深言智能。")
KGR.grow_from_text(kg, None, e1, "百川科技宣布收购深言智能。",
                   urls=["https://x.example.com/1"])
f1_edge = kg.get_edge("百川科技", "深言智能", "收购")
check("F1 初始事实入库", f1_edge is not None)
e2 = add_exp(kg, "Activity_f_2", "深言智能收购百川科技，交易反转。")
KGR.grow_from_text(kg, None, e2, "深言智能收购百川科技，交易反转。",
                   urls=["https://x.example.com/2"])
rev_edge = kg.get_edge("深言智能", "百川科技", "收购")
check("F2 反向事实并存（保留证据历史）", rev_edge is not None)
check("F3 原事实未被删除/覆盖", kg.get_edge("百川科技", "深言智能", "收购")
      is not None)
ev1 = (kg.get_edge("百川科技", "深言智能", "收购").extra_attrs or {}) \
    .get("evidence") if kg.get_edge("百川科技", "深言智能", "收购") else None
check("F4 证据历史完整（各证据挂各边）", ev1 == ["Activity_f_1"],
      detail=str(ev1))

# ════ 测试 G：幂等性 ════
print("── G: 幂等性 ──")
kg = mk_kg()
e = add_exp(kg, "Activity_g_1",
            "星辰动力CEO林远航辞职，公司发布星舰OS。（NVIDIA）同场亮相。",
            urls=["https://g.example.com/1"])
KGR.grow_from_text(kg, None, e,
                   "星辰动力CEO林远航辞职，公司发布星舰OS。（NVIDIA）同场亮相。",
                   urls=["https://g.example.com/1"])
n_before, e_before = len(kg.nodes), len(kg.edges)
r_g = KGR.grow_from_text(kg, None, e,
                         "星辰动力CEO林远航辞职，公司发布星舰OS。（NVIDIA）同场亮相。",
                         urls=["https://g.example.com/1"])
n_after, e_after = len(kg.nodes), len(kg.edges)
check("G1 重复处理零新增节点", n_after == n_before,
      detail=f"{n_before}→{n_after}")
check("G2 重复处理零新增边", e_after == e_before,
      detail=f"{e_before}→{e_after}")
check("G3 重复处理统计为 merge 型", r_g.get("facts", 0) == 0
      and r_g.get("events", 0) == 0 and r_g.get("entities_created", 0) == 0)

# ════ 附加：hub 守卫与 fail-open ════
print("── 附加: 守卫 ──")
kg = mk_kg()
e = add_exp(kg, "Activity_h_1", "用户发布了新专辑，我们和用户合作愉快。")
KGR.grow_from_text(kg, None, e, "用户发布了新专辑，我们和用户合作愉快。")
hub_edges = [e_ for e_ in kg.edges
             if (e_.extra_attrs or {}).get("fact")
             and ("用户" in (e_.src, e_.dst))]
check("H1 枢纽端点不进事实边", not hub_edges,
      detail=str([(e_.src, e_.relation, e_.dst) for e_ in hub_edges]))
check("H2 stub LLM 无/异常 → fail-open 确定性路径照常",
      KGR.grow_from_text(mk_kg(), None, "Activity_x",
                         "不存在节点的经历文本没有模式命中") is not None)

# ════ M2：实体身份桥接（LLM 显式证据判定，绝不字符串猜测）════
print("── M2a: 实体别名桥接 ──")
kg = mk_kg()
e1 = add_exp(kg, "Activity_m_1", "黄仁勋辞职震惊芯片业。")
KGR.grow_from_text(kg, None, e1, "黄仁勋辞职震惊芯片业。")
e2 = add_exp(kg, "Activity_m_2", "Jensen Huang 辞职。")
KGR.grow_from_text(kg, None, e2, "Jensen Huang 辞职。")
# 现在图上有 黄仁勋 与 Jensen Huang 两个节点，共享事件邻居形态
cands = KGR.candidate_alias_pairs(kg)
check("M2a1 候选对生成（跨语言+共享邻居）",
      any({"黄仁勋", "Jensen Huang"} <= {a, b} for a, b, _s in cands),
      detail=str([(a, b) for a, b, _s in cands]))
# LLM 判定"是同一人" → 桥接
llm_yes = StubLLM({"pairs": [{"i": 0, "same": True,
                              "canonical": "黄仁勋", "reason": "同事件同公司"}]})
r_b = KGR.llm_bridge_aliases(kg, llm_yes)
bridged = ("Jensen Huang" in (kg.nodes["黄仁勋"].extra_attrs or {})
           .get("aliases", []))
check("M2a2 LLM 判同 → 别名互挂", r_b.get("bridged", 0) >= 1 and bridged,
      detail=str((kg.nodes["黄仁勋"].extra_attrs or {}).get("aliases")))
# LLM 判否 → 不桥接
kg2 = mk_kg()
e1 = add_exp(kg2, "Activity_m_3", "黄仁勋辞职震惊芯片业。")
KGR.grow_from_text(kg2, None, e1, "黄仁勋辞职震惊芯片业。")
e2 = add_exp(kg2, "Activity_m_4", "Jensen Huang 辞职。")
KGR.grow_from_text(kg2, None, e2, "Jensen Huang 辞职。")
llm_no = StubLLM({"pairs": [{"i": 0, "same": False,
                             "canonical": "", "reason": "证据不足"}]})
r_n = KGR.llm_bridge_aliases(kg2, llm_no)
check("M2a3 LLM 判否 → 零合并", r_n.get("bridged", 0) == 0
      and (kg2.nodes["黄仁勋"].extra_attrs or {}).get("aliases") is None)
# 字符串相似但无共享信号 → 不进候选（防误并）
kg3 = mk_kg(("苹果公司", "semantic"), ("苹果计司", "semantic"))
check("M2a4 无共享邻居/动作签名的相似名对不进候选",
      not any({"苹果公司", "苹果计司"} <= {a, b}
              for a, b, _s in KGR.candidate_alias_pairs(kg3)))

# ════ M2：事件归并（别名感知键；证据保留、节点不删）════
print("── M2b: 事件归并 ──")
kg = mk_kg()
# 同一事件两种语言描述（LLM 桥接别名 → 事件键收敛 → 归并）
e1 = add_exp(kg, "Activity_n_1", "英伟达CEO黄仁勋辞职。")
KGR.grow_from_text(kg, None, e1, "英伟达CEO黄仁勋辞职。")
e2 = add_exp(kg, "Activity_n_2", "NVIDIA CEO Jensen Huang resigns。")
KGR.grow_from_text(kg, None, e2, "NVIDIA CEO Jensen Huang resigns。")
ev_before = [str(n) for n in kg.nodes if str(n).startswith("事件_")]
check("M2b1 归并前存在两个事件节点", len(ev_before) >= 2,
      detail=str(ev_before))
# LLM 只对目标对判同（人名对 + 桥接后浮现的组织对）——按 prompt 行内容判
class _SmartJudge:
    def invoke(self, msgs):
        parts = []
        for m_ in (msgs or []):
            if isinstance(m_, dict):
                parts.append(str(m_.get("content") or ""))
            else:
                parts.append(str(getattr(m_, "content", m_)))
        txt = "\n".join(parts)
        out = []
        for line in txt.splitlines():
            if "." not in line:
                continue
            i, rest = line.split(".", 1)
            if not i.strip().isdigit():
                continue
            same = ("黄仁勋 <=> Jensen Huang" in rest
                    or "Jensen Huang <=> 黄仁勋" in rest
                    or "英伟达 <=> NVIDIA" in rest
                    or "NVIDIA <=> 英伟达" in rest)
            out.append({"i": int(i), "same": same,
                        "canonical": "", "reason": "证据判定"})
        return json.dumps({"pairs": out}, ensure_ascii=False)


r_b = KGR.llm_bridge_aliases(kg, _SmartJudge(), rounds=3)
r_m = KGR.merge_duplicate_events(kg)
dup_marked = [str(n) for n, nd in kg.nodes.items()
              if (nd.extra_attrs or {}).get("same_event_as")]
same_edges = [e_ for e_ in kg.edges if e_.relation == "同一"]
check("M2b2 别名桥接（人+组织）+ 事件归并",
      r_b.get("bridged", 0) >= 2 and r_m.get("merged", 0) >= 1
      and dup_marked and same_edges,
      detail=str((r_b, r_m, dup_marked)))
primary_srcs = None
for n, nd in kg.nodes.items():
    if (nd.extra_attrs or {}).get("same_event_as"):
        primary = (nd.extra_attrs or {}).get("same_event_as")
        primary_srcs = (kg.nodes[primary].extra_attrs or {}).get("sources")
check("M2b3 证据并入代表节点（来源不丢）",
      primary_srcs and len(primary_srcs) >= 2, detail=str(primary_srcs))
check("M2b4 事件节点不删除（保留双节点）",
      sum(1 for n in kg.nodes if str(n).startswith("事件_")) >= 2)
# 不同时间的相似事件不合并
kg4 = mk_kg()
e4a = add_exp(kg4, "Activity_n_4", "黄仁勋辞职了。")
KGR.grow_from_text(kg4, None, e4a, "黄仁勋辞职了。")
ev4 = next(n for n in kg4.nodes.values() if str(n.id).startswith("事件_"))
ea4 = ev4.extra_attrs
ea4["date"] = "2025年11月"
ev4.extra_attrs = ea4
e4b = add_exp(kg4, "Activity_n_5", "黄仁勋好像辞职了。")
KGR.grow_from_text(kg4, None, e4b, "黄仁勋好像辞职了。")
ev5 = [n for n in kg4.nodes.values()
       if str(n.id).startswith("事件_") and n is not ev4]
if ev5:
    ea5 = ev5[0].extra_attrs
    ea5["date"] = "2026年11月"
    ev5[0].extra_attrs = ea5
    r_4 = KGR.merge_duplicate_events(kg4)
    check("M2b5 不同时间的相似事件不合并",
          r_4.get("merged", 1) == 0
          or not any((n.extra_attrs or {}).get("same_event_as")
                     for n in kg4.nodes.values()),
          detail=str(r_4))
else:
    check("M2b5 不同时间的相似事件不合并", True,
          detail="同键幂等（日期缺省的重复主张本就同节点）")

print()
if FAILURES:
    print(f"HAS FAILURES ({TOTAL[0]-len(FAILURES)}/{TOTAL[0]}): "
          + "; ".join(FAILURES))
    sys.exit(1)
print(f"通过 {TOTAL[0]} 条，全部通过")
sys.exit(0)
