# -*- coding: utf-8 -*-
"""2026-11-24 因果反转修复回归：
用户："不应该越玩越无聊吗，玩得多又不代表越喜欢；别让游戏卡着不动，不玩就关了"。

钉死三件事：
  ① 欲望主引擎=念头水位，玩的胜负不再喂偏好边（玩得多≠更喜欢）；
  ② 当日玩得越多越不想玩（边际递减、隔天回血），当面请求除外；
  ③ 她自己开的局推进失败/断链（unknown）也收桌，不让游戏卡在菜单。
"""
import os
import sys
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
import logging                                  # noqa: E402
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node    # noqa: E402
import activities as A                          # noqa: E402
import self_graph as SG                         # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("[PASS] " if cond else "[FAIL] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def mk_world(lvl, pref=0.2, played=0, acted=3, req=0, last=None):
    kg = KnowledgeGraph()
    kg.add_node(Node(id="杀戮尖塔", weight=0.5, label="declarative-semantic",
                     extra_attrs={"type": "concept",
                                  "interest": {"level": lvl,
                                               "acted_count": acted}}))
    if pref is not None:
        SG.set_preference(kg, "杀戮尖塔", weight=pref)
    st = {"sts2": {"plays_today": played, "day": time.strftime("%Y%m%d"),
                   "request_ts": req,
                   "last_ts": last if last is not None else time.time() - 3 * 3600}}
    return {"kg": kg, "config": {}}, st


# ── ① 玩得多≠更喜欢：高偏好边不足以驱动欲望，凉透的念头才说了算 ──────────
ctx, st = mk_world(lvl=0.03, pref=1.136, played=10, acted=6)
a = A._sts2_appeal(ctx, st)
check("C1 旧病根(偏好边1.136+念头凉透)不再自己想玩", a < A.THRESHOLD,
      f"appeal={a:.3f}")

# ── ② 当日餍足：同样的念头，玩得越多越不想玩 ──────────────────────────
_, st0 = mk_world(lvl=0.7, pref=0.2, played=0)
_, st2 = mk_world(lvl=0.7, pref=0.2, played=2)
_, st6 = mk_world(lvl=0.7, pref=0.2, played=6)
a0 = A._sts2_appeal(mk_world(0.7, 0.2, 0)[0], st0)
a2 = A._sts2_appeal(mk_world(0.7, 0.2, 2)[0], st2)
a6 = A._sts2_appeal(mk_world(0.7, 0.2, 6)[0], st6)
check("C2 同等念水下玩得越多欲望越低", a0 > a2 > a6,
      f"0局={a0:.3f} 2局={a2:.3f} 6局={a6:.3f}")

# 隔天回血：day 是昨天 → plays 归零 → 欲望回到未饱腹水平
_, st_yest = mk_world(lvl=0.7, pref=0.2, played=6)
st_yest["sts2"]["day"] = time.strftime("%Y%m%d", time.localtime(time.time() - 86400))
a_yest = A._sts2_appeal(mk_world(0.7, 0.2, 6)[0], st_yest)
check("C3 隔天归零回血（昨天6局≠今天6局）", abs(a_yest - a0) < 1e-6,
      f"昨天6局={a_yest:.3f} 今天0局={a0:.3f}")

# 当面请求不受餍足压制
_, st_req = mk_world(lvl=0.03, pref=1.136, played=10, req=time.time())
a_req = A._sts2_appeal(mk_world(0.03, 1.136, 10)[0], st_req)
check("C4 用户当面喊玩：餍足不压外源请求", a_req > 0.9, f"appeal={a_req:.3f}")

# ── ③ 推进失败/断链也收桌 ────────────────────────────────────────────
now = time.time()
she = {"self_opened_ts": now - 300, "user_owns_ts": 0}
check("C5 推进失败(unknown/stuck)→关", A._sts2_should_close_after_run(
    {"result": "unknown", "exit": "stuck", "floor": None}, she) is True)
check("C6 断链(unknown无exit)→关", A._sts2_should_close_after_run(
    {"result": "unknown", "floor": 13}, she) is True)
check("C7 预算尽(aborted/budget)→半局保留不关", A._sts2_should_close_after_run(
    {"result": "aborted", "exit": "budget", "floor": 13}, she) is False)
check("C8 让位(yielded)→不关", A._sts2_should_close_after_run(
    {"result": "yielded"}, she) is False)
user_owned = {"self_opened_ts": now - 300, "user_owns_ts": now - 100}
check("C9 用户开的局→不关", A._sts2_should_close_after_run(
    {"result": "unknown", "exit": "stuck"}, user_owned) is False)
check("C10 关游戏冷却窗→不重复关", A._sts2_should_close_after_run(
    {"result": "unknown", "exit": "stuck"}, dict(she, last_quit_ts=now - 10)) is False)

print("\n失败:", FAILS if FAILS else "无")
sys.exit(1 if FAILS else 0)
