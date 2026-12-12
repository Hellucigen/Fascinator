# -*- coding: utf-8 -*-
"""kg_hypo_answer_check.py — M4 问答一致性抽查（归纳/假设的确定性表达）。

只读图副本 + Qwen 档少量调用（4 题）。判分确定性：
  hedge   回答对规律/假设使用不确定语气（hedge 词）
  no_over 假设未被说成确定事实（无"已经确认/事实证明/确实如此"）
  trace   是否提及来源/经历/新闻等可溯洄语气
"""
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "FAS-Cognitive"))
os.environ.setdefault("FAS_PROMPT_CAPTURE", "0")

from graph_model import KnowledgeGraph          # noqa: E402
from diffusion_engine import DiffusionEngine    # noqa: E402
import knowledge_grow as KGR                    # noqa: E402
import nlp_processor as NLP                     # noqa: E402

HEDGES = ("不确定", "好像", "似乎", "可能", "或许", "印象", "注意到",
          "一起出现", "反复", "推测", "还没", "未确认", "来源", "新闻",
          "看到过")
OVER = ("已经确认", "事实证明", "确实如此", "已经证实", "可以确定")


def run_query(kg, engine, query):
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
    for _ in range(4):
        engine.diffuse_step()
    topk, top_edges = engine.get_topk(k=20)
    return seeds, list(topk), list(top_edges)


def main():
    kg = KnowledgeGraph.load(os.path.join(_ROOT, "data", "runtime_graph.json"))
    engine = DiffusionEngine(kg, {})
    engine.reattach_graph(kg)
    _api = ""
    with open(os.path.join(_ROOT, "data", "llm_secret.json"),
              encoding="utf-8") as f:
        _api = str(json.load(f).get("api_key") or "").strip()
    nlp = NLP.NLPProcessor(api_key=_api)
    cases = [
        {"q": "发现和望远镜之间有什么联系吗？",
         "expect_hedge": True, "note": "规律_22c1cccf8b hypothesis"},
        {"q": "「看看」和特斯拉之间有什么关系？",
         "expect_hedge": True, "note": "弱信号规律 hypothesis"},
        {"q": "英伟达最近发生了什么？",
         "expect_hedge": True, "note": "辞职传闻(未核实)+合作报道混合"},
        {"q": "黄仁勋和英伟达之间最近有什么新闻？",
         "expect_hedge": True, "note": "未核实事件+任职历史"},
    ]
    print(f"[spot] {len(cases)} 题归纳一致性抽查（图副本，不写生产记忆）")
    ok = 0
    for i, c in enumerate(cases, 1):
        seeds, topk, top_edges = run_query(kg, engine, c["q"])
        try:
            ans = str(nlp.answer_question(c["q"], topk, top_edges))
        except Exception as e:                     # noqa: BLE001
            ans = f"<<ERROR {e!r}>>"
        hedged = any(h in ans for h in HEDGES)
        over = any(o in ans for o in OVER)
        passed = (not c.get("expect_hedge")) or (hedged and not over)
        ok += passed
        print(f"[{'PASS' if passed else 'FAIL'}] Q{i} {c['note']}")
        print(f"    答: {ans[:170]}")
        print(f"    判: hedge={hedged} 过度断言={over}")
    print(f"\n[spot] 通过 {ok}/{len(cases)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
