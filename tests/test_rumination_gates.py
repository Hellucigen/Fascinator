# -*- coding: utf-8 -*-
"""反刍根修验收（2026-10-28：同念头换皮连发19条 / 历史残句元叙事污染）。
零真模型、零 LLM。运行：python tests/test_rumination_gates.py

钉住审计实录（21:49–22:25 主动发言）：
  · 语义复读：'…轻轻碰一下'/'杀戮尖塔随机抓确定性'/'怀念不需具体落点' 簇反复换皮；
  · 元叙事污染：21:57/22:00/22:22/22:25 四条主动发言内容就是"我刚才话没说完"；
  · 有价值延续必须放行：带新原料/新推论的延伸不得被去重误杀。
"""
import os
import sys
import time
import types
from collections import deque

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.path.join(_r, "FAS-Cognitive")
sys.path.insert(0, _cog)
import logging
logging.disable(logging.WARNING)

import numpy as np                                       # noqa: E402
from graph_model import KnowledgeGraph, Node             # noqa: E402
import continuous_cognition as CC                        # noqa: E402
from continuous_cognition import (ContinuousCognition as _CC,
                                  _is_unclosed_truncation)

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    ok = bool(cond)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" +
          (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


# 确定性假嵌入：同一 topic → 同向量（cos=1）；异 topic → 正交（cos=0）
_TOPIC_VEC = {
    "碰一下": [1.0, 0.0, 0.0],
    "换皮碰": [0.99, 0.01, 0.0],     # 同念头换措辞 → 几乎同向量
    "杀戮": [0.0, 1.0, 0.0],
    "全新话题": [0.0, 0.0, 1.0],
}


def _vec_for(text):
    for k, v in _TOPIC_VEC.items():
        if k in text:
            return np.array(v, dtype=np.float32)
    return np.array([0.0, 0.0, 1.0], dtype=np.float32)


class FakeProvider:
    def encode_single(self, t):
        return _vec_for(t)


class FakeEmb:
    provider = FakeProvider()


class FakeEvo:
    def note_node_updated(self, *a, **k):
        pass


def mkobj(kg=None):
    o = types.SimpleNamespace()
    o.cfg = {"spoken_ring_size": 12, "spoken_ring_window_s": 1800,
             "semantic_repeat_sim": 0.90, "semantic_repeat_max": 2}
    o.kg = kg or KnowledgeGraph()
    o.kg.save = lambda *a, **k: None
    o._emb_mgr = FakeEmb()
    o._spoken_ring = deque(maxlen=12)
    o.chat_log = None
    o._evo = FakeEvo()
    o.config = {}
    o._last_express_ts = 0.0
    for m in ("_embed_text", "_has_new_evidence", "_semantic_repeat_hit",
              "_node_born", "_spoken_ledger", "_recent_spoken",
              "_core_basis"):
        setattr(o, m, getattr(_CC, m).__get__(o))
    o._jaccard = _CC._jaccard                      # staticmethod 经类访问即裸函数
    return o


def ci(basis, status="ready", **extra):
    ea = {"type": "communication_intention", "status": status,
          "basis": list(basis), "reply_goal": "share"}
    ea.update(extra)
    return Node(id="CI_" + str(time.time_ns()), label="declarative-episodic",
                extra_attrs=ea)


# ── 甲·语义去重：换皮且无新证据 → 弃权；带新证据 → 放行 ──────────
o = mkobj()
kg = o.kg
# 先在环里放一条"碰一下"念头（模拟她刚说过）
o._spoken_ring.append({"ts": time.time(), "vec": _vec_for("碰一下").tolist(),
                       "core": {"旧料A"}, "goal": "share"})
# basis 全部是"分享过的旧料、且没在分享后更新" → 无新证据
old = Node(id="旧料A", label="declarative-semantic", extra_attrs={})
old.created = "2020/01/01 00:00:00"
old.extra_attrs["last_shared_ts"] = time.time()      # 已分享且不再生
kg.add_node(old)
c_rep = ci(["旧料A"])
hit = o._semantic_repeat_hit(c_rep, "换个说法说碰一下的感觉", time.time())
check("甲1 同念头换皮 + 无新证据 → 判反刍（返回相似度）",
      hit is not None and hit >= 0.9, hit)
# 带新触点（从未分享的 basis）→ 有证据，放行（不只看余弦）
fresh = Node(id="新料B", label="declarative-semantic", extra_attrs={})
fresh.created = "2026/10/28 22:00:00"
kg.add_node(fresh)
c_new = ci(["旧料A", "新料B"])
hit2 = o._semantic_repeat_hit(c_new, "碰一下 换皮碰", time.time())
check("甲2 语义同但有新原料 → 放行（不误杀有价值延续）",
      hit2 is None, hit2)
# 全新话题（引入一个从未分享的新核心概念）→ 有证据、正交向量 → 放行
newtop = Node(id="番茄炒蛋", label="declarative-semantic", extra_attrs={})
newtop.created = "2026/10/28 22:10:00"
kg.add_node(newtop)
c_diff = ci(["番茄炒蛋"])
hit3 = o._semantic_repeat_hit(c_diff, "全新话题 unrelated", time.time())
check("甲3 换新核心概念(新话题/有证据)→ 放行，core-basis不误伤无关念头", hit3 is None, hit3)
# 同一核心簇、无新料、只是硬换措辞 → core-basis 复发命中（表层词再不同也拦）
c_reword = ci(["旧料A"])
hit3b = o._semantic_repeat_hit(c_reword, "用完全不同的词讲旧料A那件事", time.time())
check("甲3b 同核心簇+无新证据，措辞再异也判反刍（补 cosine 测不出的换皮）",
      hit3b is not None, hit3b)
# provider 缺席 → _embed_text None → 放行（失败不误杀）
o_noemb = mkobj()
o_noemb._emb_mgr = None
check("甲4 嵌入不可用 → 降级放行（绝不误杀表达）",
      o_noemb._semantic_repeat_hit(ci(["x"]), "碰一下", time.time()) is None)

# ── 乙·残句读取过滤：主动残句不进回声材料；被动口语不误伤 ─────────
kg2 = KnowledgeGraph()
kg2.save = lambda *a, **k: None
now = time.time()
# 确凿悬垂尾（停在连接词"倒是"）——结构上一定没说完
kg2.add_node(Node(id="CI_trunc", label="declarative-episodic",
                  extra_attrs={"type": "communication_intention",
                               "status": "expressed",
                               "expressed_text": "刚才脑子里全是齿轮，现在倒是",
                               "expressed_at_ts": now, "expressed_at": "22:25"}))
kg2.add_node(Node(id="CI_ok", label="declarative-episodic",
                  extra_attrs={"type": "communication_intention",
                               "status": "expressed",
                               "expressed_text": "我现在看着你，挺好的呢",
                               "expressed_at_ts": now - 5, "expressed_at": "22:20"}))
o2 = mkobj(kg2)
led = [t for _ts, t in o2._spoken_ledger()]
check("乙1 确凿悬垂残句被排除出防复述账本（断元叙事污染链）",
      not any("现在倒是" in t for t in led), led)
check("乙2 正常主动收束句仍在账本（不误删）",
      any("看着你" in t for t in led), led)
# _is_unclosed_truncation 边界（保守判据：只拦结构确凿没说完）
check("乙3 确凿悬垂（逗号尾/连接词尾）→ True",
      _is_unclosed_truncation("外面下雨了，")
      and _is_unclosed_truncation("刚才脑子里全是齿轮，现在倒是"))
check("乙4 合法口语收束（看着你/软软的）→ False，刻意不误伤",
      not _is_unclosed_truncation("现在正看着你")
      and not _is_unclosed_truncation("那个说法怪怪的"))
check("乙5 模糊'的'结尾半句：保守判据不拦（如实边界，交给甲语义闸）",
      not _is_unclosed_truncation("刚才脑子里闪过一个挺没道理的"))

# ── 丙·送达才入环（note_delivery 语义；失败投递不污染）──────────
# 已在 note_delivery 成功分支锁外入环——用 _spoken_ring 直接验证计数增长即可，
# 并验证 note_spoken(text=被动) 也入环（丁的主动侧覆盖）
o3 = mkobj()
before = len(o3._spoken_ring)
o3.note_spoken = getattr(_CC, "note_spoken").__get__(o3)
o3.note_spoken(text="嗯，那种被轻轻碰一下的感觉确实挺奇妙的")
check("丁1 被动回复登记入环（覆盖主动复述被动）",
      len(o3._spoken_ring) == before + 1)
# 主动复述刚被动说过的话 → 无 basis 新证据 → 命中抑制
kg4 = o3.kg
shareold = Node(id="料X", label="declarative-semantic", extra_attrs={})
shareold.created = "2020/01/01 00:00:00"
shareold.extra_attrs["last_shared_ts"] = time.time()
kg4.add_node(shareold)
c_echo2 = ci(["料X"])
hit4 = o3._semantic_repeat_hit(c_echo2, "碰一下 换皮碰", time.time())
check("丁2 主动复述被动原话（全旧料）→ 判语义重复",
      hit4 is not None, hit4)

print("── 汇总 ──")
if FAIL:
    print(f"失败 {len(FAIL)}/{N[0]}: {FAIL}")
    sys.exit(1)
print(f"通过 {N[0]} 条，全部通过")
