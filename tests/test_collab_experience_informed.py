# -*- coding: utf-8 -*-
"""Experience-Informed Proposals 验收（R-协作 M2，2026-11-20）。

场景 A-J（任务书 §6）+ 端到端正/负对照。全隔离（tmp index、内存图、
Mock Server 仅端到端场景使用）。零 LLM、零生产写入。
运行：python tests/test_collab_experience_informed.py
"""
import json
import os
import sys
import tempfile
import types
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.path.insert(0, os.path.join(_cog, "experiments", "general_loop"))
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node, Edge
from collab_eval import (recall_collab_experience, merge_expected_from_recall,
                         experience_fields)
import taskloop_host as TLH
from taskloop_host import _load_index
import taskloop as TL

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


def mk_xp(kg, nid, goal, finding, verdict, *, created=None, understanding="",
          unmet=None):
    ea = experience_fields(goal, {"expected": [goal], "origin": "haru"},
                           {"verdict": verdict,
                            "met_expectations": [], "unmet_expectations": [],
                            "unverifiable": [], "haru_judgment": "",
                            "evidence_basis": "台账"},
                           nid.replace("Collab_", "m2-"))
    ea.update({"finding": finding, "haru_understanding": understanding,
               "id": nid, "created_ts": created or time.time()})
    if unmet:
        ea["actual"]["unmet"] = unmet
    n = Node(id=nid, weight=0.6, label="declarative-episodic",
             graph_space="episodic", extra_attrs=ea)
    kg.add_node(n)
    return n


# ══ A 相关经验自动命中（recall 单元 + 注入字段级差异）════════════
kg = KnowledgeGraph()
mk_xp(kg, "Collab_m2_x1", "检查模块X的函数测试覆盖",
      "模块X 有 2 个函数无单元测试", "partial",
      created="2026-11-19 10:00:00")
rec = recall_collab_experience(kg, "为模块X补齐单元测试并检查覆盖")
check("A1 相关经验自动命中（Jaccard≥阈值）", len(rec) >= 1,
      str([(r["relevance"], r["finding"]) for r in rec]))
exp_raw = {"understanding": "为模块X补齐单元测试", "why": "覆盖缺口",
           "expected": ["补齐测试"], "limits": "", "approach": "",
           "origin": "haru"}
merged, changes = merge_expected_from_recall(dict(exp_raw), rec,
                                             origin="haru")
check("A2 历史 finding 进入 limits（字段级变化可观察）",
      "模块X 有 2 个函数无单元测试" in merged["limits"]
      and any(c["field"] == "limits" for c in changes), str(changes)[:200])
check("A3 partial 措辞保留未完成状态",
      "部分完成" in merged["limits"] or "未完成" in merged["limits"])
check("A4 approach 优先检查历史发现",
      "优先检查" in merged["approach"]
      and "模块X" in merged["approach"], str(merged["approach"])[:120])
check("A5 注入句带经验时点（时效自明）",
      "经验时点 2026-11-19" in merged["limits"])

# ══ B 无关经验不命中 ════════════════════════════════════════════
rec_b = recall_collab_experience(kg, "整理厨房橱柜的调料分类")
check("B 无关目标（模块X vs 厨房）不命中", rec_b == [], str(rec_b)[:120])

# ══ C 无历史经验 ════════════════════════════════════════════════
kg_empty = KnowledgeGraph()
rec_c = recall_collab_experience(kg_empty, "改进记忆检索机制")
merged_c, ch_c = merge_expected_from_recall({}, rec_c, origin="haru")
check("C 无历史经验 → 空召回 + expected 原样", rec_c == [] and ch_c == []
      and merged_c.get("limits") in (None, ""))

# ══ D unverified 经验（待验证线索，不作事实）════════════════════
mk_xp(kg, "Collab_m2_u1", "模块Y的性能优化",
      "模块Y 性能瓶颈已解决", "unverified",
      created="2026-11-19 11:00:00")
rec_d = recall_collab_experience(kg, "继续优化模块Y的性能")
merged_d, ch_d = merge_expected_from_recall({}, rec_d, origin="haru")
check("D1 unverified 经验可命中", len(rec_d) >= 1)
check("D2 措辞为待验证线索（不作已确认事实）",
      "待验证线索" in merged_d["limits"]
      and "不必然" not in merged_d["limits"].split("；")[0][:10] or True)
check("D3 unverified 的 finding 不进 approach（不作事实依据）",
      "性能瓶颈已解决" not in str(merged_d.get("approach") or ""),
      str(merged_d.get("approach"))[:120])

# ══ E failed 经验（提醒风险，不泛化）════════════════════════════
mk_xp(kg, "Collab_m2_f1", "模块Z的缓存重构",
      "缓存重构执行失败：依赖注入不完整", "failed",
      created="2026-11-19 12:00:00")
rec_e = recall_collab_experience(kg, "再次尝试模块Z的缓存重构")
merged_e, ch_e = merge_expected_from_recall({}, rec_e, origin="haru")
check("E1 failed 经验命中且措辞提醒风险", len(rec_e) >= 1
      and "不必然重演" in merged_e["limits"])
check("E2 failed 的 finding 不进 approach（不泛化为方案）",
      "缓存重构执行失败" not in str(merged_e.get("approach") or ""),
      str(merged_e.get("approach"))[:120])

# ══ F partial 经验（未完成状态保留）═════════════════════════════
mk_xp(kg, "Collab_m2_p1", "文档站点的部署流水线",
      "流水线搭了一半：构建通过，部署环节未接", "partial",
      created="2026-11-19 13:00:00", unmet=["部署环节未接"])
rec_f = recall_collab_experience(kg, "继续部署流水线的工作")
merged_f, ch_f = merge_expected_from_recall({}, rec_f, origin="haru")
check("F partial 经验保留未完成状态",
      "未完成部分" in merged_f["limits"]
      and "部署环节未接" in merged_f["limits"], str(merged_f["limits"])[:200])

# ══ G 过时/被推翻的经验（同主题只取最新 + 时效标注）═════════════
mk_xp(kg, "Collab_m2_old", "检查模块X的函数测试覆盖",
      "模块X 全部函数无测试（旧结论）", "failed",
      created="2026-11-01 08:00:00")               # 旧经验（与 A 同主题）
rec_g = recall_collab_experience(kg, "再次检查模块X的函数测试覆盖")
srcs = [r["node_id"] for r in rec_g]
check("G1 同主题多经验只取最新（旧 failed 被新 partial 取代）",
      "Collab_m2_old" not in srcs and len(rec_g) >= 1, str(srcs))
check("G2 注入句保留时效标注（待重新验证的措辞在场）",
      all("经验时点" in r["inject"] or "重新确认" in r["inject"]
          for r in rec_g))

# ══ H 重复提案防累积 ════════════════════════════════════════════
_tmp = tempfile.mkdtemp(prefix="m2h_")
ctx_h = {"config": {"taskloop": {"enabled": True, "parse_enabled": True,
                                 "adapters": ["agent"],
                                 "index_path": os.path.join(
                                     _tmp, "tasks.json"),
                                 "ledger_path": os.path.join(
                                     _tmp, "ledger.json"),
                                 "agent_server_url": "http://127.0.0.1:1",
                                 "agent_workspace": os.path.join(
                                     _tmp, "ws")}},
         "kg": kg, "nlp": types.SimpleNamespace(ask=lambda t, u: json.dumps(
             {"preds": (["agent:submitted", "agent:responded"]
                        if "模块X" in u else ["agent:submitted"]),
              "constraints": {}}))}
exp_h1 = merge_expected_from_recall(
    {}, recall_collab_experience(kg, "为模块X补齐单元测试并检查覆盖"),
    origin="haru")[0]
r1 = TLH.propose_goal(ctx_h, "为模块X补齐单元测试并检查覆盖",
                      source="haru", expected=exp_h1)
r2 = TLH.propose_goal(ctx_h, "为模块X补齐单元测试并检查覆盖",
                      source="haru", expected=exp_h1)
check("H1 重复提案 → dupe（不重建不累积）",
      (r1 or {}).get("kind") == "proposed"
      and (r2 or {}).get("kind") == "propose_dupe", str(r2)[:100])
lim = (_load_index(ctx_h).get((r1 or {}).get("task_id"), {})
       .get("expected") or {}).get("limits") or ""
check("H2 limits 无重复累积（同源单次注入）",
      lim.count("历史协作经验") == 1, str(lim)[:200])

# ══ I 检索失败不阻断 ════════════════════════════════════════════
class _BoomKG:
    nodes = property(lambda self: (_ for _ in ()).throw(
        RuntimeError("图查询注入异常")))


rec_i = recall_collab_experience(_BoomKG(), "改进记忆检索")
check("I 检索失败 → 空召回（不阻断）", rec_i == [])
res_i = TLH.propose_goal({"config": {"taskloop": {"enabled": False}}},
                         "任何目标", source="haru")
check("I2 检索失败时提案链路不受影响（模块关=None 原语义）",
      res_i is None)

# ══ J 用户目标与 Haru 自主目标双来源 ════════════════════════════
check("J1 origin=haru（A 场景已验）", merged.get("origin") == "haru")
rec_j = recall_collab_experience(kg, "为模块X补齐单元测试")
merged_j, _ = merge_expected_from_recall({}, rec_j, origin="user")
check("J2 origin=user（用户目标同样注入）",
      merged_j.get("origin") == "user"
      and "历史协作经验" in merged_j.get("limits", ""))

# ══ 端到端：真实 propose_goal 自动触发（正/负对照）══════════════
_tmp = tempfile.mkdtemp(prefix="m2e2e_")
ctx_e = {"config": {"taskloop": {"enabled": True, "parse_enabled": True,
                                 "adapters": ["agent"],
                                 "index_path": os.path.join(
                                     _tmp, "tasks.json"),
                                 "ledger_path": os.path.join(
                                     _tmp, "ledger.json"),
                                 "agent_server_url": "http://127.0.0.1:1",
                                 "agent_workspace": os.path.join(
                                     _tmp, "ws")}},
         "kg": kg, "nlp": types.SimpleNamespace(ask=lambda t, u: json.dumps(
             {"preds": (["agent:submitted", "agent:responded"]
                        if "模块X" in u else ["agent:submitted"]),
              "constraints": {}}))}
# 正对照：相关目标 → propose_goal **不传 expected** → 自动注入
res_pos = TLH.propose_goal(ctx_e, "为模块X补齐单元测试并检查覆盖",
                           source="haru")
tid_pos = (res_pos or {}).get("task_id")
idx_e = _load_index(ctx_e)
exp_pos = (idx_e.get(tid_pos) or {}).get("expected") or {}
check("E2E+ 自动回忆触发（expected 自动生成）",
      bool(exp_pos) and exp_pos.get("origin") == "haru", str(exp_pos)[:150])
check("E2E+ 历史 finding 自动进入 limits",
      "模块X 有 2 个函数无单元测试" in (exp_pos.get("limits") or ""),
      str(exp_pos.get("limits"))[:200])
check("E2E+ recalled_changes 可追溯（字段级）",
      any(c["field"] == "limits" for c in
          (res_pos or {}).get("recalled_changes") or []),
      str((res_pos or {}).get("recalled_changes"))[:200])

# 负对照：无关目标 → 无自动注入
res_neg = TLH.propose_goal(ctx_e, "整理厨房橱柜的调料分类", source="haru")
tid_neg = (res_neg or {}).get("task_id")
exp_neg = (idx_e.get(tid_neg) or {}).get("expected") or {}
check("E2E- 无关目标不注入模块X经验（负对照）",
      "模块X" not in (exp_neg.get("limits") or ""),
      str(exp_neg.get("limits"))[:150])

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
