# -*- coding: utf-8 -*-
"""M2.2 受控验证：话题回应状态 + prompt 跨段去重，15 场景。

独立副本（tempfile），合成 chat_log，真 ContinuousCognition + 真
KnowledgeGraph + 生产方法本体；不加载生产 runtime_graph、不写生产记忆。
用法： E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_social_m22_20261202.py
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


def row(ago_s, user, reply="", proactive=False):
    return {"time": now_iso(ago_s), "user_input": user,
            "system_response": reply, "proactive": proactive}


def state_of(cc, rows, needle):
    for i, e in enumerate(rows):
        if needle in str(e.get("user_input") or ""):
            return cc._topic_response_state(rows, i, time.time())
    return None


print("=" * 90)
print("M2.2 受控验证 · 话题回应状态 + 去重（15 场景，独立副本）")
print("=" * 90)

# ── 1. 用户提出话题，Haru 尚未回应（A）──────────────────────────
rows1 = [row(-1800, "我在克拉玛依上学", reply="")]
kg, cc = mk_cc(rows1, interests=["杀戮尖塔"])
st = state_of(cc, rows1, "克拉玛依")
tc = cc._topic_candidates()
check("1 未回应(A)", st[0] == "A" and tc and tc[0]["state"] == "A",
      f"state={st} cand={[(x['state'], x['score']) for x in tc]}")

# ── 2. Haru 回应后用户继续追问（B）─────────────────────────────
rows2 = [row(-3600, "我在克拉玛依上学", "哦，克拉玛依啊，那边冷吗？"),
         row(-3500, "冷啊，零下二十度，那冬天怎么过？", "穿厚点呗")]
kg, cc = mk_cc(rows2)
st = state_of(cc, rows2, "我在克拉玛依上学")
check("2 回应后追问(B)", st[0] == "B" and st[1] == "open" and "question" in st[2],
      str(st))

# ── 3. Haru 回应后用户补充新事实（B）───────────────────────────
rows3 = [row(-4000, "最近在玩杀戮尖塔", "是吗，好玩吗"),
         row(-3900, "上次打到第17层拿了个遗物特别强", "厉害啊")]
kg, cc = mk_cc(rows3, interests=["杀戮尖塔"])
st = state_of(cc, rows3, "最近在玩杀戮尖塔")
check("3 回应后补新事实(B)", st[0] == "B" and st[2] == "new_user_input", str(st))

# ── 4. Haru 回应后双方自然结束（D-closed）──────────────────────
rows4 = [row(-4000, "我在克拉玛依上学", "哦，克拉玛依啊。感觉怎么样？"),
         row(-3900, "很无聊", "嗯，那就慢慢走"),
         row(-3800, "谢谢", "不客气")]
kg, cc = mk_cc(rows4)
st = state_of(cc, rows4, "我在克拉玛依上学")
check("4 自然收束(D-closed)", st[0] == "D" and st[1] == "closed", str(st))

# ── 5. 回应后无新内容，旧话题不反复占据候选（C）────────────────
rows5 = [row(-4000, "我在克拉玛依上学", "哦，克拉玛依啊。在那边感觉怎么样？"),
         row(-3900, "很无聊", "嗯，那就慢慢走")]
kg, cc = mk_cc(rows5, interests=["杀戮尖塔"])
tc = cc._topic_candidates()
cr = next((x for x in tc if "克拉玛依" in x["text"]), None)
seed = cc._social_seed_candidates()
check("5 已回应无新内容(C)不物化",
      cr and cr["state"] == "C" and cr["score"] < 0.4
      and not any("克拉玛依" in str(s.extra_attrs.get("social_seed_text"))
                  for s in seed),
      f"cand={[(x['text'][:14], x['state'], x['score']) for x in tc]} seed={len(seed)}")

# ── 6. 用户重新提起已回应话题（无新信息）→ C 降权 ──────────────
rows6 = [row(-5000, "我在克拉玛依上学", "哦，克拉玛依啊，冷吗？"),
         row(-4800, "很无聊", "嗯"),
         row(-1000, "我在克拉玛依上学", "我记得你说过")]
kg, cc = mk_cc(rows6)
tc = cc._topic_candidates()
cr = next((x for x in tc if "克拉玛依" in x["text"]), None)
check("6 重提旧话题无新信息(C)",
      cr and cr["state"] == "C" and cr["state_sub"] == "repeat_no_progress",
      f"{(cr or {}).get('why')} / {[(x['text'][:14], x['state']) for x in tc]}")

# ── 7. 旧话题出现真正新切入点（带新锚点）→ B 重开 ──────────────
rows7 = [row(-5000, "我在克拉玛依上学", "哦，克拉玛依啊，冷吗？"),
         row(-4800, "很无聊", "嗯"),
         row(-1000, "我在克拉玛依上学，最近发现了个超棒的滑雪场", "滑雪场？在哪儿？")]
kg, cc = mk_cc(rows7)
tc = cc._topic_candidates()
cr = next((x for x in tc if "滑雪场" in x["text"]), None)
# 新文本带上了"克拉玛依上学"全部内容 + 新锚点"滑雪场"：
# _topic_has_new_info 识别为实质新信息；新文本作为独立候选重新进入池，
# 不被当作旧话题的重复无进展而强降权（score≥0.4）。
new_info = cc._topic_has_new_info("我在克拉玛依上学，最近发现了个超棒的滑雪场",
                                  "我在克拉玛依上学")
check("7 新切入点重开(B)",
      new_info and cr and cr["score"] >= 0.4
      and cr["state_sub"] != "repeat_no_progress",
      f"new_info={new_info} cand={[(x['text'][:18], x['state'], x['score']) for x in tc]}")

# ── 8. 用户明确叫停话题不重新激活（D-stop）─────────────────────
rows8 = [row(-5000, "别再提那个游戏了，烦", "好，不提了"),
         row(-1000, "今天天气不错", "是啊")]
kg, cc = mk_cc(rows8, interests=["杀戮尖塔"])
tc = cc._topic_candidates()
check("8 叫停话题剔除(D-stop)",
      not any("别再提" in x["text"] for x in tc),
      str([x["text"][:18] for x in tc]))

# ── 9. 同一个话题在 prompt 中只出现一次 ────────────────────────
rows9 = [row(-4000, "我在克拉玛依上学", "哦，克拉玛依啊。在那边感觉怎么样？"),
         row(-3900, "很无聊", "嗯，慢慢走")]
kg, cc = mk_cc(rows9, interests=["杀戮尖塔"])
c9 = ci(kg, "CI_m22_9", ["用户"], goal="follow_up")
c9.extra_attrs.update({"expression_lane": "social",
                       "social_seed_source": "topic",
                       "social_seed_text": "我在克拉玛依上学"})
# 模拟真实链路：ctx 里已含 render_cognitive_state 的对话原文段（用户说+我回答过）
raw9 = ["- 12:08 用户说：我在克拉玛依上学",
        "- 12:08 我回答过：“哦，克拉玛依啊。在那边感觉怎么样？”"]
ctx9 = "【最近真实发生的对话】\n" + "\n".join(raw9)
p9 = cc.build_proactive_user(c9, ctx9, raw9)
# 对话原文里"用户说"那一行保留 1 次；社交语境段不应再重复注入该话题
n_raw = p9.count("我在克拉玛依上学")
check("9 同话题prompt只留一次", n_raw == 1,
      f"count={n_raw} social_seg={'最近聊到的' in p9 or '想起一句' in p9}")

# ── 10. 不同话题不因相似文本被错误合并 ─────────────────────────
rows10 = [row(-4000, "我在克拉玛依上学", "哦，克拉玛依"),
          row(-3900, "我在克拉玛依上学，但我朋友在乌鲁木齐上学", "哦？")]
kg, cc = mk_cc(rows10)
tc = cc._topic_candidates()
check("10 不同话题不误并",
      len(tc) == 2 and any("乌鲁木齐" in x["text"] for x in tc),
      str([x["text"][:30] for x in tc]))

# ── 11. 纯兴趣候选仍可独立产生 ────────────────────────────────
kg, cc = mk_cc([], interests=["杀戮尖塔"])
if "用户" not in kg.nodes:
    kg.add_node(Node(id="用户", weight=0.5, label="declarative-semantic",
                     graph_space="semantic", extra_attrs={"type": "concept"}))
kg.add_edge(CC.Edge(src="用户", dst="杀戮尖塔", relation="关注", weight=0.8))
seed = cc._social_seed_candidates()
check("11 纯兴趣独立候选", len(seed) == 1
      and seed[0].extra_attrs["social_seed_source"] == "interest",
      str([(s.extra_attrs["social_seed_source"], s.extra_attrs["social_seed_text"])
           for s in seed]))

# ── 12. 兴趣候选不伪造经历 ────────────────────────────────────
kg, cc = mk_cc([], interests=["杀戮尖塔"])
if "用户" not in kg.nodes:
    kg.add_node(Node(id="用户", weight=0.5, label="declarative-semantic",
                     graph_space="semantic", extra_attrs={"type": "concept"}))
kg.add_edge(CC.Edge(src="用户", dst="杀戮尖塔", relation="关注", weight=0.8))
seed = cc._social_seed_candidates()
c12 = ci(kg, "CI_m22_12", ["杀戮尖塔"], goal="follow_up")
c12.extra_attrs.update({"expression_lane": "social",
                        "social_seed_source": "interest",
                        "social_seed_text": "杀戮尖塔"})
p12 = cc.build_proactive_user(c12, "【材料】测试", [])
check("12 兴趣只代表关注不伪造经历",
      bool(seed) and "只代表关注，不代表你最近" in p12
      and "不需要新的结论或新证据" in p12,
      p12[-300:])

# ── 13. 认知通道证据闸保持不变 ────────────────────────────────
kg, cc = mk_cc([])
kg.add_node(Node(id="水豚", weight=0.5, label="declarative-semantic",
                 graph_space="semantic", extra_attrs={"type": "concept"}))
c13 = ci(kg, "CI_m22_13", ["水豚"], goal="share_related_knowledge",
         dialogue_act="assertive")
cc._evaluate_expression_v2(time.time(), True, 0)
ev = c13.extra_attrs.get("expression_eval") or {}
check("13 认知闸不变", ev.get("reason") == "eligibility_no_evidence"
      and c13.extra_attrs.get("expression_lane") != "social", str(ev.get("reason")))

# ── 14. user_input / system_response 归属保持正确 ─────────────
rows14 = [row(-120, "谢谢，你还记得我在哪里上学吗", "不记得了"),
          row(-90, "我在克拉玛依上学", "哦，克拉玛依"),
          row(-60, "很无聊", "嗯，那就慢慢走"),
          row(-600, "我自己主动说的", "这是我说的", proactive=True)]
kg, cc = mk_cc(rows14)
said = [t for t, _ in cc._said_recent()]
ledger = [t for _, t in cc._spoken_ledger()]
_user_utterances = ("谢谢，你还记得我在哪里上学吗", "我在克拉玛依上学", "很无聊")
check("14 归属正确",
      not any(u in t for t in said for u in _user_utterances)
      and any("嗯，那就慢慢走" in t for t in said)
      and any("我在克拉玛依上学" in t for t in ledger),
      f"said={said[:4]} ledger_has_user={any('我在克拉玛依上学' in t for t in ledger)}")

# ── 15. typing 挂起与治理机制不受影响 ─────────────────────────
kg, cc = mk_cc([row(-1000, "我在克拉玛依上学", reply="")], interests=["杀戮尖塔"])
cc.config["user_typing_pause_enabled"] = True
cc.user_typing_provider = lambda: True
before = len(cc.nlp.calls)
cc.tick_express_check()
check("15 typing挂起", len(cc.nlp.calls) == before, f"calls={len(cc.nlp.calls)}")

print("=" * 90)
print(f"总计 {PASS + FAIL} 项，失败 {FAIL} 项")
print("ALL PASS" if FAIL == 0 else "HAS FAILURES")
if FAIL:
    sys.exit(1)
