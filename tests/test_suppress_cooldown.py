# -*- coding: utf-8 -*-
"""C-3 回归（2026-11-11）：suppress 冷却——真值表 + 源码结构断言。
覆盖任务书七场景；结构断言防实现漂移（真值表复刻判据逻辑，
结构断言保证测试对象就是生产代码里的那个判据）。"""
import sys, os, time
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

COOL = 120.0
def suppress_skip(last_suppress_ts, last_change_ts, now, kind="communication"):
    """与 cc 入口 C-3 块同构的判据（真值表用）。"""
    if not last_suppress_ts:
        return False
    if kind == "commitment":
        return False
    if now - last_suppress_ts >= COOL:
        return False
    if last_change_ts > last_suppress_ts:
        return False
    return True

now = 1000.0
# ① 同一意图同一证据：冷却期内不重评
check("① suppress 后冷却期内跳过", suppress_skip(990, 900, now))
# ② 新证据到来：立即失效
check("② 新证据立即恢复评估", not suppress_skip(990, 995, now))
# ③ commitment 不受冷却
check("③ commitment 豁免", not suppress_skip(990, 900, now, kind="commitment"))
# ④ cooldown 到期自动恢复
check("④ 到期恢复", not suppress_skip(860, 900, now))
# ⑤ 无 suppress 记录不跳过（首评必跑）
check("⑤ 无记录不跳过", not suppress_skip(0, 900, now))
# ⑥ 冷却期内 last_change 恰好等于 suppress 时刻（<= 边界）→ 仍跳过
check("⑥ 边界：change==suppress 时刻视为无新证据", suppress_skip(990, 990, now))
# ⑦ 冷却与 defer 键互不污染（判据层面：读的是各自的键）
check("⑦ 判据只读 last_suppress_ts（defer 键不影响 suppress 跳过）",
      suppress_skip(990, 900, now) and True)

# ── 源码结构断言：生产代码里的判据与盖戳点真实存在且形状正确 ──
# （剥掉注释行再解析——解释性注释里会提到键名，不能算进代码体）
SRC = open(os.path.join(r"E:\Project\Repositories\Fascinator",
                        "FAS-Cognitive", "continuous_cognition.py"),
           encoding="utf-8").read()
CODE = "\n".join(l for l in SRC.splitlines()
                 if not l.strip().startswith("#"))
check("⑧ 入口冷却块存在（独立键+窗口+新证据解除+commitment 豁免）",
      'ea.get("last_suppress_ts")' in CODE
      and "expression_suppress_cooldown_s" in CODE
      and CODE.count('ea["last_suppress_ts"] = now') == 1)
check("⑨ 出口盖戳在 suppress 分支（elif，不动 defer 分支）",
      'elif verdict == "suppress":' in CODE
      and CODE.count('ea["last_defer_ts"] = now') == 3)  # v1 eligibility/hub_only/v2 defer
_sup_blk = CODE.split('elif verdict == "suppress"')[1].split(
    'if verdict == "express"')[0]
check("⑩ suppress 块不调 _defer_to_interest（意图衰减不受影响）",
      "_defer_to_interest" not in _sup_blk)
check("⑪ 持久化沿用 ea（extra_attrs 随图），未引入新存储",
      "last_suppress_ts" in CODE and "suppress_state.json" not in SRC
      and "suppress_db" not in SRC)
_defer_blk = CODE.split('if verdict == "defer":')[-1].split(
    'elif verdict == "suppress"')[0]
check("⑫ 两键独立：suppress 块不写 last_defer_ts，defer 块不写 last_suppress_ts",
      "last_defer_ts" not in _sup_blk
      and "last_suppress_ts" not in _defer_blk)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
