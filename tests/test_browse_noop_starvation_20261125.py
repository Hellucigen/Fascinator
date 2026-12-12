"""2026-11-25 回归：上网路径被空转活动/重复种子堵死。

1) n2 生词本没新词时 appeal 必须为 0，不能恒定 0.5 抢走每一拍；
2) browse 的 topk 种子必须遵守 recent_seeds 近窗排除，不能连拍特斯拉。
"""
import os
import sys
import threading
import time

_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _root)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_root, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)

import activities as A
import projects as P

OK = []


def check(name, cond, detail=""):
    OK.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (" | " + detail if detail else ""))


# ── N1/N2：生词本空转不再占位 ──────────────────────────────────
_orig_harvest, _orig_loadnb = P._harvest_words, P._load_nb
try:
    P._load_nb = lambda ctx: []
    P._harvest_words = lambda ctx, known: []
    check("N1 没新词 → appeal=0", P._n2_appeal({}, {"n2": {}}) == 0.0)

    P._harvest_words = lambda ctx, known: [("単語", "他昨天说了「単語」")]
    check("N2 有新词 → appeal=0.5",
          P._n2_appeal({}, {"n2": {}}) == 0.5)
finally:
    P._harvest_words, P._load_nb = _orig_harvest, _orig_loadnb


# ── B1/B2：topk 种子遵守近窗排除 ───────────────────────────────
class _Curiosity:
    def get_curiosity_state(self, kg):
        return {"active": False}


class _Engine:
    def get_topk(self, k=20):
        return ([{"id": "特斯拉"}, {"id": "量子计算"}], None)


class _KG:
    _lock = threading.RLock()
    nodes = {}
    edges = []


ctx = {"curiosity": _Curiosity(), "engine": _Engine(),
       "kg": _KG(), "config": {}}

_orig_load_state = A._load_state
try:
    A._load_state = lambda: {"browse": {
        "recent_seeds": [["特斯拉", time.time()]]}}
    seed, origin = A._browse_seed(ctx)
    check("B1 topk 近窗种子被跳过", seed == "量子计算" and origin == "attention",
          "seed=%s origin=%s" % (seed, origin))

    A._load_state = lambda: {"browse": {}}
    seed2, _ = A._browse_seed(ctx)
    check("B2 无近窗记录时 topk 首位仍可用", seed2 == "特斯拉",
          "seed=%s" % seed2)
finally:
    A._load_state = _orig_load_state


# ── B3：扫兴折扣 3.4h 后已让 browse 越过门槛 ───────────────────
st = {"browse": {"novelty_discount": 0.25,
                 "novelty_discount_ts": time.time() - 3.4 * 3600}}
v = A._browse_appeal(ctx, st)
check("B3 折扣时间衰减后 appeal 越过门槛", v > A.THRESHOLD,
      "appeal=%.4f threshold=%.2f" % (v, A.THRESHOLD))

print("\n%d/%d passed" % (sum(OK), len(OK)))
sys.exit(0 if all(OK) else 1)
