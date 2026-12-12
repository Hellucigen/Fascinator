# -*- coding: utf-8 -*-
"""POC3-13 尾修复场景单测（任务书 §4 十场景，离线）。"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "FAS-Cognitive"))
from epistemic_annotate import repair_tail, parse_ask_question, tail_question_of

def test_choice_offer_stripped():
    t = ("嗯，是我接岔了。你说协议探针、链路探针的时候，我顺着话头多补了一个帖子。"
         "那就先翻过去——要继续测，还是就随便聊会儿？")
    fixed, info = repair_tail(t, allow_question=False, mode="proactive")
    assert info["action"] == "stripped_pro_tail" and "聊会儿" not in fixed and "接岔" in fixed

def test_caring_question_kept():
    t = "有点提不起劲，说不上来。你那边现在在忙什么？"          # G4-A 人工保留
    fixed, info = repair_tail(t, allow_question=False, mode="proactive")
    assert not fixed.startswith("嗯") and "在忙什么" in fixed

def test_world_curiosity_kept():
    t = "刚看到一条说猫能听到65千赫兹的声音。要是你家里有猫，夜里楼上的动静会不会让它也比人睡不好？"
    fixed, info = repair_tail(t, allow_question=False, mode="proactive")
    assert "睡不好？" in fixed

def test_content_solicit_stripped():
    t = "心里有点低低的，像有个结但抓不到。你那边要是有什么具体的小事，可以说给我听听。"
    fixed, info = repair_tail(t, allow_question=False, mode="proactive")
    assert info["action"] == "stripped_content_solicit" and "说给我" not in fixed

def test_passive_noask_strip():
    t = "对，那家店周日休。要不要现在帮你查下营业时间？"
    fixed, info = repair_tail(t, allow_question=False, mode="passive")
    assert info["action"] == "stripped" and len(fixed) >= 8
    fixed2, info2 = repair_tail(t, allow_question=True, mode="passive")
    assert fixed2 == t.rstrip()                       # 裁决允许→保留

def test_incomplete_not_cut():
    t = "嗯？"
    fixed, info = repair_tail(t, allow_question=False, mode="passive")
    assert info["action"] == "kept_incomplete" and "？" in fixed

def test_plain_statement_noop():
    t = "今天风大，窗我关了一半。"
    fixed, info = repair_tail(t, allow_question=False, mode="proactive")
    assert info["action"] == "none"

def test_parse_ask():
    assert parse_ask_question("【交流决定】裁决=respond；提问=否") is False
    assert parse_ask_question("提问=是；主动发言留一个能接的落点") is True
    assert parse_ask_question("【用户原始输入】\n在吗") is None

def test_tail_question_of():
    assert tail_question_of("猫会不会也听见？")[0] is True
    assert tail_question_of("说完就停。")[0] is False
