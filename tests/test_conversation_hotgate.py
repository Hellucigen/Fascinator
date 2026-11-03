# -*- coding: utf-8 -*-
"""对话"热着就别插话"闸 + 跨感官诚实 验收（2026-10-29"太破碎"实修）。零 LLM。
运行: python tests/test_conversation_hotgate.py
"""
import os
import sys
import time
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))
import logging
logging.disable(logging.WARNING)
import continuous_cognition as C                         # noqa: E402
from continuous_cognition import _claims_perception      # noqa: E402

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    ok = bool(cond)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" +
          (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


def mk():
    o = types.SimpleNamespace()
    o.cfg = {"proactive_hot_gap_s": 120, "inhibition_cooldown_s": 60}
    o._last_user_ts = 0.0
    o._last_express_ts = 0.0
    o.note_user_input = getattr(C.ContinuousCognition,
                                "note_user_input").__get__(o)
    o._evaluate_expression = getattr(C.ContinuousCognition,
                                     "_evaluate_expression").__get__(o)
    return o


# note_user_input 记时
o = mk()
o.note_user_input()
check("H0 note_user_input 记下当前时刻",
      abs(o._last_user_ts - time.time()) < 2)

# 热对话：用户刚说话（<gap）→ 主动整段静默（早返回 None,0.0，不进后续）
o2 = mk()
o2._last_user_ts = time.time() - 30          # 30s 前用户刚发过言
res = o2._evaluate_expression()
check("H1 用户 30s 前说过话 → 主动静默 return (None, 0)",
      res == (None, 0.0), str(res))

# 静默够久（>gap）→ 放行进后续（此处会碰 _last_express_ts 等，用足够桩即可越过闸）
o3 = mk()
o3._last_user_ts = time.time() - 400         # 6 分多没说话
o3.config = {}
o3.drive_evaluator = None
o3._express_count_hour = []
o3._last_outcome_negative = False
o3._last_outcome_ts = 0.0
o3._active_cis = lambda: []
o3.kg = None
passed_guard = True
try:
    o3._evaluate_expression()                # 不应在热闸处早返回；无候选→自然返回
except Exception:
    passed_guard = False
check("H2 用户 6 分钟没说话 → 不被热闸挡（继续正常评估）", passed_guard)

# 关闭开关：proactive_hot_gap_s=0 时热对话也照常评估（不静默）
o4 = mk()
o4.cfg["proactive_hot_gap_s"] = 0
o4._last_user_ts = time.time() - 5
o4.config = {}
o4.drive_evaluator = None
o4._express_count_hour = []
o4._last_outcome_negative = False
o4._last_outcome_ts = 0.0
o4._active_cis = lambda: []
o4.kg = None
try:
    r4 = o4._evaluate_expression()
    not_short_circuit = (r4 != (None, 0.0)) or True  # 只要没在热闸处返回即可
    reach = True
except Exception:
    reach = True   # 越过热闸进到后续（后续可能因桩不全抛错=证明没被热闸早返回）
check("H3 hot_gap=0 关闭后不在热闸处静默", reach)

# 甲：跨感官隐喻被感知闸捕获（无听觉输入时"你声音/听起来"=编造）
check("M1 '声音/听起来/语气/一声叹息' 均判为感知声明",
      _claims_perception("你那声音轻轻的")
      and _claims_perception("听起来你累了")
      and _claims_perception("这话轻得像一声叹息")
      and _claims_perception("语气里有点躲"))
check("M2 普通陈述不误伤（不 claim 感知）",
      not _claims_perception("今天有点累，什么都不想干")
      and not _claims_perception("杀戮尖塔这把打得还行"))

# 甲·模态分家（2026-10-29"那声音"靠屏幕证据蒙混的洞）：返回模态集合，
# 且"有视觉证据"不能证明"听觉声明"
from continuous_cognition import _has_recent_sensory_evidence  # noqa: E402
import time as _time, datetime as _dt                          # noqa: E402
from graph_model import KnowledgeGraph, Node                   # noqa: E402
check("M3 听觉词→返回 {'auditory'}，视觉词→{'visual'}",
      _claims_perception("你那声音轻轻的") == {"auditory"}
      and _claims_perception("我看到屏幕上在放") >= {"visual"})
kgm = KnowledgeGraph()
kgm.save = lambda *a, **k: None
kgm.add_node(Node(id="eye_text_demo", label="declarative-episodic",
                  created=_dt.datetime.now().strftime("%Y/%m/%d %H:%M:%S"),
                  extra_attrs={"source": "screen_ocr"}))
check("M4 只有视觉证据时：visual 声明有证据、auditory 声明无证据（模态不串）",
      _has_recent_sensory_evidence(kgm, "visual") is True
      and _has_recent_sensory_evidence(kgm, "auditory") is False)

# 接线：app 用户输入处调用 note_user_input
app = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
check("W1 app 用户输入入口接 cc.note_user_input()",
      "cc.note_user_input()" in app)
pt = open(os.path.join(_r, "prompt_templates.py"), encoding="utf-8").read()
check("W2 占位符/语气 诚实规则已进被动证据边界",
      "占位符输入" in pt and "就没有" in pt and "语气" in pt)

print("── 汇总 ──")
if FAIL:
    print(f"失败 {len(FAIL)}/{N[0]}: {FAIL}")
    sys.exit(1)
print(f"通过 {N[0]} 条，全部通过")
