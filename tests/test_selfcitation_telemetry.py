# -*- coding: utf-8 -*-
"""2026-11-11 "第12层"案三项修复回归：
① ledger 自引语排除（[E 指纹）② sts2 对局遥测流水 ③ 裁判 E4 禁令。
零生产数据（tempdir），零 LLM 调用。"""
import sys, os, json, tempfile
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

TMP = tempfile.mkdtemp(prefix="haru_sct_")
os.environ["FAS_LIVING_DATA_DIR"] = TMP

# ── ① citation_ledger：复述句不进证据清单 ────────────────
import citation_ledger as _cl
from graph_model import KnowledgeGraph
kg = KnowledgeGraph()
items = _cl.collect_items(kg, life_lines=[
    "下午打杀戮尖塔2打到第12层就停下 [E1]，感觉是无聊的临界点",   # 复述句
    "- 随意逛了逛：看到「AOSP 发布延迟」并读了正文",              # 真体验
], chat_rows=[{"user_input": "(主动)", "system_response": "打过12层"},
              {"user_input": "用户问：环形象征什么", "system_response": "生命循环"}])
texts = " ".join(str(i[1]) for i in items)
check("①a 带 [E 引用标的复述句被排除（life_lines 通道）",
      "第12层" not in texts)
check("①b 真实体验正常进账", "AOSP" in texts)
check("①c 她自己的主动表达行本就不入账（chat 通道）",
      "打过12层" not in texts)

# ── ② Activity 节点文本通道（extra_attrs.text 带 [E）────
import activities as ACT
_nid = "Activity_activity_review_洗白样本_1"
from graph_model import Node
import time as _tt
_created = _tt.strftime("%Y/%m/%d %H:%M:%S")
kg.add_node(Node(id=_nid, graph_space="episodic", created=_created,
                 extra_attrs={"text": "我把永生研究查了一遍 [E1]，结论存疑",
                              "type": "activity_experience",
                              "value": "medium"}))
kg.add_node(Node(id="Activity_activity_browse_真体验_2", graph_space="episodic",
                 created=_created,
                 extra_attrs={"text": "逛到折叠纸飞机世界纪录的讨论帖",
                              "type": "activity_experience",
                              "value": "high"}))
items2 = _cl.collect_items(kg, life_lines=[])
t2 = " ".join(str(i[1]) for i in items2)
check("② Activity 通道的复述句排除、真体验保留",
      "永生研究" not in t2 and "折叠纸飞机" in t2)

# ── ③ sts2 对局遥测流水：结算落一行 + 幂等不重记 ────────
ctx = {"config": {}, "kg": kg}
state = {}
res = {"result": "victory", "floor": 12.0, "run_id": "RUN_X",
       "reason": "self_stop", "steps": 42}
ACT._sts2_settle(ctx, state, res)
plp = os.path.join(TMP, "sts2_plays.jsonl")
lines = [json.loads(x) for x in open(plp, encoding="utf-8") if x.strip()] \
    if os.path.exists(plp) else []
check("③a 结算落对局流水（floor12/victory/原因/步数）",
      len(lines) == 1 and lines[0]["floor"] == 12.0
      and lines[0]["result"] == "victory"
      and lines[0]["quit_reason"] == "self_stop")
ACT._sts2_settle(ctx, state, res)          # 同结果重复结算（幂等吞）
lines2 = [json.loads(x) for x in open(plp, encoding="utf-8") if x.strip()]
check("③b 幂等重复结算不重复落流水", len(lines2) == 1)
ACT._sts2_settle(ctx, state, {"result": "defeat", "floor": 17.0,
                              "run_id": "RUN_X", "steps": 9})
lines3 = [json.loads(x) for x in open(plp, encoding="utf-8") if x.strip()]
check("③c 同存档续打的新结果正常落新行", len(lines3) == 2
      and lines3[1]["result"] == "defeat")

# ── ④ 裁判 prompt E4 禁令在位 ────────────────────────────
from expression_audit import _AUDIT_SYS
check("④a 裁判规则含自引语禁令",
      "自引语禁令" in _AUDIT_SYS and "自我洗白" in _AUDIT_SYS)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
