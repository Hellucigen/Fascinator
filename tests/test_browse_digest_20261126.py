# -*- coding: utf-8 -*-
"""2026-11-26 回归：搜索分支 browse "点进去了却答不出里面有什么"。

根因：browse_beat 搜索分支 read_page 成功后只写"读了一页"布尔，
正文没进经历；事实段/证据清单只有标题，回答侧为避免瞎编只能说
"没看"。本套钉住三件事：
  1) 抓到正文 → 经历写"页面打开了，扫到一段：<digest>"；
  2) 摘要必须穿过事实段 220 字截断与证据清单 240 字截断；
  3) 抓不到正文/页面没打开 → 如实收口，绝不再写"读了一页"。
零网络零 LLM。运行: python tests/test_browse_digest_20261126.py
"""
import os
import sys
import time
import tempfile

_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _root)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_root, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")

import logging
logging.disable(logging.CRITICAL)

import activities as A                                  # noqa: E402
import living_loop as LL                                # noqa: E402
from graph_model import KnowledgeGraph                  # noqa: E402
from config import DEFAULT_CONFIG                       # noqa: E402
from continuous_cognition import _recent_activity_experiences  # noqa: E402
from citation_ledger import collect_items, build_ledger        # noqa: E402

OK = []


def check(name, cond, detail=""):
    OK.append(bool(cond))
    print(("[PASS] " if cond else "[FAIL] ") + name +
          ((" | " + str(detail)[:300]) if detail and not cond else ""))


_TD = tempfile.mkdtemp(prefix="fas_browse_digest_")
_ORIG_STATE = A._STATE_PATH_OVERRIDE
_ORIG_DATA = os.environ.get("FAS_LIVING_DATA_DIR")
_ORIG_SEARCH, _ORIG_READ = LL.web_search_fn, LL.read_page
A._STATE_PATH_OVERRIDE = os.path.join(_TD, "state.json")
A._save_state({})
os.environ["FAS_LIVING_DATA_DIR"] = _TD

TITLE = "每日一句经典语录 | 名人名言摘抄 - 木鱼查询"
DIGEST = "人生没有白走的路，每一步都算数。今天这句被反复翻出来，像在提醒别急着给经历下结论。"


class _Curiosity:
    def get_curiosity_state(self, kg):
        return {"active": False}


class _Engine:
    def get_topk(self, k=20):
        return ([{"id": "语录"}], [])


def browse_texts(page):
    """一次干净搜索拍，返回本拍写入的浏览经历文本。"""
    A._save_state({})                    # 清掉上拍 recent_seeds，否则种子被排除
    LL.web_search_fn = lambda: (lambda q, top_n=4: [
        {"title": TITLE, "url": "https://fake/quotes"}])
    LL.read_page = lambda u, **k: page
    kg = KnowledgeGraph()
    ctx = {
        "config": dict(DEFAULT_CONFIG), "kg": kg, "engine": _Engine(),
        "curiosity": _Curiosity(), "drive": None, "nlp": None,
        "save_fn": lambda: None, "search_fn": None,
        "has_gaps": False, "busy": lambda: False,
    }
    res = A.browse_beat(ctx, {})
    texts = [str((n.extra_attrs or {}).get("text") or "")
             for n in kg.nodes.values()
             if str((n.extra_attrs or {}).get("kind") or "")
             == "activity_browse"]
    return res, texts, kg


try:
    # ── B1-B5：正文摘要必须一路活到回答侧证据清单 ──
    res, texts, kg = browse_texts({"ok": True, "text": "  " + DIGEST + "  "})
    check("B0 browse 搜索拍完成", res.get("done") is True, res)
    check("B1 写入单条浏览经历", len(texts) == 1, texts)
    t = texts[0] if texts else ""
    check("B2 摘要写进经历（不再只有标题）",
          "页面打开了，扫到一段：" in t and DIGEST in t, t)
    check("B3 不再出现含糊的'读了一页'", "读了一页" not in t, t)

    lines = _recent_activity_experiences(kg, now=time.time())
    check("B4 事实段未被 60 字截断吃掉摘要",
          any(DIGEST in l for l in lines), lines)
    ledger, _ = build_ledger(collect_items(kg, life_lines=lines, chat_rows=[]))
    check("B5 证据清单未被 200 字截断吃掉摘要", DIGEST in ledger, ledger[-260:])

    # ── B6/B7：无正文与打不开都要收口，不冒充读过 ──
    _, texts2, _ = browse_texts({"ok": True, "text": "<html>反爬防护</html>"})
    t2 = texts2[0] if texts2 else ""
    check("B6 抓不到正文 → '页面打开了，但没留下正文摘要'",
          "页面打开了，但没留下正文摘要。" in t2 and "读了一页" not in t2, t2)
    _, texts3, _ = browse_texts({"ok": False, "text": ""})
    t3 = texts3[0] if texts3 else ""
    check("B7 页面没打开 → 如实写'页面没打开'",
          "页面没打开。" in t3 and "读了一页" not in t3, t3)

    # ── B9：站点 boilerplate 不算正文摘要（21:11 新京报案）──
    _, texts4, _ = browse_texts({"ok": True, "text": (
        "新京报以文字、图片、视频等全媒体形式，为用户提供全天候热点新闻，"
        "涵盖突发新闻、时事、财经、娱乐，致力于成为精品新闻网站。")})
    t4 = texts4[0] if texts4 else ""
    check("B9 站点自我介绍不算摘要",
          "没留下正文摘要" in t4 and "扫到一段" not in t4, t4)

    # ── B8：表达侧两级守卫确实进入两套模板 ──
    src = open(os.path.join(_root, "prompt_templates.py"),
               encoding="utf-8").read()
    n = src.count("页面打开了，扫到一段")
    check("B8 回答/主动模板都区分'有摘要才可复述'", n >= 2, "count=%d" % n)
finally:
    A._STATE_PATH_OVERRIDE = _ORIG_STATE
    if _ORIG_DATA is None:
        os.environ.pop("FAS_LIVING_DATA_DIR", None)
    else:
        os.environ["FAS_LIVING_DATA_DIR"] = _ORIG_DATA
    LL.web_search_fn, LL.read_page = _ORIG_SEARCH, _ORIG_READ

print("\n%d/%d passed" % (sum(OK), len(OK)))
sys.exit(0 if all(OK) else 1)
