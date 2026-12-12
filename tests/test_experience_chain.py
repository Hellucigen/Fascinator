# -*- coding: utf-8 -*-
"""经验→表达链路闭环回归（2026-11-11）。
活动读取→深读→写图（带出处/concept 边/正文）→collect_items 收进 E 条目
→扩散可达→幂等→身份枢纽不动。全 mock 零网络零 LLM。"""
import os
import sys
import tempfile
import time

ROOT = r"E:\Project\Repositories\Fascinator"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "FAS-Cognitive"))
sys.stdout.reconfigure(encoding="utf-8")
import logging
logging.basicConfig(level=logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from graph_model import KnowledgeGraph, Node
import activities as _A
import projects as _P
from citation_ledger import collect_items, build_ledger

TMP = tempfile.mkdtemp(prefix="exp_chain_")
os.environ["FAS_LIVING_DATA_DIR"] = TMP

class StubEngine:
    def __init__(self): self.active = []
    def mark_active(self, nid):
        self.active.extend(nid if isinstance(nid, list) else [nid])

def make_ctx():
    kg = KnowledgeGraph()
    kg.add_node(Node(id="用户", weight=0.9, graph_space="self",
                     activation=0.5))
    kg.add_node(Node(id="杀戮尖塔", weight=0.8, graph_space="semantic",
                     activation=1.5))
    eng = StubEngine()
    return {"kg": kg, "engine": eng, "config": {},
            "save_fn": lambda: None, "curiosity": None,
            "busy": lambda: False}, kg, eng

FEEDS = [{"title": "杀戮尖塔2 补丁 0.113：新遗物「时之沙」上线",
          "src": "steam", "url": "https://store.steampowered.com/news/77"},
         {"title": "短标题", "src": "hn", "url": ""}]

# ── ① 活动写回：正文/出处/concept 边全部入图 ─────────────
ctx, kg, eng = make_ctx()
state = {}
_orig_fi = _A._forum_items
_orig_dr = _A._api_deep_read
_A._forum_items = lambda cfg: FEEDS
_LONG = ("开发者日志：新遗物时之沙可以让战斗回溯一回合，与霜狼stacking"
         "产生新combo，平衡性调整涉及三层卡牌与两个遗物，修复了三层地图"
         "事件不触发的旧 bug，另附完整改动清单与社区投票链接。") * 2
_A._api_deep_read = lambda url: {"ok": True, "source": url, "text": _LONG}
d = _P.digest_beat(ctx, state)
_A._forum_items, _A._api_deep_read = _orig_fi, _orig_dr

exp_nodes = [n for n in kg.nodes.values()
             if (n.extra_attrs or {}).get("type") == "activity_experience"]
check("①a digest 体验节点已入图（episodic）",
      d["done"] and len(exp_nodes) == 1
      and exp_nodes[0].graph_space == "episodic")
ea = exp_nodes[0].extra_attrs or {}
check("①b 正文摘要完整存储（>180，text_limit=600 生效）",
      len(str(ea.get("text") or "")) > 180 and "时之沙" in ea.get("text"))
check("①c URL 出处入图（attrs.urls）",
      ea.get("urls") and "steampowered" in ea["urls"][0])
edges = [(e.src, e.dst, e.relation) for e in kg.edges
         if "Activity_activity_digest" in str(e.dst) or
         "Activity_activity_digest" in str(e.src)]
check("①d concept 双向语义边（杀戮尖塔→体验，扩散可达）",
      any(s == "杀戮尖塔" for s, _d, _r in edges)
      and any(_d == "杀戮尖塔" for _s, _d, _r in edges))

# ── ② 证据可引用：collect_items 收进 E 条目 ──────────────
items = collect_items(kg, [], [])
led_text, led_map = build_ledger(items)
check("②a 活动体验进证据清单（正文摘要在 E 文本里）",
      any("时之沙" in str(t) for _k, t, _u in items))
check("②b E 条目带出处 URL（可验证引用）",
      "steampowered" in led_text)
check("②c E 编号封闭映射生成", len(led_map) >= 1)

# ── ③ 激活参与：扩散可达 ────────────────────────────────
check("③a 体验节点激活=medium 档 1.3 且被 mark_active",
      abs(float(exp_nodes[0].activation) - 1.3) < 0.01
      and any("activity_digest" in str(a) for a in eng.active))
check("③b 概念→体验边存在（从杀戮尖塔扩散可到达）",
      any(e.src == "杀戮尖塔" and "digest" in str(e.dst)
          for e in kg.edges))

# ── ④ 幂等：同 feed 重跑不重复 ──────────────────────────
_A._forum_items = lambda cfg: FEEDS
_A._api_deep_read = lambda url: {"ok": True, "source": url, "text": _LONG}
d2 = _P.digest_beat(ctx, state)
_A._forum_items, _A._api_deep_read = _orig_fi, _orig_dr
exp2 = [n for n in kg.nodes.values()
        if (n.extra_attrs or {}).get("type") == "activity_experience"]
check("④ 同 feed 重跑去重（_seen 全量窗口，不重复建节点）",
      len(exp2) == 1)

# ── ⑤ 身份枢纽不破 + 不造概念 ───────────────────────────
check("⑤a 用户节点无 concept 边误连（身份枢纽只保留原有用户边）",
      all(not ("Activity" in str(e.dst) and e.src == "用户")
          or e.relation == "相关" for e in kg.edges if e.src == "用户"))
# 2026-11-11 见新即学治理后：digest 标题新实体走吸收管线（建语义节点
# + 体验—涉及→实体 来源边 + browse:URL 出处），泛词（补丁）被过滤。
# 防污染精神保留：新实体必须有来源边锚定（生而不孤）且带出处。
_tzs = kg.nodes.get("时之沙")
_tzs_in = [e for e in kg.edges if e.dst == "时之沙"
           and e.relation == "涉及"] if _tzs else []
check("⑤b digest 新实体吸收带锚定与出处（泛词过滤不建）",
      _tzs is not None and _tzs.graph_space == "semantic"
      and len(_tzs_in) >= 1
      and "browse:" in str((_tzs.extra_attrs or {}).get("source") or "")
      and kg.nodes.get("补丁") is None)

# ── ⑥ 审计防线不动：无据断言仍被拦（演示 E 引用语义）─────
led_e_ids = list(led_map.keys())
check("⑥ E 清单封闭 id（伪造 E99 不在映射中→审计可判编造）",
      led_e_ids and all(e.startswith("E") for e in led_e_ids)
      and "E99" not in led_map)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
