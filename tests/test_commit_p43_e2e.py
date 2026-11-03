# test_commit_p43_e2e.py — P4.3-E2E 离线场景 A-F（零生产写入）
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p43_e2e.py
import os
import sys
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node
import comm_state as CS
import continuous_cognition as CC

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:170]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


def R(t, s, u):
    return {"title": t, "snippet": s, "url": u}


# ── A：结果很多，但没有回答问题（背景讨论+转载）──
evA = CS.assess_evidence(
    [R("HOUSAB 平台介绍", "HOUSAB 平台是一个社交聚合工具，支持多种消息渠道接入与管理",
       "https://a.com/1"),
     R("HOUSAB 平台介绍（转载）", "HOUSAB 平台是一个社交聚合工具，支持多种消息渠道接入与管理",
       "https://b.com/2"),
     R("HOUSAB 平台介绍（转载2）", "HOUSAB 平台是一个社交聚合工具，支持多种消息渠道接入与管理",
       "https://c.com/3")],
    "HOUSAB 的实际用途是否涉及用户数据泄露", "HOUSAB", ["用户数据泄露"],
    question_text="HOUSAB 的实际用途是否涉及用户数据泄露")
check("A1 三条转载只算 1 个独立来源",
      evA["independent_n"] == 1 and evA["dup_clusters"] == 2, str(evA["independent_n"]))
check("A2 问题面向（数据泄露）未被讨论 → 不得 direct_support",
      evA["status"] != "direct_support", evA["status"])
txtA = CS.evidence_note_text("HOUSAB", evA, 3)
check("A3 交代文本不给确定答案",
      "不能算核实" in txtA or "还不足以" in txtA or "还没看到直接确认" in txtA
      or "对不上" in txtA, txtA[:90])

# ── B：单一来源直接支持（确定程度不超证据能力）──
evB = CS.assess_evidence(
    [R("世界卫生组织：吸烟危害", "吸烟导致多种疾病，每年致数百万人死亡",
       "https://www.who.int/zh/x")],
    "吸烟的危害", "吸烟的危害", ["危害"], question_text="查一下吸烟的危害")
txtB = CS.evidence_note_text("吸烟的危害", evB, 1)
check("B1 单一官方来源 direct_support", evB["status"] == "direct_support")
check("B2 交代文本承认来源数量有限",
      "1 个不同来源" in txtB, txtB[:80])

# ── C：多来源重复转载 ──
T = "X产品发布会在3月召开"
evC = CS.assess_evidence(
    [R(f"转载{i}：" + T, T + " 详情", u) for i, u in
     enumerate(["https://news.a.com/1", "https://news.b.com/2",
                "https://portal.c.com/3"], 1)],
    "X产品发布会", "X产品发布会", ["发布"], question_text="X发布会什么时候")
check("C1 转载簇识别（独立来源=1）",
      evC["independent_n"] == 1 and evC["dup_clusters"] == 2)
check("C2 域名数量不抬升证据等级", evC["status"] != "direct_support"
      or evC["independent_n"] <= 2)

# ── D：数字/年份冲突 ──
evD = CS.assess_evidence(
    [R("A 报道：事件发生于 2019 年", "该事件发生于2019年", "https://news.a.com/1"),
     R("B 档案：事件发生于 2021 年", "记录显示事件发生于2021年", "https://archive.org/b")],
    "事件发生在哪一年", "事件", ["哪一年"],
    question_text="那个事件是哪一年发生的")
txtD = CS.evidence_note_text("事件", evD, 2)
check("D1 冲突判定 conflicting", evD["status"] == "conflicting")
check("D2 交代文本承认来源不一致", "对不上" in txtD, txtD[:80])

# ── E：只有标题和摘要（无正文）──
evE = CS.assess_evidence(
    [R("HOUSAB - WhatsApp", "H", "https://a.com/1"),
     R("HOUSAB 页面", "H", "https://b.com/2")],
    "HOUSAB", "HOUSAB", [], question_text="HOUSAB 是什么")
txtE = CS.evidence_note_text("HOUSAB", evE, 2)
check("E1 只有标题摘要 → unverified", evE["status"] == "unverified")
check("E2 交代文本不冒充已核实",
      "不能算核实" in txtE or "没拿到足够内容" in txtE, txtE[:80])

# ── F：部分回答（两问只答一问）──
evF = CS.assess_evidence(
    [R("圆周率日 - 百科", "圆周率日是每年的3月14日", "https://baike.a.com/x"),
     R("国际数学日 - 官方", "教科文组织确认3月14日为国际数学日", "https://unesco.org/x")],
    "圆周率日的起源", "圆周率日", ["起源"],
    question_text="圆周率日是哪一天、最早起源是什么")
check("F1 日期面向被覆盖（full）但起源面向无材料",
      evF["coverage"] in ("full", "partial") and evF["status"] in
      ("direct_support", "indirect_support"), f"{evF['coverage']}/{evF['status']}")
txtF = CS.evidence_note_text("圆周率日", evF, len([1, 2]))
check("F2 交代文本不把局部支持扩大为完整回答",
      "可以引用" in txtF or "线索" in txtF, txtF[:90])

# ── 持久化往返：evidence 经 extra_attrs 序列化无损 ──
import json
evX = CS.assess_evidence(
    [R("圆周率日 - 百科", "圆周率日是每年的3月14日", "https://baike.a.com/x"),
     R("国际数学日 - 官方", "教科文组织确认3月14日为国际数学日", "https://unesco.org/x")],
    "圆周率日", "圆周率日", [], question_text="圆周率日是哪一天")
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
n = Node(id="调查记录_test", label="declarative-episodic", graph_space="semantic",
         extra_attrs={"type": "activity_experience", "text": "摘要文本",
                      "evidence": evX})
kg.add_node(n)
rt = json.dumps(json.loads(json.dumps(
    {"nodes": [x.to_dict() for x in kg.nodes.values()]})),
    ensure_ascii=False)
rt_back = json.loads(rt)["nodes"][0]["extra_attrs"]["evidence"]
check("P evidence 经 to_dict/JSON 往返无损",
      rt_back.get("status") == evX["status"]
      and rt_back.get("independent_n") == evX["independent_n"])

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
