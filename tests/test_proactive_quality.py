# test_proactive_quality.py — 主动表达反刍/自我点评/虚构履历 验收（2026-10-29）
# 零真模型、零 LLM（复用 test_rumination_gates 的离线 harness 模式）。
# 钉住实锤：21:21→22:32 五条主动全是同一自我纠正换皮——根因=每个反思节拍造新
# 思考_ 节点，恰好骗过 _has_new_evidence 的"诞生晚于上次分享→新料"逃逸。
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_proactive_quality.py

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

import numpy as np                                       # noqa: E402
from graph_model import KnowledgeGraph, Node             # noqa: E402
import continuous_cognition as CC                        # noqa: E402
from continuous_cognition import ContinuousCognition as _CC  # noqa: E402
import prompt_templates as pt                            # noqa: E402

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


class FakeEmb:
    class provider:
        @staticmethod
        def encode_single(t):
            return np.array([0.0, 0.0, 1.0], dtype=np.float32)  # 与环内正交


class FakeEvo:
    def note_node_updated(self, *a, **k):
        pass


class FakeChatLog:
    def __init__(self, rows):
        self._rows = rows

    def recent(self, n=12):
        return self._rows[:n]


def mkobj(chat_log=None, dedup_win=7200):
    o = types.SimpleNamespace()
    o.cfg = {"spoken_ring_size": 12, "spoken_ring_window_s": 3600,
             "semantic_repeat_sim": 0.90, "semantic_repeat_max": 2,
             "semantic_corebasis_sim": 0.6, "self_spoken_quiet_s": 1800}
    o.config = {"expression_dedup_window_s": dedup_win}
    o.kg = KnowledgeGraph()
    o.kg.save = lambda *a, **k: None
    o._emb_mgr = FakeEmb()
    o._spoken_ring = deque(maxlen=12)
    o.chat_log = chat_log
    o._evo = FakeEvo()
    o._last_express_ts = 0.0
    for m in ("_embed_text", "_has_new_evidence", "_semantic_repeat_hit",
              "_node_born", "_spoken_ledger", "_recent_spoken",
              "_core_basis", "_said_recent"):
        setattr(o, m, getattr(_CC, m).__get__(o))
    o._jaccard = _CC._jaccard
    return o


def node(nid, ntype, created, **extra):
    n = Node(id=nid, label="declarative-semantic",
             extra_attrs={"type": ntype, **extra})
    n.created = created
    return n


NOW = time.time()


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts))


def ci(basis, **extra):
    ea = {"type": "communication_intention", "status": "ready",
          "basis": list(basis), "reply_goal": "share"}
    ea.update(extra)
    return Node(id="CI_t" + str(time.time_ns()),
                label="declarative-episodic", extra_attrs=ea)


# ── ① 反刍逃逸关闭：新 思考_ 节点不再是"新料" ──────────────────
o = mkobj()
kg = o.kg
utt_old = node("话语_旧", "utterance_event", "2026/10/29 10:00:00",
               text="我没说啊", last_shared_ts=NOW - 3600)
kg.add_node(utt_old)
think_new = node("思考_新", "thought", iso(NOW - 60))   # 刚冒出来的反思
kg.add_node(think_new)
o._spoken_ring.append({"ts": NOW - 120, "vec": [1.0, 0.0, 0.0],
                       "core": {"话语_旧"}, "goal": "share"})
c_rum = ci(["思考_新", "话语_旧"])
check("①a 新思考节点不算新原料（逃逸关闭）",
      o._has_new_evidence(c_rum, NOW) is False)
hit = o._semantic_repeat_hit(c_rum, "同一件事的换皮自我纠正", NOW)
check("①b 同一核心簇换皮重讲 → 判反刍（core-basis 命中）",
      hit is not None, hit)

# ①c 真新事件（非痕迹、未分享）→ 仍放行
ev_new = node("事件_新", "event", iso(NOW - 30))
kg.add_node(ev_new)
c_new = ci(["思考_新", "话语_旧", "事件_新"])
check("①c 带真新料（新事件）→ 放行不误杀",
      o._has_new_evidence(c_new, NOW) is True
      and o._semantic_repeat_hit(c_new, "接着新事件说", NOW) is None)

# ①d 念头全建立在用户话语上 → 不可说
# （2026-11-18 复读实修语义：_has_new_evidence 过滤 话语_/回答记录
# basis——"不是她经历过的事，没有新料"防复读用户的话；真新料由
# ①c 的事件/概念节点承载，另测。）
utt_new = node("话语_新2", "utterance_event", iso(NOW - 40),
               text="刚下的新服")
kg.add_node(utt_new)
c_u = ci(["话语_新2"])
check("①d 念头全建立在用户话语上 → 不可说（防复读语义）",
      o._has_new_evidence(c_u, NOW) is False)

# ── ② 自我点评燃料切断：刚出口的主动话不进「最近已说出口」材料 ──
rows = [
    {"time": iso(NOW - 300), "system_response": "我刚在想，那句像隐喻的话",
     "proactive": True},
    {"time": iso(NOW - 300), "system_response": "刚才那个答你的版本我记得",
     "proactive": False},
]
o2 = mkobj(chat_log=FakeChatLog(rows))
kg2 = o2.kg
ci_fresh = node("CI_fresh", "communication_intention", iso(NOW - 200),
                status="expressed", expressed_text="刚主动说的那句",
                expressed_at_ts=NOW - 200, expressed_at=iso(NOW - 200),
                reply_goal="share")
ci_old = node("CI_old", "communication_intention", iso(NOW - 3600),
              status="expressed", expressed_text="一小时前主动说的那句",
              expressed_at_ts=NOW - 3600, expressed_at=iso(NOW - 3600),
              reply_goal="share")
kg2.add_node(ci_fresh)
kg2.add_node(ci_old)
said = o2._said_recent(k=6)
texts = " || ".join(t for t, _ts in said)
check("②a 5分钟前的主动话不进材料", "我刚在想" not in texts, texts)
check("②b 5分钟前的主动CI不进材料", "刚主动说的那句" not in texts, texts)
check("②c 1小时前的主动话仍进材料（连续性保留）",
      "一小时前主动说的那句" in texts, texts)
check("②d 被动回复照常进材料（回声防御不削弱）",
      "刚才那个答你的版本" in texts, texts)

# ── ③ 模板：共享语风块同源、经历接地、回答尾巴保留 ──────────────
check("③a 共享就事论事块同时进回答与主动模板",
      pt._PLAIN_TALK_RULES in pt.ANSWER_GENERATE
      and pt._PLAIN_TALK_RULES in pt.PROACTIVE_EXPRESS)
check("③b 经历接地进主动模板（虚构履历禁止）",
      "亲身经历只有材料里出现过的才存在" in pt.PROACTIVE_EXPRESS)
check("③c 回答路径专属尾巴保留（不重复维护通用部分）",
      "不改变你说话的直白程度" in pt.ANSWER_GENERATE
      and "【A·就事论事模式】" not in pt.ANSWER_GENERATE)
check("③d 主动模板不再保留旧的开场示范措辞", "我刚意识到" not in pt.PROACTIVE_EXPRESS)

# ── ④ 拦截先于落账（顺序 smoke：反刍命中时 _express 在 record 前返回）──
src = CC.ContinuousCognition._express.__code__.co_firstlineno
import inspect
_src = inspect.getsource(CC.ContinuousCognition._express)
check("④ _semantic_repeat_hit 闸位于 chat_log.record 之前（命中即不落账）",
      0 <= _src.index("_semantic_repeat_hit") < _src.index("chat_log.record"))

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
