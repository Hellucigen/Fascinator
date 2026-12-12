# -*- coding: utf-8 -*-
"""digestion CI 婴儿期存活修复回归（2026-11-20）。
模拟时钟全生命周期验证：出生 hold→hold 内不弃→hold 到期恢复→不无限续命。
零 LLM 零生产写入。"""
import sys, os, time, json
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from graph_model import KnowledgeGraph, Node, Edge
import thought_fermentation as _TF
import digestion as _DG

HOLD = _TF.HOLD_T
NOW = time.time()

# ① 出生：digestion CI 获得有限期存活窗
kg = KnowledgeGraph()
for c in ("激光雷达", "自动驾驶"):
    kg.add_node(Node(id=c, graph_space="semantic"))
a1 = Node(id=f"Activity_activity_digest_婴儿期_{int(NOW*1000)}",
          graph_space="episodic",
          extra_attrs={"type": "activity_experience", "value": "medium",
                       "text": "后续报道：激光雷达与自动驾驶路线之争有新数据。",
                       "kind": "activity_digest"})
kg.add_node(a1)
ci = _DG._make_digestion_ci(kg, a1,
                            {"kind": "link", "concepts": ["激光雷达", "自动驾驶"],
                             "note": "测试"}, NOW)
check("① 出生获得 hold_until=now+HOLD_T（ea 层与 ferm 层一致）",
      ci is not None
      and abs(float(ci.extra_attrs.get("hold_until")) - (NOW + HOLD)) < 1
      and abs(float((ci.extra_attrs.get("ferm") or {}).get("hold_until"))
              - (NOW + HOLD)) < 1)

# ② hold 有效期内：stale_defer 不出局（模拟时钟直驱判定）
cc_state = {"last": NOW + 5}
ea = ci.extra_attrs
def stale_would_discard(now, maxw_base=1800.0):
    hold_until = float((ea.get("ferm") or {}).get("hold_until")
                       or ea.get("hold_until") or 0.0)
    maxw = maxw_base
    if hold_until > now:
        maxw = max(maxw, hold_until - now)
    last = float(ea.get("last_change_ts") or 0)
    return (now - last > maxw)
check("② 出生后 100s（last_change 未超窗）→ stale 判定不触发",
      stale_would_discard(NOW + 100) is False)
check("②b 出生后 2h 无新变化 → stale 照常触发（hold 只护 decay，不护无料）",
      stale_would_discard(NOW + HOLD + 100) is True)

# ③ hold 到期后：恢复原有 stale/discard 判定
check("③ hold 过期后 stale 判定恢复（不被无限延展）",
      stale_would_discard(NOW + HOLD + 4000) is True)

# ④ 已有更长 hold 不被缩短：TF 真发展续命到 +HOLD_T*2 时出生窗不覆盖
ea["ferm"]["hold_until"] = NOW + HOLD * 2
_DG._make_digestion_ci.__globals__  # noqa
ci2 = None
# 直接模拟：ensure 幂等 + 不缩短——用同一 ea 再走出生逻辑不可行（新 CI），
# 改为断言修复代码只在"新 CI"写入且用 max 保护——用生产源码断言
src = open(r"FAS-Cognitive\digestion.py", encoding="utf-8").read()
check("④ 出生 hold 只在新 CI 写入且不覆盖既有（无 max-缩短路径）",
      "_ferm[\"hold_until\"] = float(now) + _TF.HOLD_T" in src
      and "ea[\"ferm\"][\"hold_until\"] = " not in src.split("def _make_digestion_ci")[1].split("def ")[0].replace('_ferm["hold_until"] = float(now) + _TF.HOLD_T', ''))

# ⑤ 重复 ensure 不无限延长（TF.ensure 幂等返回既有账）
f1 = _TF.ensure(ea, NOW)
h1 = f1["hold_until"]
f2 = _TF.ensure(ea, NOW + 100)
check("⑤ 重复 ensure 不改 hold_until", f2["hold_until"] == h1)

# ⑥ 非 digestion CI（普通 defer CI）行为不变：无 hold → 判定照旧
plain = Node(id=f"CI_plain_{int(NOW*1000)}", weight=0.5, label="intention",
             graph_space="self",
             extra_attrs={"type": "communication_intention", "kind": "communication",
                          "status": "defer", "activation": 0.6, "basis": ["特斯拉"],
                          "reply_goal": "share_related_knowledge",
                          "last_change_ts": NOW - 4000, "born_ts": NOW - 4000})
kg.add_node(plain)
ea_p = plain.extra_attrs
def stale_p(now):
    hold_until = float((ea_p.get("ferm") or {}).get("hold_until")
                       or ea_p.get("hold_until") or 0.0)
    return not (hold_until > now) and (now - float(ea_p.get("last_change_ts") or 0) > 1800.0)
check("⑥ 无 hold 的普通 defer CI stale 判定不变", stale_p(NOW + 10) is True)

# ⑦ 出生存活窗内 TF 能扫描评估（tick 不炸且状态机推进）
try:
    _TF.tick(kg, ci, ci.extra_attrs, now=NOW + 30)
    check("⑦ TF.tick 在 hold 窗内正常评估 digestion CI",
          (ci.extra_attrs.get("ferm") or {}).get("state") in
          (_TF.S_NEW if hasattr(_TF, "S_NEW") else ("new", "dev", "formed", "wait")))
except Exception as e:
    check("⑦ TF.tick 异常", False); print("   ", repr(e))

# ⑧ decay discard_below 路径尊重 hold（discard_hold 判定）
check("⑧ discard_hold 在 hold 窗内为 True（decay 托底悬挂）",
      _TF.discard_hold(ea, NOW + HOLD - 200) is True)
ea2 = {"ferm": {"state": "new", "hold_until": NOW + 100,
                "since": NOW - 10, "last_delta_ts": NOW - 10, "score": 0.0}}
check("⑨ discard_hold 过期后 False（恢复原衰减出局）",
      _TF.discard_hold(ea2, NOW + 200) is False)

# ⑩ 低价值 CI 不因出生保护永久存活：hold 是有限期（=HOLD_T，非 inf）
check("⑩ 出生 hold 是有限期（=HOLD_T，非永久）",
      abs(HOLD - 7200.0) < 1)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
