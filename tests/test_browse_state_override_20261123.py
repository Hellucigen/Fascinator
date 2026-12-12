# -*- coding: utf-8 -*-
"""回归（2026-11-23）：browse 状态写入被 beat 收尾旧副本整体覆盖。

根因：browse_beat/_forum_browse_run 内部用 _load_state() 另起副本写
recent_seeds/recent_titles/novelty_discount/last_ts，beat() 收尾
（activities.py ~:3154）又用开头那份旧 state 整体 _save_state → 写
盘全被冲掉 → 4h 种子排除失效 + 扫兴折扣永远停在 1.0 → 每拍重新搜
同一个"特斯拉百科"，空转。

关键：必须走完整 beat() 路径才能复现（只调 browse_beat 不触发收尾
覆盖）。零网络零 LLM：替换 web_search_fn 与 ACTIVITIES 假表。

运行: python tests/test_browse_state_override_20261123.py
"""
import os
import sys
import time
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
import logging
logging.disable(logging.WARNING)

import activities as AC                            # noqa: E402
import config as C                                 # noqa: E402

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    ok = bool(cond)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" +
          (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


class _KG:
    """去重检查要遍历 nodes；种子新鲜度要 get_node。"""
    def __init__(self, titles=()):
        import threading
        self._lock = threading.Lock()
        self.nodes = {}
        for i, t in enumerate(titles):
            n = types.SimpleNamespace(
                extra_attrs={"kind": "activity_browse", "text": t})
            self.nodes[f"Activity_activity_browse_{i}"] = n

    def get_node(self, nid):
        return None


def mk_ctx(titles=()):
    td = os.path.join(_r, "data", "_test_browse_override")
    os.makedirs(td, exist_ok=True)
    AC._STATE_PATH_OVERRIDE = os.path.join(td, "state.json")
    # 干净初态
    AC._save_state({})
    if not titles:
        titles = ["特斯拉（美国电动车及能源公司）_百度百科"]
    ctx = {
        "config": dict(C.DEFAULT_CONFIG),
        "kg": _KG(titles),
        "engine": None, "curiosity": None, "drive": None, "nlp": None,
        "busy": lambda: False, "has_gaps": False,
        "save_fn": lambda: None, "search_fn": None,
    }
    AC._WAKE.clear()
    with AC._events_lock:
        AC._recent_events.clear()
    AC._last_reeval_ts[0] = 0.0
    return ctx


def beat_with_browse(seed, results, ctx=None):
    """把 ACTIVITIES 换成只有 browse 的假表，注入网络结果，走完整 beat。
    ctx=None 新建（含清空状态）；传 ctx 则复用，用于验证跨拍累乘。"""
    orig_act = list(AC.ACTIVITIES)
    import living_loop as LL
    orig_search, orig_read = LL.web_search_fn, LL.read_page
    try:
        AC.ACTIVITIES[:] = [(
            "browse", lambda ctx: (True, ""),
            lambda ctx, st: 0.9, AC.browse_beat)]
        LL.web_search_fn = lambda: (lambda q, top_n=4: results)
        LL.read_page = lambda u, **k: {"ok": False, "text": ""}
        if ctx is None:
            # _browse_seed 依次探 curiosity/attention/memory：给个 attention 种子
            class _Eng:
                def get_topk(self, k=20):
                    return ([{"id": seed}], [])
            ctx = mk_ctx()
            ctx["engine"] = _Eng()
        # 预算账面不挡路
        os.environ["FAS_LIVING_DATA_DIR"] = os.path.dirname(
            AC._STATE_PATH_OVERRIDE)
        return AC.beat(ctx), AC._load_state()
    finally:
        AC.ACTIVITIES[:] = orig_act
        LL.web_search_fn, LL.read_page = orig_search, orig_read


TITLE = "特斯拉（美国电动车及能源公司）_百度百科"

# ── O1-O5：走完整 beat（同一 ctx 连拍），去重写入必须跨拍落盘并累乘 ──
# 图里预置了同名 activity_browse 节点 → 每拍都命中去重。
# 手工建一份持久 ctx 供连拍
class _Eng:
    def get_topk(self, k=20):
        return ([{"id": "汽车"}], [])
_CTX = mk_ctx()
_CTX["engine"] = _Eng()
_hits = []
for _ in range(2):
    _, _s = beat_with_browse(
        seed="汽车", results=[{"title": TITLE, "url": "https://fake/baidu"}],
        ctx=_CTX)
    _hits.append(_s.get("browse", {}))
b = _hits[-1]
check("O1 去重命中落盘 recent_titles（不再被收尾冲掉）",
      any(TITLE[:40] in str(x[0]) for x in b.get("recent_titles", [])),
      str(b.get("recent_titles")))
check("O2 去重写盘 last_ts 已刷新", float(b.get("last_ts") or 0) > 0,
      str(b.get("last_ts")))
check("O3 扫兴折扣真正落盘（<1.0，欲望才会降）",
      float(b.get("novelty_discount") or 1.0) < 1.0,
      str(b.get("novelty_discount")))
check("O4 消费过的种子落盘 recent_seeds（4h 排除凭据）",
      any("汽车" in str(x[0]) for x in b.get("recent_seeds", [])),
      str(b.get("recent_seeds")))
# O5：折扣落盘后 browse 欲望被压到阈值下 → 下一拍不再空转（修复的
# 终局目标）。旧代码折扣永远停在 1.0，每拍都满欲望去搜同一个标题。
# 连拍 3 次看磁盘折扣与"是否还选 browse"：折扣 ≤0.5 且最终停逛。
nd_series = []
still_browse = False
for _ in range(3):
    _res, _s = beat_with_browse(
        seed="汽车",
        results=[{"title": TITLE, "url": "https://fake/baidu"}],
        ctx=_CTX)
    nd_series.append(float(_s.get("browse", {}).get(
        "novelty_discount") or 1.0))
    still_browse = (_res.get("activity") == "browse")
check("O5 折扣累乘持续压低（最低 ≤0.5，旧 bug 恒为 1.0）",
      min(nd_series) <= 0.5 + 1e-9, str(nd_series))
check("O6 折扣生效后 browse 自然停逛（不再每拍空转搜旧货）",
      not still_browse, str(nd_series))

# 清理测试临时目录状态
AC._STATE_PATH_OVERRIDE = None

print("── 汇总 ──")
if FAIL:
    print(f"失败 {len(FAIL)}/{N[0]}: {FAIL}")
    sys.exit(1)
print(f"通过 {N[0]} 条，全部通过")
