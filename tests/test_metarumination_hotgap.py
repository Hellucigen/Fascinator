# -*- coding: utf-8 -*-
"""2026-11-11 元反刍链+QQ热度门回归：
① 话语/回答记录=自述枢纽（纯自述 basis 不进主动表达；混内容节点不误伤）
② 热对话标记判定表（qq_friends 真人 other 也标热；群陌生 bot 不标）
零 LLM 零网络零生产数据。"""
import sys, os, time
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from continuous_cognition import ContinuousCognition
from graph_model import KnowledgeGraph, Node

cc = ContinuousCognition.__new__(ContinuousCognition)
cc.kg = KnowledgeGraph()
cc.kg.add_node(Node(id="话语_20261111_184214_骗", graph_space="episodic",
                    extra_attrs={"text": "因为你骗我"}))
cc.kg.add_node(Node(id="回答记录_20261111_184231", graph_space="episodic",
                    extra_attrs={"text": "嗯，是我刚才说得不对"}))
cc.kg.add_node(Node(id="特斯拉", graph_space="semantic", activation=0.4))
cc.kg.add_node(Node(id="Self", graph_space="self"))

# ① 判定表
check("①a 纯自述 basis → 判枢纽（元反刍念头不进主动表达）",
      cc._hub_only_basis(["话语_20261111_184214_骗",
                          "回答记录_20261111_184231", "Self"]) is True)
check("①b 自述+真实内容节点混合 → 非枢纽（正常话题不误伤）",
      cc._hub_only_basis(["话语_20261111_184214_骗", "特斯拉"]) is False)
check("①c 纯真实内容 → 非枢纽",
      cc._hub_only_basis(["特斯拉"]) is False)

# ② 热对话标记判定表（与 app.py 4581 段同构复刻）
FR = {"892755828", "2131203697"}
def mark_hot(sender_kind, sender, is_test=False):
    return (sender_kind != "self" and not str(sender).startswith("38237")
            and not is_test
            and (sender_kind != "other" or str(sender) in FR))
check("②a QQ 好友(kind=other,在名单) → 标热【旧代码此处漏标】",
      mark_hot("other", "892755828") is True)
check("②b 群陌生人 other 不在名单 → 不标热（假象防线保留）",
      mark_hot("other", "1234567890") is False)
check("②c web 真人 → 标热", mark_hot("known", "user") is True)
check("②d 她自己的 bot 号/自听 → 不标",
      mark_hot("self", "3823748518") is False
      and mark_hot("other", "3823748518") is False)
check("②e 测试输入 → 不标", mark_hot("known", "user", is_test=True) is False)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
