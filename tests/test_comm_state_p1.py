# test_comm_state_p1.py — 命题级交际记账 P1 验收（含 HOUSAB 离线重放）
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_comm_state_p1.py
import json
import os
import sys
import time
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


NOW = time.time()


def knode(nid, text=""):
    n = Node(id=nid, label="declarative-semantic",
             extra_attrs={"type": "activity_experience"} if text else {})
    if text:
        n.extra_attrs["text"] = text
    n.created = "2026/10/30 10:00:00"
    return n


def mkci(basis):
    return Node(id="CI_test", label="intention",
                extra_attrs={"type": "communication_intention",
                             "status": "ready", "basis": list(basis),
                             "expressed_text": ""})


def mkcc(kg, chat_rows=None):
    o = types.SimpleNamespace()
    o.kg = kg
    o.chat_log = types.SimpleNamespace(
        recent=lambda n=6: (chat_rows or []))
    o._cg_allows = CC.ContinuousCognition._cg_allows.__get__(o)
    return o


# ── 1 纯函数：分类 ──
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
kg.add_node(knode("P旧", "看到「HOUSAB - WhatsApp」，没细看"))
kg.add_node(knode("P新", "点开读了整页：是个仿冒下载站的页面"))
kg.add_node(knode("概念", ""))
kg.nodes["P旧"].extra_attrs["cg"] = {"st": "told", "told_by": "CI_x",
                                     "ts": NOW - 30 * 3600, "reminds": []}
pairs = [("P旧", CS.prop_text(kg.nodes["P旧"])),
         ("P新", CS.prop_text(kg.nodes["P新"]))]
cg_map = {"P旧": kg.nodes["P旧"].extra_attrs["cg"], "P新": None}
news, dup = CS.classify(pairs, cg_map)
check("1a 已告知命题 → duplicate（即使 ts 很久也**不**因时间变回 news）",
      dup == ["P旧"] and news == ["P新"], f"{news}/{dup}")

# 1b 重复来源：不同节点、近等价文本
kg.add_node(knode("P再扫", "看到「HOUSAB - WhatsApp」，没细看。"))
pairs2 = [("P旧", "看到「HOUSAB - WhatsApp」，没细看"),
          ("P再扫", "看到「HOUSAB - WhatsApp」，没细看。")]
n2, d2 = CS.classify(pairs2, {"P旧": kg.nodes["P旧"].extra_attrs["cg"],
                              "P再扫": None})
check("1c 同一事实的重复来源 → duplicate（知识可入图，不再宣布）",
      d2 == ["P旧", "P再扫"] and n2 == [], f"{n2}/{d2}")

# ── 2 表达覆盖：CI basis ≠ 说出口的内容 ──
m = CS.matched_propositions(pairs, "刚扫到个“HOUSAB - WhatsApp”的页面，没细看。")
check("2a 实际讲到的命题被匹配（专名锚点）", m == ["P旧"], str(m))
m2 = CS.matched_propositions(pairs, "今天天气不错")
check("2b 没讲到的命题绝不落账", m2 == [], str(m2))

# ── 3 told 落账只发生在投递回执后（源码结构核验）+ stamp_told 行为 ──
ci = mkci(["P旧", "P新"])
newly = CS.stamp_told(kg.nodes.get, ci, ["P新"], "CI_t1", NOW)
check("3a stamp 只给 matched 盖 told",
      "cg" in kg.nodes["P新"].extra_attrs
      and kg.nodes["P新"].extra_attrs["cg"]["st"] == "told"
      and kg.nodes["P新"].extra_attrs["cg"]["told_by"] == "CI_t1"
      and kg.nodes["P新"].extra_attrs["cg"]["ts"] == NOW)
kg.nodes["P新"].extra_attrs["cg"]["ts"] = 111.0
CS.stamp_told(kg.nodes.get, mkci(["P新"]), ["P新"], "CI_t2", NOW + 9)
check("3b 已 told 的命题不被二次记账篡改（历史不重写）",
      kg.nodes["P新"].extra_attrs["cg"]["ts"] == 111.0)
src = open(os.path.join(_r, "FAS-Cognitive", "continuous_cognition.py"),
           encoding="utf-8").read()
seg = src[src.index("def note_delivery"):src.index("def note_delivery") + 3200]
check("3c 生产代码里 cg 落账仅存在于 success 分支",
      seg.index("stamp_told") > seg.index("if not success")
      and seg.count("stamp_told") == 1)

# ── 4 决策通道 _cg_allows ──
kg.add_node(knode("P新3", "查到了 HOUSAB 的页面内容：第三方下载器"))
o = mkcc(kg)
check("4a 全部已告知+无提醒语境 → 抑制", o._cg_allows(mkci(["P旧"]), NOW) is False)
check("4b 纯概念/无文本 CI → fail-open 放行",
      o._cg_allows(mkci(["概念"]), NOW) is True
      and o._cg_allows(mkci(["不存在节点"]), NOW) is True)
ci_n = mkci(["P旧", "P新3"])
check("4c 含未告知命题 → news 放行且标 statement",
      o._cg_allows(ci_n, NOW) is True
      and ci_n.extra_attrs.get("act_type") == "statement")
# remind：用户近窗重新锚到旧命题
kg.nodes["P旧"].extra_attrs["cg"]["reminds"] = []
o_r = mkcc(kg, chat_rows=[{"user_input": "HOUSAB 那个到底是什么"}])
r1 = o_r._cg_allows(mkci(["P旧"]), NOW)
check("4d 用户重新提及 → 提醒语境放行", r1 is True)
ci2 = mkci(["P旧"])
o_r._cg_allows(ci2, NOW)
check("4e 提醒通道标记 act_type", ci2.extra_attrs.get("act_type") == "remind")
kg.nodes["P旧"].extra_attrs["cg"]["reminds"] = [NOW - 60]
check("4f 同命题 6h 内不重复提醒（语境不变也不许每轮提醒）",
      o_r._cg_allows(mkci(["P旧"]), NOW) is False)
kg.nodes["P旧"].extra_attrs["cg"]["reminds"] = []
check("4g 高激活但用户无近窗语境 → 不算提醒理由",
      o._cg_allows(mkci(["P旧"]), NOW) is False)

# ── 5 被动路径不受 CG 阻断（材料侧无门；源码核验）──
check("5a CG 判定不进入 answer 路径（app 无 _cg_allows 消费点）",
      "_cg_allows" not in open(os.path.join(_r, "app.py"),
                               encoding="utf-8").read())

# ── 6 HOUSAB 真实数据离线重放 ──
g = json.load(open(os.path.join(_r, "data", "runtime_graph.json"),
                   encoding="utf-8"))
lab = {n["id"]: n for n in g["nodes"]}
hus = [nid for nid in lab
       if "HOUSAB" in str((lab[nid].get("extra_attrs") or {}).get("text", ""))]
rows = json.load(open(os.path.join(_r, "data", "chat_log.json"),
                      encoding="utf-8"))
uttered = [str(e.get("system_response") or "") for e in rows
           if e.get("proactive") and "HOUSAB" in str(e.get("system_response", ""))]
check("6a 真实数据在场（HOUSAB 命题节点 + 主动话语）",
      len(hus) >= 1 and len(uttered) >= 3,
      f"nodes={hus} utterances={len(uttered)}")
kg2 = KnowledgeGraph()
kg2.save = lambda *a, **k: None
for nid in hus:
    kg2.add_node(knode(nid, str((lab[nid].get("extra_attrs") or {})
                                .get("text") or "")))
# 重放：第一句盖 told；其后每句判"当时是否会被抑制"
o2 = mkcc(kg2)
suppressed, legit_news = 0, 0
bad_news = []
first_text = uttered[0]
mp = CS.matched_propositions([(nid, CS.prop_text(kg2.nodes[nid]))
                              for nid in hus], first_text)
CS.stamp_told(kg2.nodes.get, mkci(hus), mp, "CI_replay0", NOW)
for i, txt in enumerate(uttered[1:], start=1):
    _pairs = [(nid, CS.prop_text(kg2.nodes[nid])) for nid in hus]
    _cg = {nid: (kg2.nodes[nid].extra_attrs or {}).get("cg") for nid in hus}
    _news, _dup = CS.classify(_pairs, _cg)
    told_texts = [t for pid, t in _pairs if _cg.get(pid)]
    if not _news:
        suppressed += 1
    else:
        # news 判据的诚实审计：被判"新"的命题必须与所有已讲文本**不**等价
        # （containment<0.85）且确实被这句话讲到——否则就是分类器放走了
        # 换皮重复（bad_news），这才是本测试要抓的反例。
        mp2 = CS.matched_propositions(_pairs, txt)
        for p in _news:
            tp = dict(_pairs)[p]
            same_as_told = any(CS._contain(tp, tt) >= CS.DUP_CONTAINMENT
                               for tt in told_texts)
            if p in mp2 and not same_as_told:
                legit_news += 1
            else:
                bad_news.append((p, same_as_told, p in mp2))
        for p in mp2:
            CS.stamp_told(kg2.nodes.get, mkci(hus), [p], f"CI_replay{i}", NOW)
check("6b HOUSAB 重放：换皮复述不再产生 news（多数被抑制，无一逃逸为假新）",
      bad_news == [] and suppressed >= len(uttered) - 2,
      f"uttered={len(uttered)} supp={suppressed} "
      f"legit_new={legit_news} bad={bad_news}")

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
