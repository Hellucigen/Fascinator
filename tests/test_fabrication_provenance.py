# test_fabrication_provenance.py — 根因2（出处数据流）+ 出口闸 离线契约
# 取证背景（2026-10-29"我啥时候问了"）：她把自己/系统生成的记忆当成"你说过X"
#  confidently 复述。根修在数据流：①检索记忆逐条带出处标签，只有逐字用户
#  话语/社交原话可当"用户说过"的依据；②出口闸只认"这一轮真喂给模型的用户
#  文本"为出处池——她自己的历史回复绝不进池（否则上轮编的假引语会被下轮
#  当成出处，自我验证死循环）。
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_fabrication_provenance.py

import os
import sys

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
if os.path.isdir(os.path.join(_r, "FAS-Cognitive")):
    sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from langchain_core.runnables import RunnableLambda
from nlp_processor import NLPProcessor, _strip_unsupported_user_quotes

FAILURES = []


def check(name, cond, detail=""):
    st = "PASS" if cond else "FAIL"
    print(f"[{st}] {name}" + (f" | {detail[:200]}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


class N:
    def __init__(self, nid, text="", source="", label="concept", act=0.5):
        self.id = nid
        self.label = label
        self.activation = act
        self.extra_attrs = {"text": text} if text else {}
        if source:
            self.extra_attrs["source"] = source


def make_nlp(reply_fn):
    holder = {"prompts": []}

    def _cap(inp):
        holder["prompts"].append(inp)
        return type("R", (), {"content": reply_fn(inp)})()

    nlp = NLPProcessor.__new__(NLPProcessor)
    nlp.model = "stub"
    nlp.chat_llm = RunnableLambda(_cap)
    nlp.llm = nlp.chat_llm
    nlp.logs = []
    return nlp, holder


def prompt_text(p):
    if isinstance(p, dict):
        return str(p.get("input", ""))
    if isinstance(p, list):
        return "\n".join(f"{m.get('role')}:{m.get('content')}" for m in p)
    return str(p)


CC = {"dialogue_act": "small_talk", "illocutionary_act": "question",
      "response_expectation": "answer"}

# ── A) 检索记忆逐条带出处标签 ──
nlpA, capA = make_nlp(lambda p: "嗯嗯。")
nlpA.answer_question(
    "周末那个游戏后来玩了吗",
    [N("话语_20261028_190000_111", text="周末想玩杀戮尖塔"),
     N("soc_ev_017", text="今天群里有个人说破防了", source="social_import"),
     N("询问群核心人物身份与言论", source="curiosity_auto"),
     N("某概念节点", text="")],
    cognitive_context=dict(CC))
ptA = prompt_text(capA["prompts"][-1])
check("A1 真实话语节点标注可引出处", "用户原话·可引" in ptA, ptA[-300:])
check("A1 可引出处带逐字原话", "原话:周末想玩杀戮尖塔" in ptA, ptA[-300:])
check("A2 社交证据可引原话", "用户社交记录·原话可引" in ptA)
check("A3 curiosity 推断节点被标不可当原话",
      "系统推断/摘要·不可当用户原话" in ptA, ptA[-300:])
check("A4 推断节点没有可引原话泄露",
      "原话:杀戮" not in ptA and "询问群核心人物" in ptA)
check("A5 系统提示词含出处规则", "没有可引出处的话题" in ptA or
      "用户原话·可引" in ptA)
check("A6 有可引原话时不加'证据缺席'声明", "以上没有一条是可引的用户原话" not in ptA)

# A7 全部不可引 → 显式证据缺席声明（防诱导问句自由补全）
nlpA7, capA7 = make_nlp(lambda p: "嗯嗯。")
nlpA7.answer_question("我上次说过卡在哪了？",
                      [N("询问群核心人物身份与言论", source="curiosity_auto"),
                       N("某概念节点", text="")],
                      cognitive_context=dict(CC))
ptA7 = prompt_text(capA7["prompts"][-1])
check("A7 证据缺席时显式声明'如实说没印象'",
      "以上没有一条是可引的用户原话" in ptA7 and "绝不顺着问句编" in ptA7,
      ptA7[-320:])

# ── B) 出口闸：无出处的"你说X"剔除 / 有出处放行 ──
FAKE = "我超爱杀戮尖塔这游戏"
nlpB, capB = make_nlp(
    lambda p: f"记得呀，你说过“{FAKE}”。这句话我一直留着。")
ans_no = nlpB._invoke_with_context("系统规则", "用户：那游戏好玩吗", [],
                                   False, "t-noev")
check("B1 无出处的伪造'你说X'被剔除", FAKE not in ans_no, ans_no)
check("B1 无关句子保留（只删含杜撰引语的那一句）",
      "这句话我一直留着" in ans_no, ans_no)
ans_yes = nlpB._invoke_with_context(
    "系统规则", f"用户：我之前说过“{FAKE}”", [], False, "t-ev")
check("B2 有出处的真实引用放行", FAKE in ans_yes, ans_yes)

# ── C) 自我验证死循环：她上轮编的假引语不能成为本轮出处 ──
polluted = [{"user_input": "最近有什么好玩的游戏吗",
             "system_response": f"你之前说过“{FAKE}”呀",  # 上轮的杜撰
             "proactive": False}]
nlpC, capC = make_nlp(
    lambda p: f"你说过“{FAKE}”，所以我记得你喜欢它。")
ans_c = nlpC._invoke_with_context("系统规则", "用户：那你喜欢啥游戏",
                                  polluted, True, "t-self")
check("C1 她自己的历史回复不进出处池（杜撰不自我验证）",
      FAKE not in ans_c, ans_c)

# ── D) _strip 纯函数：短引用/无引号不误伤 ──
kept = "你今天气色不错呢，之前说的三件事我都办了。"
check("D1 无引语输出原样通过",
      _strip_unsupported_user_quotes(kept, "") == kept)
short = "你说“好的”那声我听见了。"  # <6字 不误杀（也非归属杜撰形态）
check("D2 短引用不误杀", "好的" in _strip_unsupported_user_quotes(short, ""))

print(f"\n{'ALL PASS' if not FAILURES else 'FAILURES: ' + repr(FAILURES)}")
sys.exit(1 if FAILURES else 0)
