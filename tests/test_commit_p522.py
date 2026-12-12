# test_commit_p522.py — 引用式生成（L2/L3）+ 立法（L1/L4）回归
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p522.py
import os
import sys
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node, Edge
from citation_ledger import (build_ledger, parse_citations,
                             format_claims_for_log, collect_items)

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:150]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


# ── L2-台账构建 ──
led, idm = build_ledger([
    ("act", "11-06 11:37 我做过 review", None),
    ("obs", "屏幕文字内容：11:43 / 18.9 / 79 / 任务", None),
    ("evt", "Steam_game_started 用户开始玩VPet了", None),
    ("user_report", "steam是我上线的", None)])
check("B1 台账 id 分配齐全（E1-E4 四类）",
      list(idm.values()) == ["act", "obs", "evt", "user_report"])
check("B2 obs 条目带 OCR 原文（夸大自暴的设计核心）",
      "18.9" in led and "屏幕文字" in led)
check("B3 空清单不注入", build_ledger([])[0] == "")

# ── L2-出口校验 ──
t1 = "刚确认了，Steam是真上线了[E3]。[E1]"
c1, cl1, v1 = parse_citations(t1, idm)
check("C1 合法引用：标记剥离、句保留、claims 记账",
      "[E" not in c1 and "真上线了" in c1
      and any(ids for _s, ids in cl1), c1)
t2 = "我扫到那页面的标题，'Welcome to Steam'那一行亮了一下[E9]。挺安静的。"
c2, cl2, v2 = parse_citations(t2, idm)
check("C2 编造引用（E9 不存在）→ 该句剔除、他句保留",
      v2 and "Welcome" not in c2 and "挺安静" in c2, f"{c2}|{v2}")
t3 = "我刚理完那堆卡住的节点。"
c3, cl3, v3 = parse_citations(t3, idm)
check("C3 无引用第一人称叙述：放行但记 ungrounded claim",
      c3 and not v3 and cl3 and cl3[0][1] == [], str(cl3))
log3 = format_claims_for_log(cl3, idm)
check("C4 claim 落库结构含 ungrounded 标记",
      log3 and log3[0]["ungrounded"] is True)
# 引用真实 id 但内容夸大（E2=只有时钟）：语义不可机验，落 cited——
# 该界限由 B2 的自暴设计+人工抽审兜（见文档"界限"），测试仅锁定行为
t4 = "屏幕右下角的时钟显示 11:43[E2]。"
c4, cl4, v4 = parse_citations(t4, idm)
check("C5 引用真实 obs id 的句子保留（不机验语义是既定界限）",
      not v4 and "11:43" in c4)
check("C6 比喻/提问不受影响（无叙述句记账噪音）",
      (lambda o: o[1] == [])(parse_citations(
          "那感觉就像一阵风。你那边有风吗？", idm)))

# ── collect_items 真实收集 ──
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
kg.add_node(Node(id="Self", weight=1.0, label="self",
                 graph_space="self", extra_attrs={}))
kg.add_node(Node(id="难过", weight=0.3, label="declarative-semantic",
                 graph_space="cognitive",
                 extra_attrs={"type": "emotion"}))
en = Node(id="eye_text_t1", weight=0.4, label="declarative-episodic",
          graph_space="episodic",
          extra_attrs={"type": "eye_perception",
                       "texts": [{"text": "11:43"}, {"text": "任务"}]})
kg.add_node(en)
sn = Node(id="Steam_game_started_1", weight=0.4,
          label="declarative-episodic", graph_space="episodic",
          extra_attrs={"text": "用户开始玩VPet了"})
kg.add_node(sn)
items = collect_items(kg, ["- 11-06 11:37 我做过 review"],
                      [{"user_input": "steam是我上线的"},
                       {"user_input": "(主动)", "system_response": "x"}])
kinds = [k for k, _t, _m in items]
check("C7 collect：act+obs+evt+user_report 齐且主动行不进 user_report",
      "act" in kinds and "obs" in kinds and "evt" in kinds
      and sum(1 for k in kinds if k == "user_report") == 1, str(kinds))

# ── L3 render 消费：ungrounded 历史行回流自带标注 ──
from nlp_processor import render_recent_dialogue
entries = [
    {"time": time.strftime("%Y-%m-%dT%H:%M:%S"),
     "user_input": "(主动)", "proactive": True,
     "system_response": "我刚理完那堆卡住的节点",
     "claims": [{"s": "我刚理完那堆卡住的节点", "cited": [], "ungrounded": True}]},
    {"time": time.strftime("%Y-%m-%dT%H:%M:%S"),
     "user_input": "早", "system_response": "早呀", "claims": []},
]
out = render_recent_dialogue(entries)
check("R1 旧无据句回流时显式标注（L3 数据源头断链）",
      "没引用证据" in out and "随口叙述" in out)
check("R2 有 claims 但全有据的行不加噪音标注",
      out.count("没引用证据") == 1)
# 旧数据兼容：无 claims 字段 → 无标注（既不背书也不否定）
out2 = render_recent_dialogue([{"time": "2026-01-01T10:00:00",
                                 "user_input": "早", "system_response": "早"}])
check("R3 旧行无 claims 字段：保守无标注，行为不变",
      "没引用证据" not in out2 and "早" in out2)

# ── L4 槽位与 L1 立法存在性（静态锁定）──
import prompt_templates as PT
_g = PT._EXPERIENCE_GROUNDING
check("L4a 预设纠正槽位在接地规则中", "纠正预设" in _g and "当不得真" in _g)
import inspect
_cc_src = open(os.path.join(_r, "FAS-Cognitive", "continuous_cognition.py"),
               encoding="utf-8").read()
check("L1a 词表冻结立法注释在位", "L1 立法" in _cc_src and "冻结粗筛" in _cc_src)
check("SW 开关默认关（citation_ledger_enabled 缺省 False）",
      ".get(\"citation_ledger_enabled\", False)" in _cc_src
      and '"citation_ledger_enabled": False' not in open(
          os.path.join(_r, "FAS-Cognitive", "config.py"),
          encoding="utf-8").read())

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
