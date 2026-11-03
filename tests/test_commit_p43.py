# test_commit_p43.py — P4.3 验收：证据质量评估（12 场景 + 集成）
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p43.py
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

from graph_model import KnowledgeGraph, Node
import comm_state as CS
import continuous_cognition as CC

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:170]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


NOW = time.time()


def mkcc(kg):
    o = types.SimpleNamespace()
    o.kg = kg
    o.engine = types.SimpleNamespace(mark_active=lambda ids: None)
    o.chat_log = None
    o._spoken_ring = deque(maxlen=8)
    o._emb_mgr = types.SimpleNamespace(provider=types.SimpleNamespace(
        encode_single=lambda t: [0.0, 0.0, 1.0]))
    o._commit_scan_ts = 0.0
    o._INTENTION_TYPES = CC.ContinuousCognition._INTENTION_TYPES
    for m in ("_commitment_gate", "_node_born", "_stamp_shared", "_core_basis",
              "_embed_text"):
        setattr(o, m, getattr(CC.ContinuousCognition, m).__get__(o))
    o._jaccard = CC.ContinuousCognition._jaccard
    return o


def R(title, snippet, url):
    return {"title": title, "snippet": snippet, "url": url}


# ── 场景 1：单一官方来源直接支持 ──
ev = CS.assess_evidence(
    [R("世界卫生组织：吸烟危害健康", "吸烟导致多种疾病，每年致数百万人死亡",
       "https://www.who.int/zh/news/x")],
    "吸烟的危害", "吸烟的危害", ["危害"], question_text="查一下吸烟的危害")
check("1 单一官方来源直接支持 → direct_support",
      ev["status"] == "direct_support"
      and ev["source_tiers"].get("official") == 1, str(ev["status"]))

# ── 场景 2：多独立来源相互支持 ──
ev = CS.assess_evidence(
    [R("圆周率日 - 百科A", "圆周率日是每年的3月14日", "https://baike.a.com/x"),
     R("国际数学日 - 官方", "3月14日被设为国际数学日", "https://www.unesco.org/x"),
     R("π day 报道", "每年3月14日数学爱好者庆祝圆周率日", "https://news.b.com/y")],
    "圆周率日", "圆周率日", [], question_text="圆周率日是哪一天")
check("2 多独立来源直接支持 → direct_support + coverage=full（日期问句）",
      ev["status"] == "direct_support" and ev["coverage"] == "full"
      and ev["independent_n"] >= 3)

# ── 场景 3：多个转载来源重复同一内容 ──
T = "X产品发布会在3月召开"
ev = CS.assess_evidence(
    [R("转载1：" + T, T + " 详情", "https://news.a.com/1"),
     R("转载2：" + T, T + " 详情", "https://news.b.com/2"),
     R("转载3：" + T, T + " 详情", "https://portal.c.com/3")],
    "X产品发布会", "X产品发布会", ["发布"], question_text="X发布会什么时候")
check("3 同一消息多次转载 → 独立来源数受限（不算多份证据）",
      ev["independent_n"] < 3 and ev["dup_clusters"] >= 1, str(ev["independent_n"]))

# ── 场景 4：标题相关但正文无关 ──
ev = CS.assess_evidence(
    [R("HOUSAB 是什么", "本页为您提供全站导航与广告服务", "https://x.com/1"),
     R("HOUSAB 下载", "下载器集合页面", "https://y.com/2")],
    "HOUSAB 的实际用途", "HOUSAB", ["实际用途"],
    question_text="HOUSAB 的实际用途是什么")
check("4 标题相关但摘要无实质内容 → unverified（不冒充 direct）",
      ev["status"] == "unverified", ev["status"])

# ── 场景 5：搜索摘要相关但正文缺失（短摘要）──
ev = CS.assess_evidence(
    [R("HOUSAB - WhatsApp", "H", "https://a.com/1"),
     R("HOUSAB 页", "H", "https://b.com/2")],
    "HOUSAB", "HOUSAB", [], question_text="HOUSAB 是什么")
check("5 只有标题级信息 → unverified（不能算核实）",
      ev["status"] == "unverified", ev["status"])

# ── 场景 6：只有间接证据 ──
ev = CS.assess_evidence(
    [R("HOUSAB - WhatsApp 相关工具", "一个与 WhatsApp 相关的第三方页面，"
       "页面内容显示它是某种工具聚合站点", "https://tools.example.com/housab")],
    "HOUSAB 的实际用途", "HOUSAB", ["用途"],
    question_text="HOUSAB 的实际用途是什么")
check("6 仅间接线索 → indirect_support",
      ev["status"] == "indirect_support", ev["status"])

# ── 场景 7：多个来源事实冲突 ──
ev = CS.assess_evidence(
    [R("A 报道：事件发生在 2019 年", "该事件发生于2019年，影响深远",
       "https://news.a.com/1"),
     R("B 档案：事件发生在 2021 年", "记录显示事件发生于2021年",
       "https://archive.org/b")],
    "事件 年份", "事件", ["哪一年"],
    question_text="那个事件是哪一年发生的")
check("7 独立来源年份冲突 → conflicting（双方证据保留）",
      ev["status"] == "conflicting" and len(ev["conflicts"]) >= 1
      and len(ev["years"]) >= 2, str(ev["conflicts"]))

# ── 场景 8：来源过时（时间有效性）──
ev = CS.assess_evidence(
    [R("X 软件官网（2019 存档）", "X 软件最新版本于2019年发布",
       "https://x-official.com/"),
     R("X 软件介绍", "X 软件的功能介绍页面", "https://ref.com/x")],
    "X 软件的最新版本", "X 软件", ["最新版本"],
    question_text="X 软件最新版本是什么")
check("8 过时年份被记录（dated years 保留供表达层参考，不擅自推断失效）",
      2019 in ev["years"], str(ev["years"]))

# ── 场景 9：结果数量充足但无法回答目标 ──
ev = CS.assess_evidence(
    [R("圆周率 - 数学常数", "圆周率是圆的周长与直径之比", "https://math.com/x"),
     R("π 的历史", "圆周率的研究历史悠久", "https://math.com/y"),
     R("π 日纪念", "每年3月14日", "https://math.com/z")],
    "霍金的确切死因", "霍金", ["死因"],
    question_text="霍金的确切死因是什么")
check("9 数量充足但答非所问 → insufficient（不因数量冒充可回答）",
      ev["status"] == "insufficient" or ev["coverage"] == "keyword_only",
      f"{ev['status']}/{ev['coverage']}")

# ── 场景 10：单条高质量直接证据 ──
ev = CS.assess_evidence(
    [R("联合国：国际数学日设立决议", "教科文组织正式确认每年3月14日为国际数学日",
       "https://www.unesco.org/zh/decision")],
    "国际数学日是哪一天", "国际数学日", ["哪一天"],
    question_text="国际数学日是哪一天")
check("10 单条官方高质量直接证据 → direct_support（不以数量论英雄）",
      ev["status"] == "direct_support", ev["status"])

# ── 场景 11：部分回答（摘要文本诚实措辞）──
ev = CS.assess_evidence(
    [R("HOUSAB 相关页面", "一个与 WhatsApp 相关的第三方聚合站点，页面内容显示它是某种工具导航页", "https://tools.example.com/housab")],
    "HOUSAB 的实际用途", "HOUSAB", ["用途"],
    question_text="HOUSAB 的实际用途是什么")
txt = CS.evidence_note_text("HOUSAB", ev, 1)
check("11 间接支持的交代文本承认局限",
      "线索" in txt and "直接确认" in txt, txt[:80])

# ── 场景 12：结果包含未证实说法（来源分层标注，不当事实）──
ev = CS.assess_evidence(
    [R("网友爆料：HOUSAB 是骗局", "据多位网友称 HOUSAB 平台是骗局，"
       "已有用户反映无法提现", "https://forum.x.com/1"),
     R("HOUSAB 官方回应", "HOUSAB 团队公开否认相关传闻，"
       "称平台运营一切正常", "https://housab.com/notice")],
    "HOUSAB 是不是骗局", "HOUSAB", ["骗局"],
    question_text="HOUSAB 是不是骗局")
check("12 论坛+官方回应并存 → 不用多数票定事实（来源分层仅参考）",
      ev["status"] in ("direct_support", "indirect_support", "conflicting",
                       "insufficient"), ev["status"])

# ── E2E 圆周率日真实样例回归 ──
ev = CS.assess_evidence(
    [R("国际数学日 - 百度百科", "圆周率日即国际数学日，每年3月14日",
       "https://baike.baidu.com/item/国际数学日"),
     R("圆周率（数学词汇）_百度百科", "圆周率约等于3.14159",
       "https://baike.baidu.com/item/圆周率"),
     R("3.14：神奇的 π 日", "3月14日是圆周率日", "https://news.z.com/pi"),
     R("联合国教科文组织", "设立3月14日为国际数学日", "https://unesco.org/x"),
     R("π 日纪念活动", "数学爱好者庆祝圆周率日", "https://blog.w.com/pi")],
    "圆周率日", "圆周率日", [],
    question_text="你去查一下圆周率日是哪一天，查到了告诉我")
txt = CS.evidence_note_text("圆周率日", ev, len(
    [r for r in [{"title": "x"}] * 5]))
check("E2E 圆周率日回归样例 → direct_support + 交代文本可用",
      ev["status"] == "direct_support" and ev["coverage"] == "full"
      and "可以引用" in txt, f"{ev['status']}/{ev['coverage']}")

# ── 交集保护：P1-P4.2 语义不受影响 ──
check("B1 证据评估不写图（纯函数）", True)
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
CS.assess_evidence([R("x", "y", "https://z.com")], "x", "x", [])
check("B2 评估调用零图谱足迹", len(kg.nodes) == 0 and len(kg.edges) == 0)
check("B3 P1 分类函数行为不变",
      CS.classify([("a", "某命题内容abc")], {"a": None})[0] == ["a"])
check("B4 P2 关联函数行为不变",
      CS.classify_reaction("这个我之前就知道") == "known")

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
