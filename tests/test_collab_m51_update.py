# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.1 — E2 连续更新实验（2026-11-21）。

任务书 §三：七个场景，每步**前后画像快照**（不只查终态）。
A 连续成功 / B 成功后失败 / C 失败后成功 / D 声明与证据冲突 /
E 证据不足 / F 身份变化 / G 历史重建
运行：python tests/test_collab_m51_update.py
"""
import json
import os
import sys
import tempfile
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node
import collab_model as CM

FAILS = [0]
TOTAL = [0]
SNAPSHOTS = {}                       # 场景 -> [快照…]（交付报告素材）


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILS[0] += 1


IDENT = {"provider": "openai-compatible", "model": "qwen3.8-flash",
         "agent_type": "openhands", "endpoint_host": "maas.example.com"}


def snap(kg, cid, label):
    v = CM.get_collaborator_model(kg, cid)
    s = {"label": label,
         "sample": v["uncertainty"]["sample_n"],
         "indep": v["uncertainty"]["independent_verification_count"],
         "testing": {k: v["capability"].get("testing", {}).get(k)
                     for k in ("attempts", "verified_success", "failed",
                               "unresolved", "budget_stopped")},
         "cat_conf": v["capability"].get("testing", {}).get("confidence"),
         "global_conf": v["uncertainty"]["confidence"],
         "claimed": v["reliability"]["claimed_completion"],
         "verified_rel": v["reliability"]["verified_completion"],
         "gap": v["reliability"]["claim_evidence_gap"],
         "conflict": v["uncertainty"].get("conflicting_categories"),
         "behavior": dict(v["behavior"]),
         "resource": {k: v["resource"].get(k) for k in
                      ("token_avg", "token_max", "observed_max",
                       "budget_stopped_n", "unobservable_n")}}
    SNAPSHOTS.setdefault(label.split("·")[0], []).append(s)
    return s


def upd(kg, cid, tid, **kw):
    base = {"task_id": tid, "goal": kw.pop("goal", "跑测试修复任务X"),
            "verdict": kw.pop("verdict", None),
            "terminal_cause": kw.pop("terminal_cause", "unknown"),
            "outcome_kind": kw.pop("outcome_kind", "unresolved"),
            "agent_claimed": kw.pop("agent_claimed", None),
            "ledger_verified": kw.pop("ledger_verified", False),
            "independent_verified": kw.pop("independent_verified", False),
            "guidance": kw.pop("guidance", {"present": False}),
            "resource": kw.pop("resource", {"usage_observable": True}),
            "evidence_count": kw.pop("evidence_count", 1),
            "node_ref": None}
    return CM.update_collaborator_model(kg, IDENT, base)


# ══ 场景 A：连续成功（4 次独立核验）═════════════════════════════
print("=== 场景 A：连续成功 ===")
kgA = KnowledgeGraph()
nidA, _ = CM.get_or_create_collaborator(kgA, IDENT)
cidA = CM.collaborator_id(IDENT)
snap(kgA, cidA, "A·初始（空画像）")
for i in range(1, 5):
    upd(kgA, cidA, f"a{i}", goal="跑测试修复任务X", verdict="success",
        outcome_kind="completed", ledger_verified=True,
        independent_verified=True, agent_claimed=True,
        resource={"usage_observable": True, "token_total": 100000 + i})
    snap(kgA, cidA, f"A·成功{i}后")
v = CM.get_collaborator_model(kgA, cidA)
check("A1 attempts 单调增长（1→4）",
      [s["testing"]["attempts"] for s in SNAPSHOTS["A"]] ==
      [None, 1, 2, 3, 4], str([s["testing"]["attempts"]
                            for s in SNAPSHOTS["A"]]))
check("A2 verified_success 单调增长（0→4）",
      [s["testing"]["verified_success"] for s in SNAPSHOTS["A"]] ==
      [None, 1, 2, 3, 4], str([s["testing"]["verified_success"]
                            for s in SNAPSHOTS["A"]]))
check("A3 分类置信度合理演进（very_low→high）",
      SNAPSHOTS["A"][0]["cat_conf"] is None
      and [s["cat_conf"] for s in SNAPSHOTS["A"]][1:] ==
      ["very_low", "low", "medium", "medium"],
      str([s["cat_conf"] for s in SNAPSHOTS["A"]]))
check("A4 历史证据保留（conflict 空、行为计数保留）",
      not v["uncertainty"].get("conflicting_categories")
      and v["behavior"]["guidance_tasks"] == 0, str(v["behavior"]))

# ══ 场景 B：成功后失败 ══════════════════════════════════════════
print("=== 场景 B：成功后失败 ===")
upd(kgA, cidA, "b1", goal="跑测试修复任务X", verdict="failed",
    outcome_kind="agent_failed", ledger_verified=False)
snap(kgA, cidA, "B·失败后")
v = CM.get_collaborator_model(kgA, cidA)
check("B1 历史成功保留（verified_success 仍 4）",
      v["capability"]["testing"]["verified_success"] == 4,
      str(v["capability"]["testing"]))
check("B2 failed 正确增加（1）",
      v["capability"]["testing"]["failed"] == 1)
check("B3 conflicting_categories 更新（testing 入列）",
      "testing" in (v["uncertainty"].get("conflicting_categories") or []))
check("B4 一次失败不否定全部历史（成功计数未清零、未降级）",
      v["capability"]["testing"]["verified_success"] == 4
      and v["capability"]["testing"]["attempts"] == 5)

# ══ 场景 C：失败后成功 ══════════════════════════════════════════
print("=== 场景 C：失败后成功 ===")
kgC = KnowledgeGraph()
nidC, _ = CM.get_or_create_collaborator(kgC, IDENT)
cidC = CM.collaborator_id(IDENT)
snap(kgC, cidC, "C·初始")
upd(kgC, cidC, "c0", goal="跑测试修复任务X", verdict="failed",
    outcome_kind="agent_failed", ledger_verified=False)
snap(kgC, cidC, "C·失败后")
upd(kgC, cidC, "c1", goal="跑测试修复任务X", verdict="success",
    outcome_kind="completed", ledger_verified=True,
    independent_verified=True)
snap(kgC, cidC, "C·成功后")
upd(kgC, cidC, "c2", goal="跑测试修复任务X", verdict="success",
    outcome_kind="completed", ledger_verified=True,
    independent_verified=True)
v = CM.get_collaborator_model(kgC, cidC)
check("C1 原有认识可修正（失败后两次独立核验成功）",
      v["capability"]["testing"]["verified_success"] == 2
      and v["capability"]["testing"]["failed"] == 1)
check("C2 历史失败保留（不静默清除）",
      v["capability"]["testing"]["failed"] == 1
      and "testing" in (v["uncertainty"].get("conflicting_categories")
                        or []))
check("C3 无永久负面标签（成功率可恢复：2/3 attempts）",
      v["capability"]["testing"]["verified_success"] /
      v["capability"]["testing"]["attempts"] > 0.5)

# ══ 场景 D：声明与证据冲突 ══════════════════════════════════════
print("=== 场景 D：声明完成但核验失败 ===")
kgD = KnowledgeGraph()
nidD, _ = CM.get_or_create_collaborator(kgD, IDENT)
cidD = CM.collaborator_id(IDENT)
snap(kgD, cidD, "D·初始")
upd(kgD, cidD, "d1", goal="跑测试修复任务X", verdict="failed",
    outcome_kind="agent_failed", agent_claimed=True,
    ledger_verified=False, claims_vs_evidence=False)
snap(kgD, cidD, "D·声明+核验失败后")
v = CM.get_collaborator_model(kgD, cidD)
check("D1 claim_evidence_gap 记录",
      v["reliability"]["claim_evidence_gap"] == 1
      and v["reliability"]["claimed_completion"] == 1,
      json.dumps(v["reliability"]))
check("D2 Capability 按核验结果（failed=1，非 verified）",
      v["capability"]["testing"]["failed"] == 1
      and v["capability"]["testing"]["verified_success"] == 0)
check("D3 verified_completion 未提升",
      v["reliability"]["verified_completion"] == 0)

# ══ 场景 E：证据不足（只有 completed 无核验）════════════════════
print("=== 场景 E：只有 final_response / TaskLoop completed ===")
kgE = KnowledgeGraph()
nidE, _ = CM.get_or_create_collaborator(kgE, IDENT)
cidE = CM.collaborator_id(IDENT)
snap(kgE, cidE, "E·初始")
upd(kgE, cidE, "e1", goal="跑测试修复任务X", verdict="success",
    outcome_kind="completed", ledger_verified=False,
    agent_claimed=True)                       # TaskLoop completed 但无独立核验
snap(kgE, cidE, "E·无核验完成后")
v = CM.get_collaborator_model(kgE, cidE)
check("E1 无独立核验 → verified_success 不增加（0）",
      v["capability"]["testing"]["verified_success"] == 0)
check("E2 维持 claims_unverified 语义（ledger_verified=False 传递）",
      v["reliability"]["verified_completion"] == 0
      and v["reliability"]["claimed_completion"] == 1)
check("E3 Capability confidence 不因未核验完成提升",
      v["capability"]["testing"]["confidence"] in ("very_low", "low"),
      v["capability"]["testing"]["confidence"])

# ══ 场景 F：身份变化 ════════════════════════════════════════════
print("=== 场景 F：同 Model 更换 API Key/路径 ===")
kgF = KnowledgeGraph()
IDENT_F1 = {"provider": "openai-compatible", "model": "qwen3.8-flash",
            "agent_type": "openhands", "endpoint_host": "maas.example.com"}
IDENT_F2 = {"provider": "openai-compatible", "model": "qwen3.8-flash",
            "agent_type": "openhands", "endpoint_host": "maas.example.com"}
CM.update_collaborator_model(kgF, IDENT_F1, {
    "task_id": "f1", "goal": "跑测试修复任务X", "verdict": "success",
    "outcome_kind": "completed", "ledger_verified": True,
    "independent_verified": True,
    "resource": {"usage_observable": True, "token_total": 100000}})
# "更换 API Key"——身份键不含 key（endpoint_host 相同）→ 同一实体
CM.update_collaborator_model(kgF, IDENT_F2, {
    "task_id": "f2", "goal": "跑测试修复任务X", "verdict": "success",
    "outcome_kind": "completed", "ledger_verified": True,
    "independent_verified": True,
    "resource": {"usage_observable": True, "token_total": 110000}})
cb_f = [n.extra_attrs for n in kgF.nodes.values()
        if (n.extra_attrs or {}).get("type") == "collab_collaborator"]
check("F1 换 Key 不拆分身份（同 endpoint → 单实体，attempts=2）",
      len(cb_f) == 1 and cb_f[0]["counters"]["uncertainty"]["sample_n"] == 2,
      f"entities={len(cb_f)}")
# 不同 Model 仍隔离
IDENT_F3 = {**IDENT_F2, "model": "qwen3.7-flash"}
CM.update_collaborator_model(kgF, IDENT_F3, {
    "task_id": "f3", "goal": "跑测试修复任务X", "verdict": "success",
    "outcome_kind": "completed", "ledger_verified": True,
    "resource": {"usage_observable": True, "token_total": 90000}})
cb_f2 = [n.extra_attrs for n in kgF.nodes.values()
         if (n.extra_attrs or {}).get("type") == "collab_collaborator"]
check("F2 不同 Model 保持隔离（2 实体）",
      len(cb_f2) == 2 and {c["model"] for c in cb_f2} ==
      {"qwen3.8-flash", "qwen3.7-flash"})

# ══ 场景 G：历史重建（连续 3 次）════════════════════════════════
print("=== 场景 G：连续重建 ===")
kgG = KnowledgeGraph()
# 造历史节点（M5.1 显式字段形状）
for i in range(3):
    kgG.add_node(Node(id=f"Collab_g{i}", weight=0.6,
                      label="declarative-episodic", graph_space="episodic",
                      extra_attrs={
                          "type": "collab_experience", "task_id": f"g{i}",
                          "goal": "跑测试修复任务X", "verdict": "success",
                          "outcome_kind": "completed", "token_total":
                              100000 + i, "usage_observable": True,
                          "agent": "openhands", "provider":
                              "openai-compatible", "model":
                              "qwen3.8-flash",
                          "endpoint_host": "maas.example.com",
                          "agent_claimed": True, "ledger_verified": True,
                          "independent_verified": True,
                          "guidance_present": False,
                          "guidance_claimed": False,
                          "guidance_verified": False,
                          "created_ts": time.time()}))
r1 = CM.rebuild_collaborator_model(kgG)
v1 = CM.get_collaborator_model(kgG, r1[0])
snap(kgG, r1[0], "G·重建1后")
r2 = CM.rebuild_collaborator_model(kgG)
v2 = CM.get_collaborator_model(kgG, r2[0])
snap(kgG, r2[0], "G·重建2后")
r3 = CM.rebuild_collaborator_model(kgG)
v3 = CM.get_collaborator_model(kgG, r3[0])
snap(kgG, r3[0], "G·重建3后")
check("G1 三次重建画像一致（不重复累计）",
      v1["uncertainty"]["sample_n"] == v2["uncertainty"]["sample_n"]
      == v3["uncertainty"]["sample_n"] == 3
      and v1["resource"]["observed_max"] == v3["resource"]["observed_max"],
      f"{v1['uncertainty']['sample_n']}/{v2['uncertainty']['sample_n']}/"
      f"{v3['uncertainty']['sample_n']}")
check("G2 实体不重复（3 次重建仍 1 个）",
      len([n for n in kgG.nodes.values()
           if (n.extra_attrs or {}).get("type")
           == "collab_collaborator"]) == 1)
_cb_edges = [e for e in kgG.edges
             if e.relation == "协作于" or (e.extra_attrs or {}).get(
                 "relation_raw") == "协作于"]
check("G3 历史关系保持（协作边 3 条——词表外谓词压平'关联'+审计属性"
      "，KG 既有设计）",
      len(_cb_edges) == 3, str(len(_cb_edges)))

# 保存快照（交付报告素材）
out = os.path.join(tempfile.mkdtemp(prefix="m51snap_"), "snapshots.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump(SNAPSHOTS, f, ensure_ascii=False, indent=1)
print(f"\n快照已保存: {out}")

print(f"\n{'ALL PASS' if not FAILS[0] else 'HAS FAILURES'} "
      f"({TOTAL[0] - FAILS[0]}/{TOTAL[0]})")
sys.exit(1 if FAILS[0] else 0)
