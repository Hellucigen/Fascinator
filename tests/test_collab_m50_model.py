# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.0 — 协作者认知模型验收（2026-11-21）。

任务书 §八 20 场景（Mock/离线，零 LLM、零真实 Token、零生产写入）：
  A 身份：1 首次创建 / 2 重复幂等 / 3 不同 Model 隔离 / 4 缺身份 unknown
  B 迁移：5 历史经验重建 / 6 未知身份处理 / 7 多节点不重复计数 /
         19 重建可重复
  C 更新：8 独立核验成功→Capability / 9 自述不算强证据 /
         10 unresolved≠failed / 11 budget_stopped≠失败 /
         12 usage 不可观测 / 14 重复回调幂等 / 15 新旧冲突保留 /
         16 低样本置信度 / 17 类别独立统计 / 13 指导采纳与执行分离
  D 集成：18 propose_goal 检索画像 / 20 不绕过默认预算
运行：python tests/test_collab_m50_model.py
"""
import json
import logging
import os
import sys
import tempfile
import threading
import time
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node, Edge
import collab_model as CM
import collab_eval
import taskloop_host as TLH
from taskloop_host import _load_index, DEFAULT_TOKENS_CAP

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


IDENT_QWEN = {"provider": "openai-compatible", "model": "qwen3.8-flash",
              "agent_type": "openhands",
              "endpoint_host": "maas.qianwenaiapi.com"}

# ══ A 身份 ══════════════════════════════════════════════════════
kg = KnowledgeGraph()
nid1, created1 = CM.get_or_create_collaborator(kg, IDENT_QWEN)
check("1 首次协作者创建（semantic 实体 + 身份字段）",
      created1 and nid1 in kg.nodes
      and kg.nodes[nid1].extra_attrs.get("type") == "collab_collaborator"
      and kg.nodes[nid1].graph_space == "semantic", f"{nid1}/{created1}")
nid2, created2 = CM.get_or_create_collaborator(kg, IDENT_QWEN)
check("2 相同身份重复创建 → 幂等（同节点不新建）",
      not created2 and nid1 == nid2)
IDENT_OTHER = {**IDENT_QWEN, "model": "qwen3.7-flash"}
nid3, created3 = CM.get_or_create_collaborator(kg, IDENT_OTHER)
check("3 不同 Model 身份隔离（不无条件合并）",
      created3 and nid3 != nid1)

# 4 缺少身份 → unknown（不猜测）
kg_u = KnowledgeGraph()
ident_u = CM.identity_from_env_state({})
nid_u, _ = CM.get_or_create_collaborator(kg_u, ident_u)
view_u = CM.get_collaborator_model(kg_u, CM.collaborator_id(ident_u))
check("4 缺少身份信息 → provider/model=unknown（如实记录）",
      view_u["provider"] == "unknown" and view_u["model"] == "unknown"
      and view_u["agent_type"] == "openhands",
      json.dumps({k: view_u[k] for k in ("provider", "model")}))
check("4b 身份提取不含密钥（endpoint 只有 host）",
      CM.identity_from_env_state({"agent_settings": {"llm": {
          "model": "openai/qwen3.8-flash",
          "base_url": "https://maas.qianwenaiapi.com/compatible-mode/v1",
          "api_key": "sk-secret-no-store"}}}) == {
          "provider": "openai-compatible", "model": "qwen3.8-flash",
          "agent_type": "openhands",
          "endpoint_host": "maas.qianwenaiapi.com"})

# ══ B 历史迁移 ══════════════════════════════════════════════════
kg_h = KnowledgeGraph()
# 历史经验：3 个任务（其中一个 task 多节点：experience+ao+feedback）
hist = [
    ("t1", "修复模块A并跑测试", "success", "completed", 120000, True,
     "openhands"),
    ("t2", "修复模块A并跑测试", "unresolved", "budget_stopped", 300000,
     True, "openhands"),
    ("t3", "配置生产环境", "failed", "agent_failed", 40000, False,
     "openhands"),
]
for tid, goal, verdict, okind, tok, obs, agent in hist:
    kg_h.add_node(Node(id=f"Collab_{tid}", weight=0.6,
                       label="declarative-episodic",
                       graph_space="episodic",
                       extra_attrs={"type": "collab_experience",
                                    "task_id": tid, "goal": goal,
                                    "verdict": verdict,
                                    "outcome_kind": okind,
                                    "token_total": tok,
                                    "agent_tokens": tok,
                                    "usage_observable": obs,
                                    "agent": agent,
                                    "created_ts": time.time()}))
# t1 附加 ao + feedback 节点（多节点关联同一任务——不重复计数）
kg_h.add_node(Node(id="Collab_ao_t1", weight=0.6,
                   label="declarative-episodic", graph_space="episodic",
                   extra_attrs={"type": "collab_action_outcome",
                                "task_id": "t1", "goal": "修复模块A并跑测试",
                                "guidance_effect": "effective"}))
kg_h.add_node(Node(id="Collab_fb_t1", weight=0.6,
                   label="declarative-episodic", graph_space="episodic",
                   extra_attrs={"type": "collab_reasoning_feedback",
                                "task_id": "t1", "supported": True}))
ids = CM.rebuild_collaborator_model(kg_h)
check("5 历史经验迁移：重建产生协作者实体", len(ids) >= 1, str(ids))
check("6 历史未知身份处理（无 provider/model → unknown 实体，不猜测）",
      all(CM.get_collaborator_model(kg_h, i)["model"] == "unknown"
          for i in ids), str([CM.get_collaborator_model(kg_h, i)["model"]
                              for i in ids]))
view5 = CM.get_collaborator_model(kg_h, ids[0])
check("7 多节点同任务不重复计数（t1 三节点 = 1 个任务样本）",
      view5["uncertainty"]["sample_n"] == 3
      and view5["uncertainty"]["evidence_count"] == 5,
      f"sample={view5['uncertainty']['sample_n']} "
      f"evid={view5['uncertainty']['evidence_count']}")
check("7b 能力按类别独立（词面分类：'修复…并跑测试'→testing 2 次、"
      "'配置生产环境'→environment 1 次）",
      set(view5["capability"].keys()) == {"testing", "environment"}
      and view5["capability"]["testing"]["attempts"] == 2
      and view5["capability"]["environment"]["attempts"] == 1,
      json.dumps({k: v["attempts"] for k, v in
                  view5["capability"].items()}))
n_before = len(kg_h.nodes)
c_before = view5["uncertainty"]["sample_n"]
ids2 = CM.rebuild_collaborator_model(kg_h)
view5b = CM.get_collaborator_model(kg_h, ids2[0])
check("19 重建可重复执行（不重复实体/不重复计数）",
      len(ids2) == len(ids) and len(kg_h.nodes) == n_before
      and view5b["uncertainty"]["sample_n"] == c_before,
      f"nodes {len(kg_h.nodes)}/{n_before} sample="
      f"{view5b['uncertainty']['sample_n']}/{c_before}")

# ══ C 更新语义 ══════════════════════════════════════════════════
kg_c = KnowledgeGraph()
nid_c, _ = CM.get_or_create_collaborator(kg_c, IDENT_QWEN)


def upd(kg_, nid_, **kw):
    """nid_ 处为占位——update 按 identity 定位（协作者身份键）。"""
    base = {"task_id": kw.pop("tid"), "goal": kw.pop("goal"),
            "verdict": kw.pop("verdict", None),
            "terminal_cause": kw.pop("terminal_cause", "unknown"),
            "outcome_kind": kw.pop("outcome_kind", "unresolved"),
            "claims_vs_evidence": kw.pop("claims_vs_evidence", False),
            "agent_claimed": kw.pop("agent_claimed", False),
            "ledger_verified": kw.pop("ledger_verified", False),
            "independent_verified": kw.pop("independent_verified", False),
            "guidance": kw.pop("guidance", {"present": False}),
            "resource": kw.pop("resource", {"usage_observable": True}),
            "evidence_count": kw.pop("evidence_count", 1),
            "node_ref": None}
    return CM.update_collaborator_model(kg_, IDENT_QWEN, base)


# 8 独立核验成功 → 强能力证据
upd(kg_c, nid_c, tid="t-a1", goal="修复模块C并跑测试", verdict="success",
    outcome_kind="completed", ledger_verified=True,
    independent_verified=True, agent_claimed=True,
    resource={"usage_observable": True, "token_total": 120000})
view_c = CM.get_collaborator_model(kg_c, CM.collaborator_id(IDENT_QWEN))
check("8 独立核验成功 → verified_success（强能力证据）",
      view_c["capability"]["testing"]["verified_success"] == 1
      and view_c["uncertainty"]["independent_verification_count"] == 1,
      json.dumps(view_c["capability"]["testing"]))
# 9 Agent 自述完成但无核验 → 不加强证据，记 claim gap
upd(kg_c, nid_c, tid="t-a2", goal="修复模块C并跑测试", verdict="unverified",
    outcome_kind="unresolved", agent_claimed=True,
    claims_vs_evidence=False,
    resource={"usage_observable": True, "token_total": 90000})
view_c = CM.get_collaborator_model(kg_c, CM.collaborator_id(IDENT_QWEN))
check("9 自述完成不增加强能力证据（verified_success 仍 1）",
      view_c["capability"]["testing"]["verified_success"] == 1
      and view_c["reliability"]["claim_evidence_gap"] == 1
      and view_c["reliability"]["claimed_completion"] == 2,
      json.dumps(view_c["reliability"]))
# 10 unresolved 不计 failed
check("10 unresolved ≠ failed（capability.failed=0）",
      view_c["capability"]["testing"]["failed"] == 0
      and view_c["reliability"]["unresolved"] >= 1)
# 11 budget_stopped ≠ Agent 失败
upd(kg_c, nid_c, tid="t-a3", goal="修复模块C并跑测试", verdict="unresolved",
    outcome_kind="budget_stopped", terminal_cause="budget_stopped",
    resource={"usage_observable": True, "token_total": 300000})
view_c = CM.get_collaborator_model(kg_c, CM.collaborator_id(IDENT_QWEN))
check("11 budget_stopped 不计 Agent 失败（capability.failed=0，"
      "budget_stopped=1）",
      view_c["capability"]["testing"]["failed"] == 0
      and view_c["capability"]["testing"]["budget_stopped"] == 1)
check("11b 截停消耗不当任务需求（completed_tokens 不含截停值）",
      300000 not in (view_c["resource"]["token_avg"] or [0],)
      and view_c["resource"]["budget_stopped_n"] == 1
      and view_c["resource"]["token_max"] == 120000,
      json.dumps(view_c["resource"]))
# 12 usage 不可观测
upd(kg_c, nid_c, tid="t-a4", goal="修复模块C并跑测试", verdict="unresolved",
    outcome_kind="unresolved",
    resource={"usage_observable": False})
view_c = CM.get_collaborator_model(kg_c, CM.collaborator_id(IDENT_QWEN))
check("12 usage 不可观测如实计数",
      view_c["resource"]["unobservable_n"] == 1)
# 13 指导采纳：声明 vs 执行分离
upd(kg_c, nid_c, tid="t-a5", goal="修复模块C并跑测试", verdict="success",
    outcome_kind="completed", ledger_verified=True,
    independent_verified=True,
    guidance={"present": True, "claimed": True, "verified": False})
upd(kg_c, nid_c, tid="t-a6", goal="修复模块C并跑测试", verdict="success",
    outcome_kind="completed", ledger_verified=True,
    independent_verified=True,
    guidance={"present": True, "claimed": True, "verified": True})
view_c = CM.get_collaborator_model(kg_c, CM.collaborator_id(IDENT_QWEN))
check("13 指导采纳声明(1)与执行核验(1)分离统计",
      view_c["behavior"]["guidance_adopted_claimed"] == 1
      and view_c["behavior"]["guidance_adopted_verified"] == 1
      and view_c["behavior"]["guidance_tasks"] == 2,
      json.dumps(view_c["behavior"]))
# 14 重复终态回调幂等
CM.update_collaborator_model(kg_c, IDENT_QWEN, {
    "task_id": "t-a6", "goal": "修复模块C并跑测试", "verdict": "success",
    "outcome_kind": "completed", "ledger_verified": True,
    "independent_verified": True, "agent_claimed": True,
    "guidance": {"present": True, "claimed": True, "verified": True},
    "resource": {"usage_observable": True, "token_total": 130000},
    "evidence_count": 3, "node_ref": None})
view_c = CM.get_collaborator_model(kg_c, CM.collaborator_id(IDENT_QWEN))
check("14 重复回调幂等（sample_n 不涨、成功率不重复计）",
      view_c["uncertainty"]["sample_n"] == 6
      and view_c["capability"]["testing"]["verified_success"] == 3,
      f"sample={view_c['uncertainty']['sample_n']}")
# 15 新旧证据冲突保留
upd(kg_c, nid_c, tid="t-a7", goal="修复模块C并跑测试", verdict="failed",
    outcome_kind="agent_failed", ledger_verified=False)
view_c = CM.get_collaborator_model(kg_c, CM.collaborator_id(IDENT_QWEN))
check("15 新旧证据冲突 → 两者并存 + conflicting 标注（不删除旧认识）",
      view_c["capability"]["testing"]["verified_success"] == 3
      and view_c["capability"]["testing"]["failed"] == 1
      and "testing" in (view_c["uncertainty"].get(
          "conflicting_categories") or []),
      json.dumps(view_c["uncertainty"]))
# 16 置信度派生正确（7 样本 3 独立 → high；unknown 维度单独标注）
check("16 置信度派生正确（样本×独立核验 → high；unknown 维度标注）",
      view_c["uncertainty"]["confidence"] == "high"
      and "environment" not in (view_c["capability"] or {})
      and CM.capability_note(view_c, "environment").find("无历史记录") >= 0,
      json.dumps(view_c["uncertainty"]))
# 17 不同任务类别独立统计（kg_h：environment 1 次样本 → unknown 标注）
check("17 environment 类 1 次样本 → attempts=1（unknown 标注）",
      view5["capability"]["environment"]["attempts"] == 1
      and view5["capability"]["environment"]["confidence"] in
      ("very_low", "low")
      and view5["capability"]["environment"]["unknown"] is True)

# ══ D 集成 ══════════════════════════════════════════════════════
# 18 propose_goal 检索画像
ROOT = tempfile.mkdtemp(prefix="m50_")


def mk_ctx(name, kg_):
    cfg = {"taskloop": {
        "enabled": True, "parse_enabled": True, "adapters": ["agent"],
        "index_path": os.path.join(ROOT, name + "_tasks.json"),
        "ledger_path": os.path.join(ROOT, name + "_ledger.json"),
        "queue_path": os.path.join(ROOT, name + "_queue.json"),
        "agent_server_url": "http://127.0.0.1:1",
        "agent_workspace": os.path.join(ROOT, name + "_ws"),
        "agent_poll_deadline_s": 0.5,
        "max_actions_per_turn": 1, "step_cap": 6},
        "expression_decision_v2": True}
    return {"config": cfg, "kg": kg_, "engine": None,
            "busy": lambda: False,
            "nlp": types.SimpleNamespace(ask=lambda t, u: json.dumps(
                {"preds": ["agent:responded"], "constraints": {}}))}


ctx_j = mk_ctx("j", kg_c)
res_j = TLH.propose_goal(ctx_j, "委派修复模块C2并跑测试", source="haru",
                         expected={"understanding": "u", "origin": "haru"})
check("18 propose_goal 检索画像（collaborator_ref + 能力措辞）",
      (res_j or {}).get("collaborator_ref") is not None
      and bool(res_j["collaborator_ref"].get("capability_note"))
      and res_j["collaborator_ref"].get("model") == "qwen3.8-flash",
      str((res_j or {}).get("collaborator_ref"))[:150])
idx_j = _load_index(ctx_j)
check("18b 画像随提案登记（可追溯）",
      bool((idx_j.get(res_j["task_id"]) or {}).get("collaborator_ref")))

# 20 不绕过默认预算（画像集成不改预算路径）
cfg20 = {"taskloop": {"agent_server_url": "http://127.0.0.1:1"}}
c20, m20 = TLH._resolve_budget(cfg20)
check("20 画像集成不改变预算语义（缺省仍默认档 300K）",
      c20 == DEFAULT_TOKENS_CAP and m20 == "default")

# _tl_on_terminal 终态集成（真实代码路径——经验带身份落图 + 协作者更新）
ROOT2 = tempfile.mkdtemp(prefix="m50i_")
kg_t = KnowledgeGraph()
cfg_t = {"taskloop": {
    "enabled": True, "parse_enabled": True, "adapters": ["agent"],
    "index_path": os.path.join(ROOT2, "t.json"),
    "ledger_path": os.path.join(ROOT2, "l.json"),
    "queue_path": os.path.join(ROOT2, "q.json"),
    "agent_server_url": "http://127.0.0.1:1",
    "agent_workspace": os.path.join(ROOT2, "ws"),
    "agent_poll_deadline_s": 0.5, "step_cap": 6},
    "expression_decision_v2": True}
ctx_t = mk_ctx("t2", kg_t)
res_t = TLH.propose_goal(ctx_t, "委派修复模块T并跑测试", source="haru",
                         expected={"understanding": "u", "origin": "haru"})
tid_t = res_t["task_id"]
idx_t = _load_index(ctx_t)
idx_t[tid_t]["env_state"] = {
    "conversation_id": "cid-t", "brief": "委派修复模块T并跑测试",
    "guidance_append": "", "received_initials": ["brief"],
    "workspace_dir": "", "poll_deadline_s": 45.0,
    "max_tokens_per_run": 300000, "budget_mode": "default",
    "budget_stopped": False, "usage_last": 95000,
    "usage_info": {"token_input": 93000, "token_output": 2000,
                   "token_total": 95000, "usage_observable": True},
    "submitted_ts": time.time() - 50.0, "execution_duration": 50.0,
    "agent_settings": {"llm": {
        "model": "openai/qwen3.8-flash",
        "base_url": "https://maas.qianwenaiapi.com/compatible-mode/v1"}}}
TLH._save_index(ctx_t, idx_t)
REP_T = {"goals": 1, "met_by_observation": 1, "claims_vs_evidence": True,
         "steps": 2, "replans": 0, "verify_misses": 0, "unmet": [],
         "status": "completed"}
_led = {tid_t: {"status": "completed", "goals": ["agent:responded"],
                "steps_log": [
                    {"seq": 1, "action": "submit_agent_task",
                     "env_ok": True, "verified": True},
                    {"seq": 2, "action": "await_agent_result",
                     "env_ok": True, "verified": True}],
                "decisions": [], "replans": 0}}
with open(ctx_t["config"]["taskloop"]["ledger_path"], "w",
          encoding="utf-8") as lf:
    json.dump(_led, lf)


class _Eng:
    @staticmethod
    def mark_active(nid):
        pass


app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
fn_src = None
for node in __import__("ast").walk(__import__("ast").parse(app_src)):
    if isinstance(node, __import__("ast").FunctionDef) \
            and node.name == "_tl_on_terminal":
        fn_src = __import__("ast").get_source_segment(app_src, node)
        break
stub = {"kg": kg_t, "engine": _Eng(), "_save": lambda: None,
        "time": time, "os": os, "json": json, "Node": Node,
        "Edge": Edge,
        "now_str": lambda: "2026-11-21",
        "logger": logging.getLogger("m50"), "logging": logging,
        "threading": threading,
        "_proactive_share": lambda *a, **k: None, "_tl_ctx": lambda: ctx_t,
        "_living_queue": [], "_living_queue_lock": threading.Lock(),
        "_charon_deliver": lambda *a, **k: None, "taskloop_host": TLH,
        "collab_eval": collab_eval, "collab_bridge":
            __import__("collab_bridge"),
        "config": ctx_t["config"]}
mod = types.ModuleType("stub_m50")
mod.__dict__.update(stub)
exec(compile(fn_src, "_tl_on_terminal", "exec"), mod.__dict__)
mod._tl_on_terminal({"terminal": True, "task_id": tid_t, "report": REP_T,
                     "reply": "修复完成，测试通过。"})
# 终态集成验证：经验节点带身份 + 协作者实体更新
xnode = None
for n in kg_t.nodes.values():
    if (n.extra_attrs or {}).get("type") == "collab_experience":
        xnode = n.extra_attrs
        break
check("集成-1 终态经验携带协作者身份字段（provider/model/endpoint_host）",
      xnode is not None
      and xnode.get("model") == "qwen3.8-flash"
      and xnode.get("provider") == "openai-compatible"
      and xnode.get("endpoint_host") == "maas.qianwenaiapi.com",
      str({k: (xnode or {}).get(k) for k in ("provider", "model",
          "endpoint_host")}))
cb_nodes = [n.extra_attrs for n in kg_t.nodes.values()
            if (n.extra_attrs or {}).get("type") == "collab_collaborator"]
check("集成-2 终态回调创建并更新协作者实体（identity 从 env_state）",
      len(cb_nodes) == 1
      and cb_nodes[0]["model"] == "qwen3.8-flash"
      and (cb_nodes[0]["counters"]["uncertainty"]["sample_n"]) == 1,
      str(len(cb_nodes)))
cview = CM.get_collaborator_model(kg_t, cb_nodes[0]["collaborator_id"]) \
    if cb_nodes else None
check("集成-3 完整能力路径：终态成功 → code_fix.verified_success=1",
      cview and cview["capability"].get("testing", {}).get(
          "verified_success") == 1,
      json.dumps(cview["capability"] if cview else {}))
# 重复回调幂等（终态集成层）
mod._tl_on_terminal({"terminal": True, "task_id": tid_t, "report": REP_T,
                     "reply": "修复完成，测试通过。"})
cview2 = CM.get_collaborator_model(kg_t, cb_nodes[0]["collaborator_id"])
check("集成-4 终态重复回调幂等（sample_n 仍 1）",
      cview2["uncertainty"]["sample_n"] == 1
      and len([n for n in kg_t.nodes.values()
               if (n.extra_attrs or {}).get("type")
               == "collab_experience"]) == 1,
      f"sample={cview2['uncertainty']['sample_n']}")

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
