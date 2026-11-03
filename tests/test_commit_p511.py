# test_commit_p511.py — P5.11 回归：枢纽前置过滤 + 材料指纹去重
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p511.py
import os
import sys
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node
import continuous_cognition as CC

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:150]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


# ── 受控宿主：最小 CC 壳（只挂被测方法，不跑真构造器）──
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None


def _mk_node(nid, space="semantic", typ=None):
    ea = {"type": typ} if typ else {}
    n = Node(id=nid, weight=0.5, label="declarative-semantic",
             graph_space=space, extra_attrs=ea)
    kg.add_node(n)
    return n


# 图上节点：枢纽组（与风暴实况同构）+ 内容组
_mk_node("用户")
_mk_node("Self", space="self")
_mk_node("用户关系", typ="user_relationship")
_mk_node("流畅度", typ="capability")
_mk_node("能力_自我反思")                      # SELF_SPACED_PREFIXES 命中
_mk_node("杀戮尖塔")                          # 兴趣内容（低激活也保留）
_mk_node("水豚")
_mk_node("害怕", typ="emotion")
_kg_lock_holder = None

host = types.SimpleNamespace(kg=kg)
CC.ContinuousCognition._hub_only_basis(host, [])  # 探针：方法可用性

# ── 1. 纯枢纽 basis：判定为纯枢纽 [受控] ──
check("1a 用户/Self/用户关系 → 纯枢纽",
      CC.ContinuousCognition._hub_only_basis(
          host, ["用户", "Self", "用户关系"]))
check("1b 用户/Self/流畅度 → 纯枢纽",
      CC.ContinuousCognition._hub_only_basis(
          host, ["用户", "Self", "流畅度"]))
check("1c 能力_自我反思（自我前缀）→ 纯枢纽",
      CC.ContinuousCognition._hub_only_basis(host, ["能力_自我反思"]))
check("1d 空 basis → 纯枢纽（不空转 LLM）",
      CC.ContinuousCognition._hub_only_basis(host, []))

# ── 2. 内容节点在场 → 非纯枢纽（含低激活内容，不一律排除）[受控] ──
check("2a 枢纽+内容概念（杀戮尖塔，act 0）→ 非纯枢纽",
      not CC.ContinuousCognition._hub_only_basis(
          host, ["用户", "Self", "杀戮尖塔"]))
check("2b 枢纽+情绪节点 → 非纯枢纽",
      not CC.ContinuousCognition._hub_only_basis(
          host, ["用户", "Self", "害怕"]))
check("2c 枢纽+水豚概念 → 非纯枢纽",
      not CC.ContinuousCognition._hub_only_basis(
          host, ["用户", "水豚"]))
check("2d 纯内容 basis → 非纯枢纽",
      not CC.ContinuousCognition._hub_only_basis(host, ["水豚", "杀戮尖塔"]))

# ── 3. 2026-10-24 放宽规则保留：_basis_evidence 不被 P-a 触碰 [代码] ──
src = open(os.path.join(_r, "FAS-Cognitive", "continuous_cognition.py"),
           encoding="utf-8").read()
check("3a concept_hot 判据未被改动（semantic act≥1.0 仍在）",
      "concept_hot" in src and ">= 1.0" in src)
check("3b P-a 闸在 v2 评估内、commitment 豁免",
      'hub_only_basis' in src
      and '!= "commitment"' in src)

# ── 4. 材料指纹：五分类 [受控] ──
fp = CC._material_fingerprint
base = ("【最近真实发生的对话（原文与说话人）】\n"
        "- 19:30 用户说：在吗\n- 19:30 我答：在，刚查完火山的事。\n"
        "【我此刻心里有什么（节点，含性质与时间）】\n"
        "- 用户〔概念〕 激活1.59 生于2026/07/04 17:49:46\n"
        "- 水豚〔概念〕 激活0.43 生于2026/11/01 02:06:50\n"
        "    内容：2025年9月8日 · 卡皮巴拉其实就是水豚\n"
        "【它们之间真实的连线（方向=从我指向）】\n"
        "- Self -能-> 能力_自我反思（权重 0.7）\n"
        "- 用户 -喜欢-> 杀戮尖塔（权重 1.2）\n"
        "【此刻】2026-11-01 20:40\n")

c1 = fp(base)                                   # 基准
c2 = fp(base.replace("激活1.59", "激活1.21")
        .replace("激活0.43", "激活0.07")
        .replace("权重 0.7", "权重 1.9")
        .replace("【此刻】2026-11-01 20:40", "【此刻】2026-11-01 21:15")
        .replace("- Self -能-> 能力_自我反思（权重 0.7）\n", ""))
check("4a 仅激活/权重/时间戳变化+边子集抖动 → 指纹不变", c1 == c2)
c3 = fp(base + "- 水豚科〔概念〕 激活0.40 生于2026/11/01 17:33:12\n")
check("4b 新增内容节点 → 指纹变化", c1 != c3)
c4 = fp(base.replace("卡皮巴拉其实就是水豚",
                     "卡皮巴拉的英文名来自Capybara音译"))
check("4c 同节点新信息（内容文本变） → 指纹变化", c1 != c4)
c5 = fp(base.replace("- 19:30 用户说：在吗\n", "- 21:50 用户说：还在吗\n")
        .replace("- 19:30 我答：在，刚查完火山的事。\n",
                 "- 21:50 我答：在。"))
check("4d 新对话进入 → 指纹变化", c1 != c5)
c6 = fp(base.replace("- 用户 -喜欢-> 杀戮尖塔（权重 1.2）\n",
                     "- 水豚 -关于-> 水豚科（权重 0.4）\n"))
check("4e 仅新增实质关系（无内容变化）→ 指纹不变（已知边界，文档化）",
      c1 == c6)

# ── 5. 指纹跳过不删 CI、不改认知状态 [受控] ──
ci = Node(id="CI_test_fp", weight=0.5, label="intention",
          graph_space="self",
          extra_attrs={"type": "communication_intention", "kind":
                       "communication", "status": "ready",
                       "activation": 0.85, "basis": ["用户", "Self"]})
kg.add_node(ci)
before = dict(ci.extra_attrs)
# 模拟跳过路径：仅 return False，不触碰 extra_attrs（源码行为）
_ = CC._material_fingerprint("x")
check("5a 指纹跳过路径不写 CI 属性（源码检查）",
      "跳过（同材料近窗已弃权）" in src
      and "return False" in src.split("同材料近窗已弃权")[1][:200])

# ── 6. commitment 豁免：owed 重表达不受枢纽闸影响 [受控] ──
ci2 = Node(id="CI_test_commit", weight=0.5, label="intention",
           graph_space="self",
           extra_attrs={"type": "intention", "kind": "commitment",
                        "status": "ready", "activation": 0.85,
                        "basis": ["用户", "Self", "用户关系"]})
kg.add_node(ci2)
hub_only = CC.ContinuousCognition._hub_only_basis(
    host, ci2.extra_attrs.get("basis"))
check("6a commitment basis 也是纯枢纽形态（闸本身会判真）", hub_only)
check("6b 但 v2 闸对 commitment 豁免（kind 判断在闸前）",
      'kind") != "commitment"' in src)

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
