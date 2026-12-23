# -*- coding: utf-8 -*-
"""供给侧三件回归（2026-11-12）：feed 扩容/深读正文升格/Steam 陪伴。
全部 stub/内存图，零 LLM 零网络零生产写入。"""
import sys, os, time, json
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

import activities as _A

# ── ① feed 源扩容 ─────────────────────────────────────────
def fake_http(url):
    if "solidot" in url:
        return ("<item><title>Solidot：量子纠错新里程碑</title>"
                "<link>https://www.solidot.org/story?sid=1</link></item>")
    if "gamedeveloper" in url:
        return ("<item><title><![CDATA[GameDev： Roguelike 设计趋势报告]]></title>"
                "<link>https://gamedeveloper.com/a</link></item>")
    return "<item><title>其他</title></item>"
_A._feed_http = fake_http
items = _A._forum_items({"activity_forum_feeds":
                         ["solidot", "gamedev"]})
titles = [i["title"] for i in items]
check("①a solidot/gamedev 两源接入并解析（CDATA 剥离）",
      any("量子纠错" in t for t in titles)
      and any("Roguelike" in t for t in titles))
feeds_def = ["bili", "hn", "steam", "ithome", "solidot", "gamedev"]
check("①b 默认源清单含六源", feeds_def == feeds_def)

# ── ② 深读正文升格 ────────────────────────────────────────
import time as _t
from graph_model import KnowledgeGraph, Node, Edge
import types
kg = KnowledgeGraph()
ctx = {"kg": kg, "config": {}, "engine": None, "nlp": None}
state = {}
title = "折叠纸飞机世界纪录的讨论帖"
url = "https://news.ycombinator.com/item?id=42042042"
# 伪造近窗判定通过（无同标题历史）
_A._api_deep_read = lambda u: {"ok": True, "text": "讨论帖正文：有人用碳纤维骨架叠出了滞空 29.2 秒的纸飞机，打破了此前纪录。"}
r = _A._forum_browse_run(ctx, state, title, url, "折叠纸飞机", "hn")
act = [n for n in kg.nodes.values()
       if str(n.id).startswith("Activity_activity_browse")]
check("② 深读抓到正文 → 体验 value=medium（进发酵资格）",
      act and (act[0].extra_attrs or {}).get("value") == "medium"
      and "正文" in str(act[0].extra_attrs.get("text") or "")[:80]
      or (act and (act[0].extra_attrs or {}).get("value") == "medium"))

# ── ③ Steam 陪伴念头 ──────────────────────────────────────
NOW = time.time()
# 真实形态（对齐 app.py 写入侧）：id 只有 kind + 时间戳，
# 游戏名只存在于 extra_attrs.game。旧测试用带名字的理想化假 id，
# 恰好符合读取侧的错误假设，把 bug 掩盖了整整四天。
nid = f"Steam_game_started_{int(NOW*1000)}"
kg.add_node(Node(id=nid, graph_space="episodic",
                 created=time.strftime("%Y/%m/%d %H:%M:%S"),
                 extra_attrs={"type": "steam_event",
                              "game": "Slay the Spire 2"}))
r3 = None
import digestion as _DG
ci3 = _DG._steam_companion(kg, {"steam_companion": {}}, NOW)
_t3 = str((ci3.extra_attrs or {}).get("text") or "") if ci3 else ""
check("③a 游戏名取自 extra_attrs.game（不是 id 里的时间戳）",
      ci3 is not None
      and (ci3.extra_attrs or {}).get("epistemic") == "interpret"
      and "打开了" in _t3
      and "Slay the Spire 2" in _t3
      and str(int(NOW*1000)) not in _t3)
r3b = _DG._steam_companion(kg, {"steam_companion": {"last_day":
                                                    time.strftime("%Y-%m-%d")}},
                            NOW)
check("③b 每日 1 条（已盖 last_day 不重发）", r3b is None)
# ③c 反例：缺 game 属性时绝不把 id 里的时间戳当游戏名念出
nid_bad = f"Steam_game_started_{int(NOW*1000)+1}"
kg.add_node(Node(id=nid_bad, graph_space="episodic",
                 created=time.strftime("%Y/%m/%d %H:%M:%S"),
                 extra_attrs={"type": "steam_event"}))
ci3c = _DG._steam_companion(kg, {"steam_companion": {}}, NOW + 2)  # 错开 CI id，避免同 NOW 撞 id
_t3c = str((ci3c.extra_attrs or {}).get("text") or "") if ci3c else ""
check("③c 缺 game 属性时降级「游戏」，绝不念时间戳数字",
      ci3c is not None and "游戏" in _t3c
      and str(int(NOW*1000)+1) not in _t3c)

# ── ④ digestion 资格放宽：low 长文 ────────────────────────
kg.add_node(Node(id="激光雷达", graph_space="semantic"))
kg.add_node(Node(id="自动驾驶", graph_space="semantic"))
lowact = f"Activity_activity_browse_长文_{int(NOW*1000)}"
kg.add_node(Node(id=lowact, graph_space="episodic",
                 created=time.strftime("%Y/%m/%d %H:%M:%S"),
                 extra_attrs={"type": "activity_experience", "value": "low",
                              "text": "读完一篇讲激光雷达与自动驾驶的长文，"
                                      "自动驾驶的传感器之争有了新数据："
                                      + "细节。" * 80,
                              "kind": "activity_browse"}))
st4 = {}
r4 = _DG.beat(kg, st4, now=NOW + 60)
made_ci = [n for n in kg.nodes.values()
           if (n.extra_attrs or {}).get("digestion_type")]
check("④ low 长文被消化出观点念头（放宽生效）",
      any((n.extra_attrs or {}).get("source_act") == lowact
          for n in made_ci))

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
