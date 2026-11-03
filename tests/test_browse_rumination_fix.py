# -*- coding: utf-8 -*-
"""browse 反刍根修验收（2026-10-29 特斯拉实锤）。零 LLM、零网络。
运行: python tests/test_browse_rumination_fix.py
钉住：①再搜一遍造的新 browse 节点不再单独充当"新证据"骗过反刍闸（B）；
②真·新事件/概念仍可解锁（不误伤）；③联网 browse 同标题近窗去重（A，源码接线）。
"""
import os
import sys
import time
import types
from collections import deque

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))
import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node      # noqa: E402
from continuous_cognition import ContinuousCognition as _CC  # noqa: E402

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    ok = bool(cond)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" +
          (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


def mkobj(kg):
    o = types.SimpleNamespace()
    o.cfg = {"semantic_repeat_sim": 0.86, "semantic_corebasis_sim": 0.6,
             "spoken_ring_window_s": 1800}
    o.kg = kg
    o._emb_mgr = None
    o._spoken_ring = deque(maxlen=12)
    for m in ("_has_new_evidence", "_node_born", "_core_basis",
              "_jaccard", "_semantic_repeat_hit", "_embed_text"):
        setattr(o, m, getattr(_CC, m).__get__(o))
    o._jaccard = _CC._jaccard
    return o


def node(nid, kind=None, born=None, shared=None):
    ea = {"type": "activity_experience" if kind else "concept",
          "text": "x"}
    if kind:
        ea["kind"] = kind
    n = Node(id=nid, label="declarative-episodic" if kind
             else "declarative-semantic", extra_attrs=ea)
    if born:
        n.created = born
    if shared is not None:
        n.extra_attrs["last_shared_ts"] = shared
    return n


now = time.time()
old = time.strftime("%Y/%m/%d %H:%M:%S", time.localtime(now - 7200))
fresh_browse = time.strftime("%Y/%m/%d %H:%M:%S", time.localtime(now - 5))

# B1：唯一"新料"是一个刚 born 的 browse 节点 → 不算新证据（不该骗过逃逸阀）
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
kg.add_node(node("旧概念", shared=now - 60, born=old))
kg.add_node(node("Activity_activity_browse_特斯拉_x",
                 kind="activity_browse", born=fresh_browse))
o = mkobj(kg)
ci_b = types.SimpleNamespace(extra_attrs={
    "basis": ["旧概念", "Activity_activity_browse_特斯拉_x"]})
check("B1 仅新 browse 节点 → 不构成新证据（堵死'再搜一遍骗过反刍闸'）",
      o._has_new_evidence(ci_b, now) is False)

# B2：存在真·新非-browse 概念（从未分享）→ 仍算新证据（不误伤真发现）
kg2 = KnowledgeGraph()
kg2.save = lambda *a, **k: None
kg2.add_node(node("全新概念Y", shared=0.0))        # 从未分享
o2 = mkobj(kg2)
check("B2 全新概念节点仍解锁（真发现不误杀）",
      o2._has_new_evidence(types.SimpleNamespace(
          extra_attrs={"basis": ["全新概念Y"]}), now) is True)

# B3：只有 browse 且无其它料 → 判无新证据 → 交给语义相似度定夺（不误放）
kg3 = KnowledgeGraph()
kg3.save = lambda *a, **k: None
kg3.add_node(node("Activity_activity_browse_特斯拉_y",
                  kind="activity_browse", born=fresh_browse))
o3 = mkobj(kg3)
check("B3 纯 browse basis 不解锁",
      o3._has_new_evidence(types.SimpleNamespace(
          extra_attrs={"basis": ["Activity_activity_browse_特斯拉_y"]}), now)
      is False)

# A：联网 browse 路径已接同标题去重（源码接线断言，与论坛 766 同一机制）
src = open(os.path.join(_r, "activities.py"), encoding="utf-8").read()
seg = src[src.index("def browse_beat"):src.index("def _browse_deep_adapter")]
check("A1 联网 browse 有同 activity_browse 标题去重",
      "activity_browse" in seg and "novelty_discount" in seg
      and "deduped" in seg)
check("A2 去重命中不再 read_page/不再造节点（先 return）",
      seg.index("deduped") < seg.index("page = read_page"))

print("── 汇总 ──")
if FAIL:
    print(f"失败 {len(FAIL)}/{N[0]}: {FAIL}")
    sys.exit(1)
print(f"通过 {N[0]} 条，全部通过")
