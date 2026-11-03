# -*- coding: utf-8 -*-
"""入站去抖合并验收（2026-10-29"连发三条被回三遍"根修）。零网络。
运行: python tests/test_inbound_debounce.py
"""
import os
import sys
import time
from collections import deque

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))
import logging
logging.disable(logging.WARNING)
from conversation_channel import ChannelHub, KIND_USER, KIND_OTHER, KIND_SELF  # noqa: E402

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    ok = bool(cond)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" +
          (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


def hub(**cfg):
    c = {"channel_debounce_window_s": 6.0, "channel_debounce_max_merge": 6}
    c.update(cfg)
    h = ChannelHub(config=c)
    return h


def m(kind, sender, text, key):
    return {"channel": "qq", "sender": sender, "kind": kind, "text": text,
            "key": key, "ts": time.time()}


now = time.time()
# 1) 同发送者 3 连发（other 类，qq 人类消息就是 other）→ 并成一条
h = hub()
msgs = [m(KIND_OTHER, "892", "失之毫厘差之千里", "k1"),
        m(KIND_OTHER, "892", "不过也不能说这样不好", "k2"),
        m(KIND_OTHER, "892", "也很难说", "k3")]
h._queue = deque([(msgs[0], now), (msgs[1], now + 2), (msgs[2], now + 4)])
merged = h._merge_burst(msgs[0], now)
check("D1 同发送者窗口内 3 连发 → 并成一条回合",
      all(t["text"] in merged["text"] for t in msgs),
      repr(merged["text"]))
check("D2 后两条已从队列移除（不会再多回两次）",
      len(h._queue) == 0, len(h._queue))
check("D3 被并入的条登记进 _seen（防重复处理）",
      h._seen.count("k2") >= 1 and h._seen.count("k3") >= 1)

# 4) 不同发送者不并
h2 = hub()
h2._queue = deque([(m(KIND_OTHER, "777", "别人的话", "x2"), now + 1)])
r2 = h2._merge_burst(m(KIND_OTHER, "892", "我的", "x1"), now)
check("D4 不同 sender 不合并", r2["text"] == "我的" and len(h2._queue) == 1)

# 5) self（机器人自己回声）不并
h3 = hub()
h3._queue = deque([(m(KIND_SELF, "892", "回声", "s2"), now + 1)])
r3 = h3._merge_burst(m(KIND_SELF, "892", "回声", "s1"), now)
check("D5 self 消息不触发合并（避免吞自己的回声）",
      r3["text"] == "回声" and len(h3._queue) == 1)

# 6) 超窗不并（>6s）
h4 = hub()
h4._queue = deque([(m(KIND_OTHER, "892", "很久以后", "far"), now + 30)])
r4 = h4._merge_burst(m(KIND_OTHER, "892", "现在", "near"), now)
check("D6 到达超窗(30s>6s)不并",
      r4["text"] == "现在" and len(h4._queue) == 1)

# 7) 关闭开关：window=0 原样返回
h5 = hub(channel_debounce_window_s=0)
h5._queue = deque([(m(KIND_OTHER, "892", "第二条", "b"), now + 1)])
r5 = h5._merge_burst(m(KIND_OTHER, "892", "第一条", "a"), now)
check("D7 window=0 关闭后不合并（可回滚）",
      r5["text"] == "第一条" and len(h5._queue) == 1)

# 8) 只并 user 与 other，且封顶 max_merge（=额外并入的条数上限）
h6 = hub(channel_debounce_max_merge=2)
h6._queue = deque([(m(KIND_USER, "892", "2", "c2"), now + 1),
                   (m(KIND_USER, "892", "3", "c3"), now + 2),
                   (m(KIND_USER, "892", "4", "c4"), now + 3)])
r6 = h6._merge_burst(m(KIND_USER, "892", "1", "c1"), now)
check("D8 max_merge 封顶：额外并 2 条(1+2+3)，第 4 条留在队列",
      "2" in r6["text"] and "3" in r6["text"] and "4" not in r6["text"]
      and len(h6._queue) == 1)

# 接线：app L1 起手式去重存在
app = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
check("W1 被动 L1 起手式套话去重已接线", "起手式与最近回答" in app)

print("── 汇总 ──")
if FAIL:
    print(f"失败 {len(FAIL)}/{N[0]}: {FAIL}")
    sys.exit(1)
print(f"通过 {N[0]} 条，全部通过")
