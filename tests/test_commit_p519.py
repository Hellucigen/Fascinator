# test_commit_p519.py — P5.19 min0-min3 断言真实性修复回归
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p519.py
import os
import sys
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node
import continuous_cognition as CC
from continuous_cognition import (_claims_perception,
                                  _has_recent_sensory_evidence)

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:150]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


# ── min0：多义感知词仅在多义词上有第一人称限定，强词与能力不退化 ──
check("M0-1 '它只是路过'（隐喻）不再算视觉声称",
      "visual" not in _claims_perception("现在又安静了，它只是路过"))
check("M0-2 第一人称'我路过那条街'仍算声称（能力不退化）",
      "visual" in _claims_perception("我路过那条街的时候"))
check("M0-3 单义强词不依赖人称：'屏幕里放的东西我看到了'",
      "visual" in _claims_perception("屏幕里放的东西我看到了"))
check("M0-4 '似乎就在眼前'（惯用语 observer）仍算声称",
      "visual" in _claims_perception("那画面似乎就在眼前"))
check("M0-5 '站在旁边'多义化+第一人称限定",
      "visual" not in _claims_perception("时间像站在旁边看着的人")
      and "visual" in _claims_perception("我就站在旁边"))
check("M0-6 听觉强词不受影响", "auditory" in _claims_perception("我听到了敲门声"))

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
