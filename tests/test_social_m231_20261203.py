# -*- coding: utf-8 -*-
"""M2.3.1 受控验证：活动候选门槛定向修复（18 场景，独立副本）。

真 ContinuousCognition + 真 KnowledgeGraph + 生产方法本体；合成 Activity_*
体验节点与 chat_log，不加载生产 runtime_graph、不写生产记忆。
运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_social_m231_20261203.py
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
from graph_model import Node, Edge
import continuous_cognition as CC

PASS = FAIL = 0
RESULTS = []


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"[PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        FAIL += 1
        print(f"[FAIL] {name}  {detail}")
    RESULTS.append({"场景": name, "通过": bool(ok), "说明": str(detail)[:300]})


def activity_node(kg, nid, text, hours_ago=2, kind="activity_browse",
                  urls=None, concept="", trust="observed", source="activities",
                  atype="activity_experience", born=True):
    ea = {"type": atype, "kind": kind, "text": text,
          "trust": trust, "value": "medium"}
    if source is not None:
        ea["source"] = source
    if urls:
        ea["urls"] = urls
    if concept:
        ea["concept"] = concept
    if born:
        ea["born_ts"] = time.time() - hours_ago * 3600
    kg.add_node(Node(id=nid, weight=0.5, label="declarative-episodic",
                     graph_space="episodic", extra_attrs=ea))
    return kg.nodes[nid]


def row(ago_s, user, reply="", proactive=False):
    return {"time": now_iso(ago_s), "user_input": user,
            "system_response": reply, "proactive": proactive}


NSA_TEXT = (
    "刚刚逛到几个今天的新东西：「NSA advises immediate transition to post-qua」；"
    "「What to Make of the NSA Advisory」：Reading between the lines of today's NSA advisory, "
    "that implies 256-bit elliptic curves are likely broken or significantly weaker ；"
    "「Post Quantum WireGuard, WireGuard v2, ongoin」：Post Quantum WireGuard, WireGuard v2, "
    "ongoing AI discoveries, and so forth（来源 3 条已记下）"
)
TRACK_TEXT = ("跟进补读：「规律_22c1cccf8b」UP主初冬の暮雨，播放132978、点赞8414、"
              "评论1140条")
INTAKE_TEXT = ("整理了这阵子的经历：认出 1 个已经知道的东西（挂回了它们的概念上），"
               "新学了 0 个，理清了 0 条关系和 0 件事。")

print("=" * 92)
print("M2.3.1 受控验证 · 活动候选门槛定向修复（18 场景，独立副本）")
print("=" * 92)

# ── 1. 真实 browse 材料 ──────────────────────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_browse_量子",
              "刚刚读到一段：AI 撬动量子计算，Anthropic 称 Claude 设计的量子电路超越人类基线",
              hours_ago=1, urls=["https://example.com/quantum"])
s1 = cc._activity_seed_candidates()
check("1 真实browse材料形成候选",
      len(s1) == 1 and s1[0].extra_attrs["social_seed_source"] == "activity",
      f"anchor={[s.extra_attrs.get('social_seed_text') for s in s1]}")

# ── 2. 含具体内容的 activity_digest（NSA 真实样本）───────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_digest_NSAa_1796284728658", NSA_TEXT,
              hours_ago=1, kind="activity_digest",
              urls=["https://www.nsa.gov/press", "https://words.filippo.io/nsa-advisory/"])
s2 = cc._activity_seed_candidates()
check("2 具体digest材料现在通过",
      len(s2) == 1 and "NSA" in str(s2[0].extra_attrs.get("social_seed_text")),
      f"anchor={[s.extra_attrs.get('social_seed_text') for s in s2]}")

# ── 3. 纯内部 digest ─────────────────────────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_digest_脉冲", "完成一次 digestion",
              hours_ago=1, kind="activity_digest", urls=["https://x.com/1"])
s3 = cc._activity_seed_candidates()
check("3 纯内部digest仍拒绝", len(s3) == 0, f"seeds={len(s3)}")

# ── 4. activity_track 具体材料（规律/UP主真实样本）──────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_track_规律_1796285454453", TRACK_TEXT,
              hours_ago=1, kind="activity_track", concept="规律_22c1cccf8b",
              urls=["https://www.bilibili.com/video/BV1xUkBzGELe"])
s4 = cc._activity_seed_candidates()
check("4 activity_track具体材料通过",
      len(s4) == 1 and "规律" in str(s4[0].extra_attrs.get("social_seed_text")),
      f"anchor={[s.extra_attrs.get('social_seed_text') for s in s4]}")

# ── 5. 只有 URL、没有具体内容 ────────────────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_browse_仅链接",
              "刚刚看到：https://x.com/only", hours_ago=1,
              urls=["https://x.com/only"])
check("5 仅URL无内容拒绝", len(cc._activity_seed_candidates()) == 0)

# ── 6. 只有标题、缺乏足够内容 ────────────────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_browse_仅标题",
              "刚刚读到：「量子计算」", hours_ago=1,
              urls=["https://x.com/title"])
check("6 仅标题无内容拒绝", len(cc._activity_seed_candidates()) == 0)

# ── 7. activity_intake 模板 ──────────────────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_intake_整理", INTAKE_TEXT,
              hours_ago=1, kind="activity_intake")
check("7 intake模板拒绝", len(cc._activity_seed_candidates()) == 0)

# ── 8. 纯图谱脉冲 ────────────────────────────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_browse_脉冲",
              "刚刚注意到：节点增长脉冲", hours_ago=1,
              urls=["https://x.com/pulse"])
check("8 纯图谱脉冲拒绝", len(cc._activity_seed_candidates()) == 0)

# ── 9. 内部 self_read ────────────────────────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_self_read_内部",
              "刚刚读到一段：整理了元认知这个概念的理解", hours_ago=1,
              kind="self_read", urls=["https://x.com/1"])
check("9 self_read内部活动拒绝", len(cc._activity_seed_candidates()) == 0)

# ── 10. 用户报告不能冒充 Haru 经历 ───────────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_digest_用户说的", NSA_TEXT,
              hours_ago=1, kind="activity_digest", source="user_report",
              urls=["https://www.nsa.gov/press"])
check("10 用户报告来源不冒充", len(cc._activity_seed_candidates()) == 0)

# ── 11. 活动与旧话题相关仍能形成新切入点 ─────────────────────────
rows11 = [row(-3600, "我之前在关注量子计算", "")]
kg, cc = mk_cc(rows11, interests=["量子计算"])
activity_node(kg, "Activity_activity_browse_量子新进展",
              "刚刚读到一段：量子计算有了新突破，和之前关注的方向正好对上",
              hours_ago=1, urls=["https://x.com/q"], concept="量子计算")
s11 = cc._activity_seed_candidates()
check("11 旧话题相关仍形成新切入点",
      len(s11) == 1 and s11[0].extra_attrs.get("social_seed_basis_id", "").startswith("Activity_"),
      f"anchor={[s.extra_attrs.get('social_seed_text') for s in s11]}")

# ── 12. 同内容换词仍被去重 ───────────────────────────────────────
# 沿用 M2.3 既有去重语义：_norm_topic_key 截 24 字，故把共享锚放在前 24 字内。
kg, cc = mk_cc([row(-1800, "", "刚读到AI撬动量子计算的新进展", proactive=True)])
activity_node(kg, "Activity_activity_browse_量子换词",
              "刚刚读到一段：AI 撬动量子计算，Anthropic 称 Claude 设计的量子电路超越人类基线",
              hours_ago=1, urls=["https://x.com/q"])
check("12 换词内容被去重", len(cc._activity_seed_candidates()) == 0)

# ── 13. 新进展仍能重新进入候选 ───────────────────────────────────
kg, cc = mk_cc([row(-7200, "", "刚读到量子计算电路超越人类基线", proactive=True)])
activity_node(kg, "Activity_activity_browse_后量子新进展",
              "刚刚读到一段：后量子加密迁移指南发布，NSA 建议尽快换算法",
              hours_ago=0.5, urls=["https://x.com/pqc"])
s13 = cc._activity_seed_candidates()
check("13 新进展重新进入候选", len(s13) == 1, f"seeds={len(s13)}")

# ── 14. 活动独立配额不受影响（活动存活不挡兴趣）──────────────────
kg, cc = mk_cc([], interests=["特斯拉"])
activity_node(kg, "Activity_activity_browse_配额",
              "刚刚读到一段：AI 撬动量子计算，Anthropic 称 Claude 设计的量子电路超越人类基线",
              hours_ago=1, urls=["https://x.com/q"])
sa = cc._activity_seed_candidates()
try:
    kg.add_node(Node(id="用户", weight=0.5, label="declarative-semantic",
                     graph_space="semantic", extra_attrs={"type": "concept"}))
    kg.add_edge(Edge("用户", "特斯拉", relation="关注"))
except Exception:
    pass
s14 = cc._social_seed_candidates()
check("14 活动独立配额不变",
      len(sa) == 1 and bool(s14) and s14[0].extra_attrs["social_seed_source"] == "interest",
      f"activity={len(sa)} other={[x.extra_attrs.get('social_seed_source') for x in s14]}")

# ── 15. M2.2 话题状态不退化 ──────────────────────────────────────
rows15 = [row(-4000, "我在克拉玛依上学", "哦，克拉玛依啊。感觉怎么样？"),
          row(-3900, "很无聊", "嗯，那就慢慢走"),
          row(-3800, "谢谢", "不客气")]
kg, cc = mk_cc(rows15)
st15 = cc._topic_response_state(rows15, 0, time.time())
check("15 M2.2话题状态不退化", st15[0] == "D" and st15[1] == "closed", str(st15))

# ── 16. 认知证据闸不变 ───────────────────────────────────────────
kg, cc = mk_cc([])
c16 = ci(kg, "CI_ev", ["不存在的事实节点_xyz"])
ev16 = cc._basis_evidence(c16.extra_attrs["basis"])
check("16 认知证据闸不变",
      not any(ev16.values()) if isinstance(ev16, dict) else not ev16, str(ev16))

# ── 17. prompt 来源归属正确 ──────────────────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_digest_NSA归属", NSA_TEXT,
              hours_ago=1, kind="activity_digest",
              urls=["https://www.nsa.gov/press"])
s17 = cc._activity_seed_candidates()
if s17:
    s17[0].extra_attrs["expression_lane"] = "social"
p17 = cc.build_proactive_user(s17[0], "【材料】测试") if s17 else ""
check("17 prompt来源归属正确",
      bool(s17) and "不是你亲身经历" in p17 and "不是对方说的" in p17,
      f"marked={'不是你亲身经历' in p17}")

# ── 18. typing 挂起与治理不受影响 ────────────────────────────────
kg, cc = mk_cc([])
cc.config["user_typing_pause_enabled"] = True
cc._last_user_ts = time.time()
activity_node(kg, "Activity_activity_browse_typing",
              "刚刚读到一段有价值的量子计算新进展", hours_ago=1,
              urls=["https://x.com/q"])
s18 = cc._activity_seed_candidates()
check("18 typing挂起与治理不受影响",
      len(s18) == 1 and s18[0].extra_attrs["status"] == CC.ST_READY,
      f"seeds={len(s18)}")

print("=" * 92)
print(f"总计 {PASS+FAIL} 项，失败 {FAIL} 项")
print("ALL PASS" if FAIL == 0 else f"FAILED: {FAIL}")
print("=" * 92)
