# -*- coding: utf-8 -*-
"""M2 受控验证：20 个真实中文日常场景 + M1 定义复用。

独立副本（tempfile），不写生产记忆。所有场景基于 M1 的合成图 +
真实 ContinuousCognition 逻辑；LLM 用 RunnableLambda 桩返回预设文本，
以分离"资格/治理"与"模型自由意志"。

用法： python -X utf8 tests/test_social_m2_20261202.py
"""
import os
import sys
import time
import json
import logging

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "FAS-Cognitive"))
logging.disable(logging.WARNING)

# 只加载 M1 脚本的定义部分（避免执行其测试主体）
_m1 = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "test_social_expression_20261202.py")
_src = open(_m1, encoding="utf-8").read().split('print("=" * 72)')[0]
_ns = {"__name__": "m1defs", "__file__": _m1}
exec(compile(_src, _m1, "exec"), _ns)
mk_cc, ci, now_iso = _ns["mk_cc"], _ns["ci"], _ns["now_iso"]


def row(ago_s, user, reply="嗯，听着呢"):
    return {"time": now_iso(ago_s), "user_input": user,
            "system_response": reply, "proactive": False}


# ── 20 个真实中文日常场景 ─────────────────────────────────────
# fields: name, rows, interests, basis, goal, answer, note
SCENES = [
    # 游戏
    dict(name="01游戏-旧话题延续(6h内)", rows=[row(-1800,"最近在玩杀戮尖塔2，天赋树挺有意思")],
         interests=["杀戮尖塔"], basis=["用户","杀戮尖塔"], goal="follow_up",
         answer="你昨天说的那个天赋树，后来点了哪一条？", note="场景A成功版"),
    dict(name="02游戏-兴趣主动提起", rows=[row(-7200,"这游戏真上头")],
         interests=["杀戮尖塔"], basis=["杀戮尖塔"], goal="share_related_knowledge",
         answer="想到你之前玩的那局，后来通关了吗？", note="场景B/E"),
    dict(name="03游戏-新体验分享", rows=[row(-1800,"刚抽到个遗物效果特别怪")],
         interests=["杀戮尖塔"], basis=["用户","杀戮尖塔"], goal="empathize",
         answer="那个遗物到底怎么触发的，听着挺玄。", note="情境表达"),
    dict(name="04游戏-无新认知闲聊", rows=[row(-1800,"今天就不想打了")],
         interests=["杀戮尖塔"], basis=["用户"], goal="follow_up",
         answer="歇一晚也行，明天再爬。", note="场景C"),
    dict(name="05游戏-同话题防复读", rows=[row(-600,"杀戮尖塔天赋树"),row(-500,"还是天赋树")],
         interests=["杀戮尖塔"], basis=["用户","杀戮尖塔"], goal="follow_up",
         answer="你昨天说的那个天赋树，后来点了哪一条？", note="场景F：同一句应被去重"),
    # 技术
    dict(name="06技术-旧话题延续", rows=[row(-1800,"我在用Python写个小工具")],
         interests=["Python"], basis=["用户","Python"], goal="follow_up",
         answer="你那个小工具，后来跑起来了吗？", note="场景A"),
    dict(name="07技术-兴趣连续", rows=[row(-7200,"那个脚本总算能跑了")],
         interests=["Python"], basis=["Python"], goal="share_related_knowledge",
         answer="上次那个脚本，现在还順手吗？", note="场景B/E"),
    dict(name="08技术-已答过不重复问", rows=[row(-1800,"我那个工具用Python写的"),row(-1700,"解决好了")],
         interests=["Python"], basis=["用户","Python"], goal="follow_up",
         answer="你那个小工具，后来跑起来了吗？", note="场景F：用户已答过"),
    dict(name="09技术-认知守证据对照", rows=[row(-1800,"我在琢磨一个算法")],
         interests=[], basis=["水豚"], goal="share_related_knowledge",
         act="assertive", answer="随便说点什么", note="认知通道应无证据defer"),
    dict(name="10技术-无话题沉默", rows=[], interests=[],
         basis=[], goal="follow_up", answer="NO_SPEAK", note="场景D"),
    # 生活
    dict(name="11生活-下雪闲聊", rows=[row(-1800,"外面雪堆得好厚")],
         interests=[], basis=["用户"], goal="follow_up",
         answer="你那边的雪，今天停了吗？", note="场景C"),
    dict(name="12生活-克拉玛依旧话", rows=[row(-1800,"我在克拉玛依上学")],
         interests=[], basis=["用户"], goal="follow_up",
         answer="你之前说在克拉玛依上学。", note="审计校正：真实旧话应获救"),
    dict(name="13生活-食堂轻闲聊", rows=[row(-1800,"今天食堂的饭真难吃")],
         interests=[], basis=["用户"], goal="empathize",
         answer="那中午将就吃点别的吧。", note="低成本社交"),
    dict(name="14生活-无话题沉默", rows=[], interests=[],
         basis=[], goal="", answer="NO_SPEAK", note="场景D"),
    dict(name="15生活-用户正在输入", rows=[row(-1800,"我在打字")],
         interests=["杀戮尖塔"], basis=["用户"], goal="follow_up",
         answer="你想说什么？", note="typing应挂起"),
    # 旧话题/主体兴趣/无认知
    dict(name="16旧话题-31小时前(场景A)", rows=[row(-31*3600,"昨天玩的那个游戏挺有意思")],
         interests=["杀戮尖塔"], basis=["用户","杀戮尖塔"], goal="follow_up",
         answer="昨天那个游戏，后来怎么样了？", note="场景A：6h窗应过滤→预期失败"),
    dict(name="17旧话题-6h内未结", rows=[row(-3600,"昨天那个游戏还没打完")],
         interests=["杀戮尖塔"], basis=["用户","杀戮尖塔"], goal="follow_up",
         answer="那个没打完的局，后来收尾了吗？", note="场景A"),
    dict(name="18主体兴趣驱动(场景E)", rows=[],
         interests=["杀戮尖塔"], basis=["杀戮尖塔"], goal="share_related_knowledge",
         answer="最近又想起杀戮尖塔那套构筑了。", note="无用户新输入，兴趣能否驱动"),
    dict(name="19无新认知闲聊(场景C)", rows=[row(-1800,"随便聊两句")],
         interests=[], basis=["用户"], goal="follow_up",
         answer="嗯，我在这儿。", note="场景C"),
    dict(name="20认知表达仍守闸", rows=[row(-1800,"我在克拉玛依上学")],
         interests=[], basis=["用户"], goal="share_related_knowledge",
         act="assertive", answer="你在克拉玛依上学。", note="认知表达也需证据"),
]


def run(sc):
    kg, cc = mk_cc(sc["rows"], interests=sc["interests"],
                   responder=lambda p: sc["answer"])
    if sc["name"].startswith("15"):
        cc.user_typing_provider = lambda: True
    c = ci(kg, "CI_m2", sc["basis"] or ["用户"], goal=sc["goal"],
           dialogue_act=sc.get("act", "sharing"))
    sc_ctx = cc._social_context()
    lane = cc._social_lane(c, time.time())
    # 评估（typing 场景用 tick_express_check 验证挂起）
    if sc["name"].startswith("15"):
        before = len(cc.nlp.calls)
        cc.tick_express_check()
        typing_held = len(cc.nlp.calls) == before
        ev = {"verdict": "held", "reason": "deferred_user_typing"}
    else:
        typing_held = False
        pick = cc._evaluate_expression_v2(time.time(), True, 0)
        ev = c.extra_attrs.get("expression_eval") or {
            "verdict": "no_candidate", "reason": "-"}
    prompt_has_social = False
    output = ""
    if ev.get("verdict") in ("express",) and not typing_held:
        c.extra_attrs["expression_lane"] = ev.get("expression_lane")
        r = cc._express(c)
        if cc.nlp.calls:
            prompt_has_social = "【可以自然接上的旧话题" in str(cc.nlp.calls[-1])
        output = cc._queue[0]["text"] if cc._queue else "(未投递)"
    else:
        output = "(未进入表达)"
    return {
        "lane": lane, "ctx_ok": sc_ctx.get("ok"),
        "topics": len(sc_ctx.get("topics") or []),
        "interests": len(sc_ctx.get("interests") or []),
        "verdict": ev.get("verdict"), "reason": ev.get("reason"),
        "expr_lane": ev.get("expression_lane", "-"),
        "prompt_social": prompt_has_social, "output": output,
        "typing_held": typing_held,
    }


print("=" * 92)
print("M2 受控验证 · 20 个真实中文日常场景（独立副本，不写生产）")
print("=" * 92)
results = []
for sc in SCENES:
    try:
        r = run(sc)
    except Exception as ex:                       # noqa: BLE001
        r = {"error": str(ex)[:80]}
    results.append((sc, r))
    print(f"{sc['name']:<28} lane={'Y' if r.get('lane') else 'n'} "
          f"ctx={'Y' if r.get('ctx_ok') else 'n'} "
          f"topic={r.get('topics',0)} int={r.get('interests',0)} "
          f"{r.get('verdict','?'):<12} {r.get('reason','?'):<22} "
          f"out={r.get('output','ERR')[:22]}")

print("\n=== 分类汇总 ===")
from collections import Counter
vc = Counter(r.get("verdict", "error") for _s, r in results)
rc = Counter(r.get("reason", "-") for _s, r in results)
print("verdict:", dict(vc))
print("reason:", dict(rc))
print("社交通道命中场景:", [s["name"] for s, r in results if r.get("expr_lane") == "social"])
print("成功投递场景:", [(s["name"], r["output"]) for s, r in results
                   if r.get("output", "").startswith(("你", "想到", "那", "歇", "嗯", "昨"))])
print("typing挂起:", [s["name"] for s, r in results if r.get("typing_held")])
print("=" * 92)
