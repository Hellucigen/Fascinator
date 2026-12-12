# -*- coding: utf-8 -*-
"""2026-11-10 实修回归：元认知念头不得被资格闸结构性饿死。
判据收紧验证：Self/能力_* 给资格；用户关系等社交枢纽不单独给。"""
import sys, os
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.basicConfig(level=logging.CRITICAL)
from continuous_cognition import ContinuousCognition
from graph_model import KnowledgeGraph, Node

ok = []
def check(name, cond):
    ok.append(bool(cond)); print(("[PASS] " if cond else "[FAIL] ") + name)

kg = KnowledgeGraph()
kg.add_node(Node("Self", graph_space="self"))
kg.add_node(Node("能力_自我反思", graph_space="self",
                 extra_attrs={"type": "capability"}))
kg.add_node(Node("用户关系", graph_space="self",
                 extra_attrs={"type": "user_relationship"}))
kg.add_node(Node("流畅度", graph_space="semantic"))
kg.add_node(Node("普通概念", graph_space="semantic"))

cc = ContinuousCognition.__new__(ContinuousCognition)
cc.kg = kg

ev = cc._basis_evidence(["Self", "流畅度", "用户关系", "能力_自我反思"])
check("① 真实案例 basis → self_ref=True", ev.get("self_ref") is True)
ev2 = cc._basis_evidence(["用户关系", "流畅度", "普通概念"])
check("② 仅社交枢纽/普通概念 → self_ref=False（判据不放宽）",
      ev2.get("self_ref") is False)
ev3 = cc._basis_evidence(["能力_自我反思"])
check("③ capability 型自我节点单独给资格", ev3.get("self_ref") is True)

src = open(os.path.join(r"E:\Project\Repositories\Fascinator",
                        "FAS-Cognitive", "continuous_cognition.py"),
           encoding="utf-8").read()
check("④ v2 资格闸条件含 self_ref",
      'ev["concept_hot"]\n                        or ev.get("self_ref")'
      in src)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
