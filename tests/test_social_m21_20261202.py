# -*- coding: utf-8 -*-
"""M2.1 受控验证：话题生命周期 + 兴趣独立社交候选，12 场景。

独立副本（tempfile），不写生产记忆。复用 M1 测试定义，生产逻辑真跑。
用法： python -X utf8 tests/test_social_m21_20261202.py
"""
import os
import sys
import time
import logging

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "FAS-Cognitive"))
logging.disable(logging.WARNING)

_m1 = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "test_social_expression_20261202.py")
_src = open(_m1, encoding="utf-8").read().split('print("=" * 72)')[0]
_ns = {"__name__": "m1defs", "__file__": _m1}
exec(compile(_src, _m1, "exec"), _ns)
mk_cc, ci, now_iso = _ns["mk_cc"], _ns["ci"], _ns["now_iso"]
from graph_model import Node

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"[PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        FAIL += 1
        print(f"[FAIL] {name}  {detail}")


def row(ago_s, user, reply="嗯，听着呢", proactive=False):
    d = {"time": now_iso(ago_s), "user_input": user,
         "system_response": reply, "proactive": proactive}
    return d


def add_interest_with_edges(kg, name):
    if name not in kg.nodes:
        kg.add_node(Node(id=name, weight=0.5, label="declarative-semantic",
                         graph_space="semantic",
                         extra_attrs={"type": "concept",
                                      "interest": {"level": 1.0}}))
    if "用户" not in kg.nodes:
        kg.add_node(Node(id="用户", weight=0.5, label="declarative-semantic",
                         graph_space="semantic", extra_attrs={"type": "concept"}))
    kg.add_edge(type(kg).edges.__self__.__class__() if False else __import__(
        "graph_model", fromlist=["Edge"]).Edge(
            src="用户", dst=name, relation="关注", weight=0.8))


print("=" * 88)
print("M2.1 受控验证 · 话题生命周期 + 兴趣独立候选（12 场景，独立副本）")
print("=" * 88)

# ── 1. 31h 旧话题可回捞 ──────────────────────────────────────
# M2.2：默认 row(reply="嗯，听着呢")=已回应无后续→C 强降权（不再物化种子），
# 但仍留在候选池（score>0.2，不删资格）。这里校准"回捞"本身，物化见场景8/9。
kg, cc = mk_cc([row(-31 * 3600, "昨天玩的那个游戏挺有意思")], interests=["杀戮尖塔"])
tc = cc._topic_candidates()
check("1 31h旧话题回捞", len(tc) == 1 and tc[0]["score"] > 0.2,
      str([(x["text"][:20], x["score"], x.get("state")) for x in tc]))

# ── 2. 48h 未结话题进入候选 ──────────────────────────────────
tc = cc._topic_candidates(maximum_age_s=72 * 3600)
rows48 = [row(-48 * 3600, "那个技术项目还没弄完，下周继续")]
kg, cc = mk_cc(rows48)
tc = cc._topic_candidates()
check("2 48h未结话题进入候选", len(tc) == 1, str([x["text"][:20] for x in tc]))

# ── 3. 已明确结束的话题降权（不删资格）──────────────────────
kg, cc = mk_cc([row(-4000, "我在克拉玛依上学"),
                row(-3900, "好的", reply="")])
tc = cc._topic_candidates()
check("3 已收束话题降权", len(tc) == 1 and "closed" in tc[0]["why"]
      and tc[0]["score"] < 0.6, str([(x["score"], x["why"]) for x in tc]))

# ── 4. 用户明确拒绝的话题不反复 ─────────────────────────────
kg, cc = mk_cc([row(-4000, "别再提那个游戏了"),
                row(-3900, "今天天气不错")])
tc = cc._topic_candidates()
check("4 叫停话题剔除", all("别再提" not in x["text"] for x in tc),
      str([x["text"][:20] for x in tc]))

# ── 5. 用户近期持续讨论的游戏→兴趣候选 ─────────────────────
kg, cc = mk_cc([row(-7200, "这游戏真上头"), row(-3600, "杀戮尖塔天赋树挺有意思")],
               interests=["杀戮尖塔"])
sc = cc._social_context()
check("5 游戏兴趣在语境", "杀戮尖塔" in sc["interests"], str(sc["interests"]))

# ── 6. 无用户新输入，已有兴趣独立产生候选 ───────────────────
kg, cc = mk_cc([], interests=["杀戮尖塔"])
add_interest_with_edges(kg, "杀戮尖塔")
seed = cc._social_seed_candidates()
check("6 纯兴趣独立候选", len(seed) == 1
      and seed[0].extra_attrs["social_seed_source"] == "interest",
      str([(s.extra_attrs["social_seed_source"], s.extra_attrs["social_seed_text"])
           for s in seed]))

# ── 7. 兴趣弱/无交流关联时正常沉默 ───────────────────────────
kg, cc = mk_cc([], interests=["杀戮尖塔"])  # 测试桩兴趣节点无邻接边
seed = cc._social_seed_candidates()
check("7 无关联兴趣不强制候选", len(seed) == 0, str(len(seed)))

# ── 8. 同一话题投递后不短时重复 ──────────────────────────────
# M2.2：reply="" = Haru 尚未回应(A) → 可物化；"已回应无后续"在场景11覆盖。
kg, cc = mk_cc([row(-31 * 3600, "昨天玩的那个游戏挺有意思", reply="")],
               interests=["杀戮尖塔"])
s1 = cc._social_seed_candidates()
s2 = cc._social_seed_candidates()
check("8 节流防重复物化", len(s1) == 1 and len(s2) == 0,
      f"first={len(s1)} second={len(s2)}")

# ── 9. 不编造Haru新经历（种子prompt溯源）────────────────────
kg, cc = mk_cc([row(-31 * 3600, "昨天玩的那个游戏挺有意思", reply="")],
               interests=["杀戮尖塔"],
               responder=lambda p: "你之前说的那个游戏，后来怎么样了？")
seed = cc._social_seed_candidates()
ev = cc._evaluate_expression_v2(time.time(), True, 0)
ea = seed[0].extra_attrs if seed else {}
check("9 种子走社交通道", bool(seed) and ea.get("expression_lane") == "social"
      or bool(seed) and (ea.get("expression_eval") or {}).get("expression_lane") == "social",
      str((seed[0].extra_attrs.get("expression_eval") if seed else None)))

# ── 10. 认知表达证据标准不变 ─────────────────────────────────
kg, cc = mk_cc([row(-4000, "我在琢磨一个算法")])
kg.add_node(Node(id="水豚", weight=0.5, label="declarative-semantic",
                 graph_space="semantic", extra_attrs={"type": "concept"}))
c = ci(kg, "CI_cog", ["水豚"], goal="share_related_knowledge", dialogue_act="assertive")
cc._evaluate_expression_v2(time.time(), True, 0)
ev = c.extra_attrs.get("expression_eval") or {}
check("10 认知表达仍守证据闸", ev.get("reason") == "eligibility_no_evidence"
      or ev.get("verdict") == "defer", str(ev.get("reason")))

# ── 11. 用户话不进Haru发言账 ─────────────────────────────────
kg, cc = mk_cc([row(-31 * 3600, "昨天玩的那个游戏挺有意思")], interests=["杀戮尖塔"])
said = cc._said_recent()
check("11 用户话不进Haru账",
      not any("昨天玩的那个游戏" in t for t, _ts in said), str(said[:3]))

# ── 12. typing时继续挂起 ─────────────────────────────────────
kg, cc = mk_cc([row(-31 * 3600, "昨天玩的那个游戏挺有意思")], interests=["杀戮尖塔"])
cc.config["user_typing_pause_enabled"] = True   # M1桩默认False，生产默认True
cc.user_typing_provider = lambda: True
before = len(cc.nlp.calls)
cc.tick_express_check()
check("12 typing挂起", len(cc.nlp.calls) == before, f"calls={len(cc.nlp.calls)}")

print("=" * 88)
print(f"总计 {PASS + FAIL} 项，失败 {FAIL} 项")
print("ALL PASS" if FAIL == 0 else "HAS FAILURES")
