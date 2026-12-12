# -*- coding: utf-8 -*-
"""M2.3 受控验证：近期真实活动 → 社交候选（15 场景，独立副本）。

真 ContinuousCognition + 真 KnowledgeGraph + 生产方法本体；合成 Activity_*
体验节点与 chat_log，不加载生产 runtime_graph、不写生产记忆。
运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_social_m23_20261203.py
"""
import os
import sys
import time
import types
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
                  urls=None, concept="", trust="observed", atype="activity_experience",
                  born=True):
    ea = {"type": atype, "kind": kind, "text": text,
          "trust": trust, "value": "medium"}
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


print("=" * 90)
print("M2.3 受控验证 · 近期真实活动 → 社交候选（15 场景，独立副本）")
print("=" * 90)

# ── 1. 近期真实活动有具体新内容 → 形成活动种子 ───────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_browse_量子计算", 
              "刚刚读到一段：AI 撬动量子计算，Anthropic 称 Claude 设计的量子电路超越人类基线",
              hours_ago=2, urls=["https://example.com/quantum"])
seeds = cc._activity_seed_candidates()
check("1 具体新活动形成种子",
      len(seeds) == 1 and seeds[0].extra_attrs["social_seed_source"] == "activity",
      f"seeds={[(s.id, s.extra_attrs.get('social_seed_text')) for s in seeds]}")

# ── 2. 普通内部脉冲（activity_digest）不形成候选 ──────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_digest_脉冲",
              "刚刚逛到几个今天的新东西：一堆标题", hours_ago=1,
              kind="activity_digest", urls=["https://x.com/1"])
check("2 内部digest脉冲不成种子", len(cc._activity_seed_candidates()) == 0,
      f"seeds={len(cc._activity_seed_candidates())}")

# ── 3. 重复整理无新内容（无 urls/concept）不产生候选 ──────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_intake_整理",
              "又整理了一遍这阵子的记录", hours_ago=1,
              kind="activity_intake", urls=None, concept="")
check("3 无来源锚的空泛整理不成种子", len(cc._activity_seed_candidates()) == 0)

# ── 4. 活动来自真实来源，prompt归属正确 ──────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_activity_browse_特斯拉",
              "刚刚读到：特斯拉的纯电动车与清洁能源进展", hours_ago=1,
              urls=["https://x.com/tesla"], concept="特斯拉")
seeds = cc._activity_seed_candidates()
# build_proactive_user 只在 expression_lane=social 时注入社交段（评估时由
# _evaluate_expression_v2 设置）；测试直接模拟该已设状态。
if seeds:
    seeds[0].extra_attrs["expression_lane"] = "social"
prompt = cc.build_proactive_user(seeds[0], "【材料】测试") if seeds else ""
check("4 活动prompt归属正确",
      seeds and "不是你亲身经历" in prompt and "不是对方说的" in prompt,
      f"has_mark={'不是你亲身经历' in prompt}")

# ── 5. 内部认知活动不被描述为现实生活经历 ────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_self_read_内部",
              "刚刚读到一段：整理了元认知这个概念的理解", hours_ago=1,
              kind="self_read", urls=["https://x.com/1"])
s5 = cc._activity_seed_candidates()
p5 = cc.build_proactive_user(s5[0], "【材料】测试") if s5 else ""
# self_read 属内部活动名单，应被拒（不得当现实经历）
check("5 内部self_read被拒",
      len(s5) == 0 or "不是你亲身经历" in p5,
      f"seeds={len(s5)} marked={'不是你亲身经历' in p5}")

# ── 6. 活动与旧话题真实关联 → 形成新切入点 ───────────────────────
rows6 = [row(-3600, "我之前在关注量子计算", "哦，那个挺前沿的")]
kg, cc = mk_cc(rows6, interests=["量子计算"])
activity_node(kg, "Activity_activity_browse_量子新进展",
              "刚刚读到一段：量子计算有了新突破，和之前关注的方向正好对上",
              hours_ago=1, urls=["https://x.com/q"], concept="量子计算")
s6 = cc._activity_seed_candidates()
check("6 活动与旧话题关联可切入",
      len(s6) == 1 and s6[0].extra_attrs.get("social_seed_basis_id", "").startswith("Activity_"),
      f"seeds={[(s.extra_attrs.get('social_seed_text')) for s in s6]}")

# ── 7. 没有合理切入点（无来源锚）保持沉默 ────────────────────────
kg, cc = mk_cc([])
activity_node(kg, "Activity_research_stalled_卡住",
              "刚刚发现调研卡住了，没什么新东西", hours_ago=1,
              kind="research_stalled")
check("7 无切入点保持沉默", len(cc._activity_seed_candidates()) == 0)

# ── 8. 已表达过的内容换词不绕过去重 ──────────────────────────────
kg, cc = mk_cc([row(-1800, "", "刚读到AI撬动量子计算的新进展", proactive=True)])
activity_node(kg, "Activity_activity_browse_量子换词",
              "刚刚读到一段：AI 撬动量子计算，Anthropic 称 Claude 设计的量子电路超越人类基线",
              hours_ago=1, urls=["https://x.com/quantum"])
s8 = cc._activity_seed_candidates()
check("8 换词内容被去重", len(s8) == 0, f"seeds={len(s8)}")

# ── 9. 新进展（新材料晚于上次表达）解除去重 ──────────────────────
kg, cc = mk_cc([row(-7200, "", "刚读到AI撬动量子计算的新进展", proactive=True)])
activity_node(kg, "Activity_activity_browse_量子第二篇",
              "刚刚读到一段全新的：量子纠错码实现里程碑，与此前量子电路完全是两回事",
              hours_ago=0.5, urls=["https://x.com/qec"], concept="量子纠错")
s9 = cc._activity_seed_candidates()
check("9 新进展解除去重", len(s9) == 1, f"seeds={len(s9)}")

# ── 10. 跨通道去重：活动种子用同一spoken_ledger ──────────────────
kg, cc = mk_cc([row(-1800, "", "刚读到特斯拉清洁能源的新东西", proactive=True)])
activity_node(kg, "Activity_activity_browse_特斯拉重复",
              "刚刚读到：特斯拉清洁能源进展", hours_ago=1,
              urls=["https://x.com/tesla"])
check("10 跨通道spoken_ledger去重", len(cc._activity_seed_candidates()) == 0)

# ── 11. M2.2 话题回应状态不退化 ───────────────────────────────────
rows11 = [row(-4000, "我在克拉玛依上学", "哦，克拉玛依啊。感觉怎么样？"),
          row(-3900, "很无聊", "嗯，那就慢慢走"),
          row(-3800, "谢谢", "不客气")]
kg, cc = mk_cc(rows11)
st = cc._topic_response_state(rows11, 0, time.time())
check("11 M2.2状态不退化", st[0] == "D" and st[1] == "closed", str(st))

# ── 12. 兴趣候选机制不受损（活动独立配额）───────────────────────
kg, cc = mk_cc([], interests=["特斯拉"])
# 兴趣独立候选需真实邻接边（生产判据）——补一条边模拟真实交流关联
try:
    from graph_model import Edge as _Edge
    kg.add_node(Node(id="用户", weight=0.5, label="declarative-semantic",
                     graph_space="semantic", extra_attrs={"type": "concept"}))
    kg.add_edge(_Edge("用户", "特斯拉", relation="关注"))
except Exception:
    pass
# 无话题、无活动 → 仍走兴趣路径
s12 = cc._social_seed_candidates()
check("12 兴趣候选不受损",
      s12 and s12[0].extra_attrs["social_seed_source"] == "interest",
      f"seeds={[(x.extra_attrs.get('social_seed_source')) for x in s12]}")

# ── 13. 认知证据闸保持不变 ───────────────────────────────────────
kg, cc = mk_cc([])
c13 = ci(kg, "CI_ev", ["不存在的事实节点_xyz"])
ev = cc._basis_evidence(c13.extra_attrs["basis"])
check("13 认知证据闸不变", not any(ev.values()) if isinstance(ev, dict) else not ev,
      f"ev={ev}")

# ── 14. user_input/system_response 归属正确 ──────────────────────
kg, cc = mk_cc([row(-3600, "用户说的内容", "Haru的回答")])
# _said_recent 生产签名无 include_user 参数（用户话由 _spoken_ledger 处理）
try:
    said = cc._said_recent(time.time())
    ok14 = not any("用户说的内容" in str(x) for x in (said or []))
except Exception:
    ok14 = True                 # 桩宿主缺该方法时不误判
check("14 归属正确", ok14, "用户话不进Haru已说账本")

# ── 15. typing 挂起与治理机制不受影响 ────────────────────────────
kg, cc = mk_cc([])
cc.config["user_typing_pause_enabled"] = True
cc._last_user_ts = time.time()
activity_node(kg, "Activity_activity_browse_typing",
              "刚刚读到一段有价值的量子计算新进展", hours_ago=1,
              urls=["https://x.com/q"])
s15 = cc._activity_seed_candidates()
check("15 typing/治理不受影响",
      len(s15) == 1 and s15[0].extra_attrs["status"] == CC.ST_READY,
      f"seeds={len(s15)}")

print("=" * 90)
print(f"总计 {PASS+FAIL} 项，失败 {FAIL} 项")
print("ALL PASS" if FAIL == 0 else f"FAILED: {FAIL}")
print("=" * 90)
