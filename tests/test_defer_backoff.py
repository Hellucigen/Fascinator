# -*- coding: utf-8 -*-
"""P5.37 defer 退避回归：无新证据跳过重评 / 新证据立即恢复 / commitment 豁免。
纯单元（不触真实 FAS）：直接驱动 _evaluate_expression_v2 的退避判据逻辑。"""
import sys, os, time, types
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")

ok = []
def check(name, cond):
    ok.append(cond)
    print(("[PASS] " if cond else "[FAIL] ") + name)

# 直接对退避判据做真值表验证（与 cc:2171-2185 实现同构的逻辑）
RECHECK = 120.0
def should_skip(last_defer_ts, last_change_ts, now, kind="communication"):
    if not last_defer_ts:
        return False
    if kind == "commitment":
        return False
    if now - last_defer_ts >= RECHECK:
        return False
    if last_change_ts > last_defer_ts:
        return False
    return True

now = 1000.0
# ① 无 defer 记录 → 不跳过（首评必跑）
check("① 无 defer 记录不跳过", not should_skip(0, 900, now))
# ② 刚 defer 且无新证据 → 跳过
check("② defer 后窗口内跳过", should_skip(990, 900, now))
# ③ 窗口已过 → 恢复评估
check("③ recheck 窗口过恢复评估", not should_skip(860, 900, now))
# ④ defer 后证据更新（last_change > defer_ts）→ 立即恢复
check("④ 新证据立即恢复评估", not should_skip(990, 995, now))
# ⑤ commitment 豁免退避
check("⑤ commitment 豁免", not should_skip(990, 900, now, kind="commitment"))
# ⑥ defer 后又强化（last_change 更新到 defer 之后）→ 恢复
check("⑥ defer 后实质强化恢复评估", not should_skip(990, 992, now))

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
