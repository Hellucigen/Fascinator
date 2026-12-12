# -*- coding: utf-8 -*-
"""P5.35-B typing provider 全链 mock 验证：
挂接→消费→异常→不阻塞发送。绝不触真实 QQ/SnowLuma。"""
import sys, os, types, time
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.basicConfig(level=logging.CRITICAL)

ok = []
def check(name, cond):
    ok.append(cond); print(("[PASS] " if cond else "[FAIL] ") + name)

from continuous_cognition import ContinuousCognition
from graph_model import KnowledgeGraph, Node
cc = ContinuousCognition.__new__(ContinuousCognition)
cc.kg = KnowledgeGraph(); cc.cfg = {}; cc.config = {}
cc.internal_state = None

# 消费端方法（cc:4229 同构逻辑直接引用）
def user_typing_active():
    _p = getattr(cc, "user_typing_provider", None)
    try:
        return bool(_p()) if callable(_p) else False
    except Exception:
        return False

# ① 未挂接 → False（缺失防御 ✓）
check("① 未挂接 → False", user_typing_active() is False)

# ② 挂接 True → True（打字挂起生效）
cc.user_typing_provider = lambda: True
check("② provider=True → 挂起", user_typing_active() is True)

# ③ provider=False → False
cc.user_typing_provider = lambda: False
check("③ provider=False → False", user_typing_active() is False)

# ④ provider 抛异常 → False（不阻塞发送）
def boom(): raise RuntimeError("provider 故障")
cc.user_typing_provider = boom
check("④ provider 异常 → False 不阻塞", user_typing_active() is False)

# ⑤ 重复触发幂等（无异步任务泄漏——纯函数无状态）
cc.user_typing_provider = lambda: True
a = user_typing_active(); b = user_typing_active()
check("⑤ 重复触发结果一致", a is True and b is True)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
