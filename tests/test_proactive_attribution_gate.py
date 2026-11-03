# test_proactive_attribution_gate.py — 无依据回忆的两个残留通路（2026-10-29 续修）
# 通路②（本轮修复主体）：Haru 自己的主动话语含未经证实的"你说X"→ 落进
#   chat_log → 下一轮被当语境复述、升格成"事实"。修复=在**投递/落账之前**用
#   同一条归属闸核验（出处池=ta 真实说过的话：chat_log 非主动行+话语_节点原文），
#   无出处的引语句不投递不落账；同时她自己的历史回复绝不进出处池。
# 通路①（有真实原话+编造细节）：检索渲染加"细节边界"声明——只有标"原话:"的
#   字面内容可引，语气/动机/场景没有记录。
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_proactive_attribution_gate.py

import contextlib
import os
import sys

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from langchain_core.runnables import RunnableLambda
from nlp_processor import NLPProcessor
from speech_provenance import (strip_unsupported_user_quotes,
                               build_user_evidence_pool)

FAILURES = []


def check(name, cond, detail=""):
    st = "PASS" if cond else "FAIL"
    print(f"[{st}] {name}" + (f" | {detail[:180]}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


class FakeChatLog:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class FakeNode:
    def __init__(self, text):
        self.extra_attrs = {"text": text}


class FakeKG:
    def __init__(self, utts):
        self._lock = contextlib.nullcontext()
        self.nodes = {f"话语_{i:03d}": FakeNode(t) for i, t in enumerate(utts)}


REAL = "它老是秒我，我一点办法都没有"
POOL = FakeChatLog([
    {"user_input": "我在玩杀戮尖塔", "proactive": False},
    {"user_input": REAL, "proactive": False},
    {"user_input": "(主动)", "system_response": "你说过“我编的假话内容呀”",
     "proactive": True},                       # 主动行绝不进池
])
KG = FakeKG([REAL])
pool_s = build_user_evidence_pool(POOL, KG)
check("P0 出处池只含 ta 的真实话语（主动行不进池）",
      "我在玩杀戮尖塔" in pool_s and "我编的假话内容呀" not in pool_s)
check("P0b 图谱话语节点原文也在池中", REAL in pool_s)

# ── S1/S5 归属闸：无出处剔除、真实引用放行、其它句子不动 ──
line_bad = "你说过“我从来没说过的那种奇怪说法”，这个我一直记得。"
line_good = f"你当时说“{REAL}”，我记得很清楚。"
out = strip_unsupported_user_quotes(line_bad + line_good, pool_s)
check("S1 无出处的'你说X'句被剔除（主动话语落账前即拦）",
      "我从来没说过的那种奇怪说法" not in out, out)
check("S5 真实原话照常引用（不机械拦截）", REAL in out, out)
check("S5b 无关句子逐字保留", "我记得很清楚" in out, out)

# ── S2 动词形态结构修正（在线实锤："你提到X"整条漏网）──
forms = strip_unsupported_user_quotes(
    "你提到“完全没有任何记录的一句假话”。你说过“这也查无此话对吧”。"
    f"你上次说过“{REAL}”，这句是真的。", pool_s)
check("S2 你提到“X”形态的假引语同样被剔（动词槽结构修正）",
      "完全没有任何记录的一句假话" not in forms, forms)
check("S2b 你说过“X”形态的假引语被剔", "这也查无此话对吧" not in forms, forms)
check("S2c 你上次说过+真实原话 放行不误杀", REAL in forms, forms)

# ── S6 方向修正：自我引用"（我）刚给你说X"不是用户归属，不得剔除 ──
self_ref = "刚给你说“先别管那个群里的破事行不行”，其实我自己也想这么说。"
out6 = strip_unsupported_user_quotes(self_ref, pool_s)
check("S6 她自己的话（给你说X）不被误当成假的用户归属",
      "先别管那个群里的破事行不行" in out6, out6)
out6b = strip_unsupported_user_quotes(
    "你之前说过“先别管那个群里的破事行不行”，我一直记着。", pool_s)
check("S6b 同一句话换成'你说过'归属形态仍按无出处剔除",
      "先别管那个群里的破事行不行" not in out6b, out6b)

# ── S3 两轮自我传播：上轮她回复里的假归属，本轮不能当出处 ──
nlp3, cap3 = None, None
holder = {"prompts": []}

def _cap(p):
    holder["prompts"].append(p)
    fake_repeat = f'你说过“我从来没说过的那种奇怪说法”，这个我当然记得。'
    return type("R", (), {"content": fake_repeat})()

nlp3 = NLPProcessor.__new__(NLPProcessor)
nlp3.model = "stub"
nlp3.chat_llm = RunnableLambda(_cap)
nlp3.llm = nlp3.chat_llm
nlp3.logs = []
polluted_turn = [{"user_input": "对了那个精英怪",
                  "system_response": "你说过“" + "我从来没说过的那种奇怪说法" + "”",
                  "proactive": False}]
ans3 = nlp3._invoke_with_context("系统", "用户：继续说",
                                 polluted_turn, True, "t-prop")
check("S3 她自己回复里的假归属不会成为本轮出处（错误不自我传播）",
      "我从来没说过的那种奇怪说法" not in ans3, ans3)

# ── S4 渲染层：细节边界 / 证据缺席 两种声明各就各位 ──
class N:
    def __init__(self, nid, text="", source="", label="concept", act=0.5):
        self.id, self.label, self.activation = nid, label, act
        self.extra_attrs = ({"text": text} if text else {})
        if source:
            self.extra_attrs["source"] = source

def prompt_of(nodes, reply="嗯嗯。"):
    h = {}
    nlp = NLPProcessor.__new__(NLPProcessor)
    nlp.model = "stub"; nlp.logs = []
    nlp.chat_llm = RunnableLambda(
        lambda p: (h.update(pt=p), type("R", (), {"content": reply})())[1])
    nlp.llm = nlp.chat_llm
    nlp.answer_question("我说过啥来着", nodes, cognitive_context={
        "dialogue_act": "small_talk"})
    p = h["pt"]
    return str(p.get("input", "")) if isinstance(p, dict) else str(p)

pt_real = prompt_of([N("话语_20261029_200004_065", text="嗯，对")])
check("S4a 有可引原话→细节边界声明", "只有上面标“原话:”的字面内容可以引用" in pt_real,
      pt_real[-260:])
check("S4a2 有可引原话时不加'证据缺席'声明", "以上没有一条是可引的用户原话" not in pt_real)
pt_none = prompt_of([N("某概念", source="curiosity_auto")])
check("S4b 无可引原话→证据缺席声明", "以上没有一条是可引的用户原话" in pt_none,
      pt_none[-260:])

print(f"\n{'ALL PASS' if not FAILURES else 'FAILURES: ' + repr(FAILURES)}")
sys.exit(1 if FAILURES else 0)
