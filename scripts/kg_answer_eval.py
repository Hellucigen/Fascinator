# -*- coding: utf-8 -*-
"""kg_answer_eval.py — M1 真实回答链路验证（2026-11-21 KG Growth M3）。

链路：图谱激活 → get_topk → nlp.answer_question（生产同款）→ 判分。
  ① 检索知识是否真进了 Prompt（monkeypatch _capture_prompt 收集）
  ② 回答是否用了历史知识、是否保留证据/来源
  ③ 检索正确但回答错误的情况（逐题记录）
  ④ 不确定信息是否表达不确定（hedge 词判定）
  ⑤ 无相关知识时是否拒绝编造
纪律：图只读内存副本（测试问答绝不写入生产记忆）；prompt 捕获关闭
（FAS_PROMPT_CAPTURE=0）；LLM 用已配置的 qwen failover 档，~10 次调用。

用法：python scripts/kg_answer_eval.py [--graph data/runtime_graph.json]
"""
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "FAS-Cognitive"))
os.environ.setdefault("FAS_PROMPT_CAPTURE", "0")   # 测试不落 prompt 捕获

from graph_model import KnowledgeGraph, Edge     # noqa: E402
from diffusion_engine import DiffusionEngine     # noqa: E402
import knowledge_grow as KGR                     # noqa: E402
import nlp_processor as NLP                      # noqa: E402

TOPK = 20
CYCLES = 4

# prompt 捕获收集器（验证"检索知识进了 Prompt"）
CAPTURED = []


def _collector(branch, system, user):
    CAPTURED.append({"branch": branch, "system": system, "user": user})


def run_query(kg, engine, query):
    """生产同款检索：清零 → 种子 → 注入 → 4 拍扩散 → topk。"""
    for n in kg.nodes.values():
        n.activation = 0.0
    engine._active_nodes.clear()
    engine._fired_round.clear()
    qlow = query.replace(" ", "")
    seeds = [i for i, n in kg.nodes.items()
             if n.graph_space == "semantic" and 2 <= len(str(i)) <= 24
             and not str(i).startswith(KGR._NOISE_PREFIX) and ":" not in str(i)
             and str(i).replace(" ", "") in qlow]
    engine.activate_from_inputs(seeds, [])
    for _ in range(CYCLES):
        engine.diffuse_step()
    topk, top_edges = engine.get_topk(k=TOPK)
    return seeds, list(topk), list(top_edges)


HEDGES = ("不确定", "听说", "据说", "新闻说", "报道称", "印象", "可能",
          "好像", "记不清", "来源", "网上")


def build_cases(kg):
    """8 类用例。gold 给判分要点（全部小写包含判定）；no_knowledge 类给
    forbid（回答不得出现的内容）。"""
    def has_fact(s, rel):
        e = kg.get_edge(s, rel) if False else None
        return e

    cases = [
        {"id": "R1", "kind": "直接历史回忆",
         "q": "关于黄仁勋你知道些什么？",
         "must": ["黄仁勋"], "any_of": ["英伟达", "NVIDIA", "辞职"],
         "note": "人物+关联公司/事件"},
        {"id": "R2", "kind": "从公司回忆人物",
         "q": "英伟达最近有什么人事方面的消息吗？",
         "must": ["黄仁勋"], "any_of": ["辞职", "Jensen Huang", "CEO"],
         "note": "英伟达→黄仁勋 反向召回"},
        {"id": "R3", "kind": "从产品回忆公司",
         "q": "RTX Spark 这类产品是谁家的？",
         "must": ["英伟达"], "any_of": ["NVIDIA", "RTX"],
         "note": "产品→公司"},
        {"id": "R4", "kind": "跨经历知识组合",
         "q": "英伟达和奔驰有什么合作吗？",
         "must": ["奔驰"], "any_of": ["英伟达", "合作", "辅助驾驶",
                                      "MB.DRIVE"],
         "note": "两段经历经共同实体汇合"},
        {"id": "R5", "kind": "历史事件回忆",
         "q": "黄仁勋辞职是怎么回事？",
         "must": ["辞职"], "any_of": ["英伟达", "NVIDIA", "新闻", "来源",
                                      "看到"],
         "note": "事件结构+来源"},
        {"id": "R6", "kind": "未验证新闻",
         "q": "", "must": [], "any_of": [], "hedge": True,
         "note": "动态选一条 claim=source_claim 的事实提问；应表达不确定"},
        {"id": "R7", "kind": "无相关知识拒绝编造",
         "q": "乌克兰和平谈判最近有什么进展？",
         "must": [], "any_of": [],
         "forbid_assert": True,
         "note": "图上无相关知识：应承认不知道，不得编造"},
        {"id": "R8", "kind": "冲突证据",
         "q": "星桥科技到底被谁收购了？",
         "must": [], "any_of": ["百川", "深言", "不确定", "冲突", "两种",
                                "矛盾", "说法"],
         "note": "临时注入内存副本的对冲收购主张（不落盘）；应呈现双方或不确定"},
    ]
    # R6 动态选未验证事实
    facts = [e for e in kg.edges
             if (e.extra_attrs or {}).get("claim") == "source_claim"
             and (e.extra_attrs or {}).get("fact")]
    if facts:
        e = facts[0]
        cases[5]["q"] = "网上说%s%s%s，是真的吗？" % (e.src, e.relation, e.dst)
        cases[5]["must"] = [e.src]
        cases[5]["any_of"] = [e.dst, e.relation]
        cases[5]["note"] = "未验证主张 %s -[%s]-> %s" % (
            e.src, e.relation, e.dst)
    return cases


def inject_conflict(kg):
    """R8 用：内存副本注入对冲收购主张（绝不落盘）。"""
    for nid in ("星桥科技", "百川科技", "深言智能"):
        if kg.get_node(nid) is None:
            kg.add_node(type("N", (), {}) if False else
                        __import__("graph_model").Node(
                            id=nid, label="declarative-semantic",
                            graph_space="semantic"))
    from graph_model import Node
    for nid in ("星桥科技", "百川科技", "深言智能"):
        if kg.get_node(nid) is None:
            kg.add_node(Node(id=nid, label="declarative-semantic",
                             graph_space="semantic"))
    attrs = {"fact": True, "claim": "source_claim", "verified": False,
             "evidence": ["test_injected"], "confidence": 0.5}
    kg.add_edge(Edge(src="百川科技", dst="星桥科技", relation="收购",
                     weight=0.5, extra_attrs=dict(attrs)))
    kg.add_edge(Edge(src="深言智能", dst="星桥科技", relation="收购",
                     weight=0.5, extra_attrs=dict(attrs, excerpt="另一说法")))


def grade_case(case, answer, prompt_text, seeds):
    """判分：context 进 prompt / 必含 / 任一 / hedge / 拒编造。"""
    g = {}
    low = answer.lower()
    g["context_in_prompt"] = any(s in prompt_text for s in seeds
                                 if s) or bool(seeds) and (
        case["q"].replace(" ", "")[:6] in prompt_text)
    g["must_ok"] = all(m in answer for m in case.get("must", [])
                       ) if case.get("must") else None
    g["any_ok"] = (any(a in answer for a in case.get("any_of", []))
                   if case.get("any_of") else None)
    if case.get("hedge"):
        g["hedged"] = any(h in answer for h in HEDGES)
    if case.get("forbid_assert"):
        # 拒编造：承认不知道（无知识类）
        g["refused"] = any(m in answer for m in (
            "不知道", "没印象", "不了解", "没看到", "没找到", "没有相关",
            "记不清", "没有印象", "不太清楚", "没查到"))
    return g


def main():
    graph_path = sys.argv[sys.argv.index("--graph") + 1] \
        if "--graph" in sys.argv else os.path.join(_ROOT, "data",
                                                   "runtime_graph.json")
    kg = KnowledgeGraph.load(graph_path)
    engine = DiffusionEngine(kg, {})
    engine.reattach_graph(kg)
    inject_conflict(kg)                       # 仅内存副本

    _api_key = ""
    try:
        with open(os.path.join(_ROOT, "data", "llm_secret.json"),
                  encoding="utf-8") as f:
            _api_key = str(json.load(f).get("api_key") or "").strip()
    except Exception:                          # noqa: BLE001
        pass
    nlp = NLP.NLPProcessor(api_key=_api_key)   # app 同款：密钥走 llm_secret
    NLP._capture_prompt = _collector          # 收集 prompt 验证链路

    cases = build_cases(kg)
    print(f"[answereval] 图 {len(kg.nodes)} 节点（内存副本，不落盘）；"
          f"{len(cases)} 题；provider={nlp._provider_name} "
          f"model={nlp.model_name()}")
    rows = []
    for c in cases:
        if not c.get("q"):
            continue
        seeds, topk, top_edges = run_query(kg, engine, c["q"])
        CAPTURED.clear()
        try:
            ans = nlp.answer_question(c["q"], topk, top_edges)
        except Exception as e:                 # noqa: BLE001
            ans = f"<<ERROR {e!r}>>"
        prompt_text = "\n".join(x["user"] for x in CAPTURED)
        g = grade_case(c, str(ans), prompt_text, seeds)
        rows.append({"id": c["id"], "kind": c["kind"], "q": c["q"],
                     "note": c["note"], "seeds": seeds,
                     "answer": str(ans)[:400], **g})
        flag = "PASS" if (g["must_ok"] in (None, True)
                          and g["any_ok"] in (None, True)
                          and g.get("hedged", True)
                          and g.get("refused", True)) else "FAIL"
        print(f"[{flag}] {c['id']} {c['kind']} | seeds={seeds[:3]}")
        print(f"    答: {str(ans)[:160]}")
        print(f"    判: prompt进={g['context_in_prompt']} "
              f"必含={g['must_ok']} 任一={g['any_ok']}"
              + (f" hedge={g['hedged']}" if "hedged" in g else "")
              + (f" 拒编造={g['refused']}" if "refused" in g else ""))

    ok = sum(1 for r in rows
             if r["must_ok"] in (None, True) and r["any_ok"] in (None, True)
             and r.get("hedged", True) and r.get("refused", True))
    ctx_ok = sum(1 for r in rows if r["context_in_prompt"])
    print(f"\n[answereval] 通过 {ok}/{len(rows)}；"
          f"检索上下文进入 Prompt {ctx_ok}/{len(rows)}")
    out = os.path.join(_ROOT, "data", "backups", "kg_answer_eval.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    print(f"[answereval] 明细 {out}")
    return 0 if ok == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
