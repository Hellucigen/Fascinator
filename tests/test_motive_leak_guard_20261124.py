# -*- coding: utf-8 -*-
"""2026-11-24 13:28 思考泄露回归：内部动机原文被逐字发成气泡。

实锤：prompt 的【这次想开口的缘由】写着"我碰上了点东西，想分享给他"，
模型照抄输出。三层修复：
  1) _GOAL_NAT 改成不可照抄的内部选材方向；
  2) 出口 motive_leak_hit 硬闸，命中后去掉动机块重试一次；
  3) 重试仍照抄 → 弃权（累计 3 次废弃 CI）。

脚本式运行：python tests/test_motive_leak_guard_20261124.py
"""
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "FAS-Cognitive"))

import continuous_cognition as CC
from graph_model import KnowledgeGraph, Node

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    st = "PASS" if cond else "FAIL"
    print(f"[{st}] {name}" + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


PHRASES = CC.motive_texts(
    types.SimpleNamespace(extra_attrs={"reply_goal":
                                       "share_related_knowledge"}),
    CC.ContinuousCognition._GOAL_NAT,
    CC.ContinuousCognition._GOAL_NAT_FALLBACK)

# ── L1-L5 出口照抄检测 ────────────────────────────────────────
check("L1 旧动机原文照抄 → 命中",
      CC.motive_leak_hit("我碰上了点东西，想分享给他。", PHRASES))
check("L1b 代词变体（他→你）仍命中",
      CC.motive_leak_hit("我碰上了点东西，想分享给你。", PHRASES))
check("L2 新方向短语照抄 → 命中",
      CC.motive_leak_hit("分享刚接触到的材料。", PHRASES))
check("L3 带了实质内容的正常发言不误伤",
      CC.motive_leak_hit("刚扫到一个讲蒸汽轮机的词条，想跟你分享。",
                         PHRASES) is None)
check("L3b 动机句后面还有真内容 → 不误伤",
      CC.motive_leak_hit(
          "我碰上了点东西，想分享给他。刚才那页讲了蒸汽机。",
          PHRASES) is None)

_IND = "望远镜的发现可能改写我们对行星排序的理解"
_ind_phrases = CC.motive_texts(
    types.SimpleNamespace(extra_attrs={
        "digestion_type": "induction", "text": _IND,
        "reply_goal": "share_related_knowledge"}),
    CC.ContinuousCognition._GOAL_NAT,
    CC.ContinuousCognition._GOAL_NAT_FALLBACK)
check("L4 发酵念头原文整条照抄 → 命中",
      CC.motive_leak_hit(_IND + "。", _ind_phrases))
check("L4b 念头只是话题、带自己的话 → 不误伤",
      CC.motive_leak_hit("我推测望远镜那事还没定论，你那边有新消息吗？",
                         _ind_phrases) is None)

# ── L5 prompt 侧：动机块不可复述 ──────────────────────────────
_fake = types.SimpleNamespace(
    _GOAL_NAT=CC.ContinuousCognition._GOAL_NAT,
    _GOAL_NAT_FALLBACK=CC.ContinuousCognition._GOAL_NAT_FALLBACK,
    epistemic_annotate=lambda t: t)
_ci = types.SimpleNamespace(extra_attrs={
    "type": "communication_intention",
    "reply_goal": "share_related_knowledge",
    "basis": ["词条_蒸汽机"]})
_u = CC.ContinuousCognition.build_proactive_user(
    _fake, _ci, "【材料】扫到一个词条",
    scene=("闲聊延续", "往深里说完全合法"))
check("L5 旧第一人称动机已不在 prompt",
      "我碰上了点东西，想分享给他" not in _u)
check("L5b 新 prompt 明确禁止复述内部导航",
      "内部选材方向" in _u and "别照抄" in _u)
# 2026-11-25 实锤：动机块里再写一次"否则 NO_SPEAK"，全天 18 次
# 生成直接回 NO_SPEAK、零投递。沉默指令只允许出现在结尾一处。
check("L5c 沉默指令只保留结尾一处（防全天 NO_SPEAK 副作用）",
      _u.count("NO_SPEAK") == 1)
check("L5d 带出实际材料仍不受影响", "扫到一个词条" in _u)

_stripped = CC.strip_motive_block(_u)
check("L6 重试版 prompt 去掉动机块、保留表达纪律",
      "内部选材方向" not in _stripped and "NO_SPEAK" in _stripped
      and "扫到一个词条" in _stripped)

# ── L7-L8 端到端：照抄 → 去掉导航重试 → 正常投递 / 弃权 ────────
try:
    from langchain_core.language_models import FakeListLLM
except ImportError:                       # 测试机没装 langchain → 最小 Runnable 桩
    class FakeResp:
        def __init__(self, content):
            self.content = content
            self.response_metadata = {}

    class _FakePipe:
        def __init__(self, llm):
            self.llm = llm

        def invoke(self, data, config=None, **kwargs):
            return FakeResp(self.llm.next())

    class FakeLLM:
        def __init__(self, responses):
            self.responses = list(responses)
            self.i = 0

        def __ror__(self, other):         # prompt | llm
            return _FakePipe(self)

        def next(self):
            r = self.responses[min(self.i, len(self.responses) - 1)]
            self.i += 1
            return r

    FakeListLLM = FakeLLM
    # _express 内部还 from langchain_core.prompts import ChatPromptTemplate
    _lc = sys.modules.setdefault("langchain_core", types.ModuleType("langchain_core"))
    _lc_prompts = types.ModuleType("langchain_core.prompts")

    class _Prompt:
        def __or__(self, other):
            return other.__ror__(self)

    class _ChatPromptTemplate:
        @staticmethod
        def from_messages(messages, **kwargs):
            return _Prompt()

    _lc_prompts.ChatPromptTemplate = _ChatPromptTemplate
    sys.modules["langchain_core.prompts"] = _lc_prompts
    _lc.prompts = _lc_prompts

if FakeListLLM is not None:
    import config as C
    from graph_model import KnowledgeGraph, Node

    class StubEngine:
        _running = False

        def get_topk(self, k=15):
            return [], []

        def decay_step(self):
            pass

        def diffuse_step(self):
            pass

        def mark_active(self, ids):
            pass

        def register_activation_source(self, ids, source_type="external_input"):
            pass

        def clear_anchors(self):
            pass

    class StubNLP:
        def system_prompt(self, task):
            return "SYS"

    class StubBuffer:
        def add_expression(self, e):
            pass

        def unreflected_expressions(self, n=30):
            return []

    class CapChannel:
        name = "cap"

        def __init__(self):
            self.got = []

        def deliver(self, u):
            self.got.append(u)
            return True

    def mk_cc():
        cfg = {"continuous_cognition": {
            "tick_seconds": 0.01, "form_threshold": 0.5,
            "express_threshold": 0.78, "inhibition_cooldown_s": 0,
            "decay_per_pulse": 0.9, "discard_below": 0.10,
            "max_expressions_per_hour": 6},
            "expression_decision_v2": True,
            "expression_defer_max_s": 1800,
            "expression_dedup_window_s": 1800}
        kg = KnowledgeGraph()
        cc = CC.ContinuousCognition(
            kg, StubEngine(), StubNLP(), StubBuffer(), cfg)
        return kg, cc

    def seed(kg, cid, goal="share_related_knowledge"):
        n = Node(id=cid, weight=0.5, label="intention",
                 graph_space="self", extra_attrs={
                     "type": "communication_intention", "kind": "communication",
                     "status": CC.ST_READY, "activation": 0.85, "score": 0.85,
                     "basis": ["用户近况_leak"], "reply_goal": goal,
                     "dialogue_act": "statement",
                     "born_ts": time.time(), "last_change_ts": time.time(),
                     "created": "2026-11-24 13:00:00"})
        kg.add_node(n)
        kg.add_node(Node(id="用户近况_leak", weight=0.5,
                         graph_space="episodic"))
        return n

    GOOD = "便签上那个思路挺有意思的，下次可以细聊。"

    kg, cc = mk_cc()
    ci = seed(kg, "CI_leak_retry")
    cc.nlp.chat_llm = FakeListLLM(responses=[
        "我碰上了点东西，想分享给他。", GOOD])
    cc.channels = [CapChannel()]
    ok = cc._express(ci)
    q = cc.poll()
    check("L7 首次照抄 → 去导航重试后正常投递",
          ok is True and len(q) == 1 and q[0].get("text") == GOOD
          and len(cc.channels[0].got) == 1,
          str(q)[:160])
    check("L7b 投递文本不含内部动机原文",
          all("想分享给他" not in str(x.get("text") or "") for x in q))

    kg, cc = mk_cc()
    ci = seed(kg, "CI_leak_veto")
    cc.nlp.chat_llm = FakeListLLM(responses=[
        "我碰上了点东西，想分享给他。", "我碰上了点东西，想分享给他。"])
    cc.channels = [CapChannel()]
    ok = cc._express(ci)
    check("L8 两次都照抄 → 整条弃权、零投递、留痕",
          ok is False and cc.poll() == []
          and not cc.channels[0].got
          and int(ci.extra_attrs.get("motive_leak_hits") or 0) == 1)

print("── 汇总 ──")
if FAIL:
    print(f"失败 {len(FAIL)}/{N[0]}: {FAIL}")
    sys.exit(1)
print(f"通过 {N[0]} 条，全部通过")
