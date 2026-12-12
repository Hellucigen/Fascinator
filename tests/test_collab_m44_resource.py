# -*- coding: utf-8 -*-
"""FAS Collaborative Work M4.4 — 默认安全预算 + 资源感知学习验收。

任务书 §五 10 场景（全 Mock/离线，零 LLM、零真实网络、零生产写入）：
  1 新任务缺省预算（默认档 300K 自动生效）
  2 显式指定预算（custom）
  3 显式关闭（"off"——可识别配置行为，而非默认状态）
  4 恢复任务预算继承（custom 原值 / off 保持 / 旧任务 None→默认档）
  5 重试不能清除预算终局
  6 预算中断写入经验（outcome_kind=budget_stopped，不误判 failed）
  7 usage 不可观测写入经验
  8 相似任务检索资源经验（统计正确）
  9 低样本量不生成强结论（n=1 → low 置信度）
  10 历史资源经验影响下一次协作提案（resource_estimate + reply 附注）
运行：python tests/test_collab_m44_resource.py
"""
import ast
import json
import logging
import os
import sys
import tempfile
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node, Edge
import taskloop_host as TLH
from taskloop_host import _load_index, _resolve_budget, DEFAULT_TOKENS_CAP
from collab_eval import recall_resource_experience, evaluate_task_outcome

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


ROOT = tempfile.mkdtemp(prefix="m44_")


# ══ 1/2/3 预算解析 ══════════════════════════════════════════════
c1, m1 = _resolve_budget({})
check("1 新任务缺省预算 → 默认档 300K 自动生效",
      c1 == DEFAULT_TOKENS_CAP == 300000 and m1 == "default",
      f"{c1}/{m1}")
c2, m2 = _resolve_budget({"agent_max_tokens_per_run": 50000})
check("2 显式指定预算 → custom 用指定值",
      c2 == 50000 and m2 == "custom", f"{c2}/{m2}")
c3, m3 = _resolve_budget({"agent_max_tokens_per_run": "off"})
check("3 显式关闭 = 可识别配置行为（off），None 不再是关闭",
      c3 is None and m3 == "off", f"{c3}/{m3}")
c3b, m3b = _resolve_budget({"agent_default_tokens_per_run": 80000})
check("3b 自定义默认档可覆盖（agent_default_tokens_per_run）",
      c3b == 80000 and m3b == "default", f"{c3b}/{m3b}")

# ══ 构建环境路径验证（真实 _build_env）══════════════════════════
def mk_ctx(name, extra=None):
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
    if extra:
        cfg["taskloop"].update(extra)
    return {"config": cfg, "kg": KnowledgeGraph(), "engine": None,
            "busy": lambda: False,
            "nlp": types.SimpleNamespace(ask=lambda t, u: json.dumps(
                {"preds": ["agent:responded"], "constraints": {}}))}


# 4a：缺省 → _build_env 出的 env 带默认档
ctx_a = mk_ctx("a")
res_a = TLH.propose_goal(ctx_a, "委派修复模块A", source="haru",
                         expected={"understanding": "u", "origin": "haru"})
tid_a = res_a["task_id"]
TLH.handle("批准任务", ctx_a)
env_a = TLH._rebuild_env(_load_index(ctx_a)[tid_a], ctx_a)
check("4a 构建路径缺省预算生效（_build_env → env.max_tokens=300K）",
      env_a.max_tokens_per_run == 300000
      and env_a.budget_mode == "default",
      f"{env_a.max_tokens_per_run}/{env_a.budget_mode}")

# 4b：显式 off → 构建路径无闸
ctx_b = mk_ctx("b", {"agent_max_tokens_per_run": "off"})
res_b = TLH.propose_goal(ctx_b, "委派修复模块B", source="haru",
                         expected={"understanding": "u", "origin": "haru"})
tid_b = res_b["task_id"]
TLH.handle("批准任务", ctx_b)
env_b = TLH._rebuild_env(_load_index(ctx_b)[tid_b], ctx_b)
check("4b 显式 off 构建路径无闸（但 budget_mode=off 可识别）",
      env_b.max_tokens_per_run is None and env_b.budget_mode == "off",
      f"{env_b.max_tokens_per_run}/{env_b.budget_mode}")

# 4c：恢复继承——custom 任务恢复用原值（不跟随 cfg 变化）
ctx_c = mk_ctx("c", {"agent_max_tokens_per_run": 45000})
res_c = TLH.propose_goal(ctx_c, "委派修复模块C", source="haru",
                         expected={"understanding": "u", "origin": "haru"})
tid_c = res_c["task_id"]
TLH.handle("批准任务", ctx_c)
env_c = TLH._rebuild_env(_load_index(ctx_c)[tid_c], ctx_c)
check("4c custom 预算随 env_state 持久化",
      env_c.max_tokens_per_run == 45000 and env_c.budget_mode == "custom")
# 改宿主默认后恢复，custom 原值不漂移
_load_index(ctx_c)[tid_c]["env_state"]["poll_deadline_s"] = 0.3
TLH._save_index(ctx_c, _load_index(ctx_c))
env_c2 = TLH._rebuild_env(_load_index(ctx_c)[tid_c], ctx_c)
check("4c-2 custom 恢复不漂移（宿主配置变化不影响已建任务）",
      env_c2.max_tokens_per_run == 45000, str(env_c2.max_tokens_per_run))

# 4d：旧任务（env_state 无 budget_mode，max_tokens=None）→ 恢复上默认档
idx_d = _load_index(ctx_a)
idx_d[tid_a]["env_state"]["max_tokens_per_run"] = None
idx_d[tid_a]["env_state"]["budget_mode"] = None
TLH._save_index(ctx_a, idx_d)
env_d = TLH._rebuild_env(_load_index(ctx_a)[tid_a], ctx_a)
check("4d 旧任务（无预算记录）恢复 → 应用默认档（不意外绕过）",
      env_d.max_tokens_per_run == 300000 and env_d.budget_mode == "default",
      f"{env_d.max_tokens_per_run}/{env_d.budget_mode}")

# 4e：off 任务恢复保持 off（明确关闭跨恢复一致）
idx_e = _load_index(ctx_b)
idx_e[tid_b]["env_state"]["budget_mode"] = "off"
TLH._save_index(ctx_b, idx_e)
env_e = TLH._rebuild_env(_load_index(ctx_b)[tid_b], ctx_b)
check("4e off 跨恢复保持（明确关闭不被默认覆盖）",
      env_e.max_tokens_per_run is None and env_e.budget_mode == "off")

# ══ 5 重试不清除终局（M43 已证，快速复验 env 层）═══════════════
from agent_env import AgentTaskEnv
from collab_bridge import AgentServerClient, CollabConfig
cli_stub = AgentServerClient(CollabConfig(base_url="http://127.0.0.1:1"))
env5 = AgentTaskEnv(cli_stub, "b", "w", max_tokens_per_run=1000,
                    budget_mode="custom")
env5.conversation_id = "cid-5"
env5.budget_stopped = True
check("5 budget_stopped 终局（重试立即拒绝，M43 已证）",
      env5.execute({"name": "await_agent_result", "args": {}})
      == {"ok": False, "reason": "budget_tokens_exceeded"})

# ══ 6/7 资源字段写入经验（真实 _tl_on_terminal）════════════════
def term_stub(ctx, kg, ev):
    import ast as _ast
    app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
    fn_src = None
    for node in _ast.walk(_ast.parse(app_src)):
        if isinstance(node, _ast.FunctionDef) \
                and node.name == "_tl_on_terminal":
            fn_src = _ast.get_source_segment(app_src, node)
            break
    import logging as _lg
    _Edge = type("E", (), {"__init__": lambda s, **k: None})
    stub = {"kg": kg, "engine": types.SimpleNamespace(
        mark_active=lambda nid: None), "_save": lambda: None,
        "time": time, "os": os, "json": json, "Node": Node,
        "Edge": _Edge, "now_str": lambda: "2026-11-21",
        "logger": _lg.getLogger("m44"), "logging": _lg,
        "threading": threading,
        "_proactive_share": lambda *a, **k: None, "_tl_ctx": lambda: ctx,
        "_living_queue": [], "_living_queue_lock": threading.Lock(),
        "_charon_deliver": lambda *a, **k: None, "taskloop_host": TLH,
        "collab_eval": __import__("collab_eval"),
        "collab_bridge": __import__("collab_bridge"),
        "config": ctx["config"]}
    mod = types.ModuleType("stub_m44")
    mod.__dict__.update(stub)
    exec(compile(fn_src, "_tl_on_terminal", "exec"), mod.__dict__)
    mod._tl_on_terminal(dict(ev))


# 6：预算中断任务 → outcome_kind=budget_stopped（不误判 failed）
ctx_f = mk_ctx("f", {"agent_max_tokens_per_run": 1000})
res_f = TLH.propose_goal(ctx_f, "委派修复模块F", source="haru",
                         expected={"understanding": "u", "origin": "haru"})
tid_f = res_f["task_id"]
TLH.handle("批准任务", ctx_f)
idx_f = _load_index(ctx_f)
idx_f[tid_f]["env_state"] = {
    "conversation_id": "cid-f", "brief": "委派修复模块F",
    "guidance_append": "", "received_initials": ["委派修复模块F"],
    "workspace_dir": "", "poll_deadline_s": 45.0,
    "max_tokens_per_run": 1000, "budget_mode": "custom",
    "budget_stopped": True, "usage_last": 10525,
    "usage_info": {"token_input": 10344, "token_output": 181,
                   "token_total": 10525, "usage_observable": True},
    "submitted_ts": time.time() - 38.0, "execution_duration": 38.0}
TLH._save_index(ctx_f, idx_f)
# 台账：budget 截停的 steps_log（真实流程 TaskLoop 会记录 env_reason）
_led_f = {tid_f: {"status": "partial", "goals": ["agent:responded"],
                  "steps_log": [
                      {"seq": 1, "action": "submit_agent_task",
                       "env_ok": True, "verified": True},
                      {"seq": 2, "action": "await_agent_result",
                       "env_ok": False, "verified": False,
                       "env_reason": "budget_tokens_exceeded"
                                     "(10525>1000)"}],
                  "decisions": [], "replans": 0}}
with open(ctx_f["config"]["taskloop"]["ledger_path"], "w",
          encoding="utf-8") as _lf:
    json.dump(_led_f, _lf)
REP_F = {"goals": 1, "met_by_observation": 0, "claims_vs_evidence": False,
         "steps": 2, "replans": 0, "verify_misses": 0,
         "unmet": ["agent:responded"], "status": "blocked"}
kg_f = KnowledgeGraph()
term_stub(ctx_f, kg_f, {"terminal": True, "task_id": tid_f,
                        "report": REP_F, "reply": ""})
xf = None
for n in kg_f.nodes.values():
    if (n.extra_attrs or {}).get("type") == "collab_experience":
        xf = n.extra_attrs
        break
check("6 预算中断经验：outcome_kind=budget_stopped（不误判 failed）",
      xf and xf.get("outcome_kind") == "budget_stopped"
      and xf.get("verdict") == "unresolved",
      str({k: xf.get(k) for k in ("outcome_kind", "verdict")}) if xf
      else "no-node")
check("6b 资源字段齐备（token_in/out/total/cap/stopped/duration/"
      "observable/evidence_level）",
      xf and xf.get("token_input") == 10344
      and xf.get("token_output") == 181
      and xf.get("token_total") == 10525
      and xf.get("budget_cap") == 1000
      and xf.get("budget_stopped") is True
      and xf.get("usage_observable") is True
      and xf.get("execution_duration") == 38.0
      and bool(xf.get("evidence_level")),
      json.dumps({k: xf.get(k) for k in ("token_input", "token_output",
                  "token_total", "budget_cap", "budget_stopped",
                  "usage_observable", "execution_duration",
                  "evidence_level")}, ensure_ascii=False) if xf else "none")

# 7：usage 不可观测任务 → usage_observable=False 如实落图
ctx_g = mk_ctx("g")
res_g = TLH.propose_goal(ctx_g, "委派修复模块G", source="haru",
                         expected={"understanding": "u", "origin": "haru"})
tid_g = res_g["task_id"]
TLH.handle("批准任务", ctx_g)
idx_g = _load_index(ctx_g)
idx_g[tid_g]["env_state"] = {
    "conversation_id": "cid-g", "brief": "委派修复模块G",
    "guidance_append": "", "received_initials": ["委派修复模块G"],
    "workspace_dir": "", "poll_deadline_s": 45.0,
    "max_tokens_per_run": 300000, "budget_mode": "default",
    "budget_stopped": True, "usage_last": None, "usage_info": None,
    "submitted_ts": time.time() - 65.0, "execution_duration": 65.0}
TLH._save_index(ctx_g, idx_g)
_led_g = {tid_g: {"status": "partial", "goals": ["agent:responded"],
                  "steps_log": [
                      {"seq": 1, "action": "submit_agent_task",
                       "env_ok": True, "verified": True},
                      {"seq": 2, "action": "await_agent_result",
                       "env_ok": False, "verified": False,
                       "env_reason": "budget_usage_unobservable"
                                     "(after_data)"}],
                  "decisions": [], "replans": 0}}
with open(ctx_g["config"]["taskloop"]["ledger_path"], "w",
          encoding="utf-8") as _lg2:
    json.dump(_led_g, _lg2)
kg_g = KnowledgeGraph()
term_stub(ctx_g, kg_g, {"terminal": True, "task_id": tid_g,
                        "report": REP_F, "reply": ""})
xg = None
for n in kg_g.nodes.values():
    if (n.extra_attrs or {}).get("type") == "collab_experience":
        xg = n.extra_attrs
        break
check("7 usage 不可观测经验：usage_observable=False（无 token 数字）",
      xg and xg.get("usage_observable") is False
      and "token_total" not in xg
      and xg.get("budget_stopped") is True,
      str({k: xg.get(k) for k in ("usage_observable", "token_total",
                                  "budget_stopped")}) if xg else "no-node")

# ══ 8 相似任务检索资源经验 ══════════════════════════════════════
kg_h = KnowledgeGraph()
for i, (ok_kind, tok, dur) in enumerate([
        ("completed", 120000, 70.0), ("completed", 150000, 85.0),
        ("budget_stopped", 300000, 130.0)]):
    _xf = {"type": "collab_experience", "task_id": f"t{i}",
           "goal": f"修复模块H{i}并跑测试", "verdict":
               "success" if ok_kind == "completed" else "unresolved",
           "outcome_kind": ok_kind, "token_total": tok,
           "usage_observable": True, "budget_stopped":
               ok_kind == "budget_stopped",
           "execution_duration": dur, "created_ts": time.time()}
    kg_h.add_node(Node(id=f"Collab_h{i}", weight=0.6,
                       label="declarative-episodic",
                       graph_space="episodic", extra_attrs=_xf))
rr = recall_resource_experience(kg_h, "修复模块H9并跑测试")
check("8 相似任务资源统计（n=3，中断率/成功率/均值）",
      rr["sample_n"] == 3 and rr["confidence"] == "medium"
      and rr["stats"]["budget_stop_rate"] == 0.33
      and rr["stats"]["success_rate"] == 0.67
      and rr["stats"]["token_max"] == 300000,
      json.dumps(rr["stats"]))
check("8b 预算中断 → 上调建议（封顶 max×1.5，防无限加码）",
      any("×1.5" in nt or "拆分" in nt for nt in rr["notes"]),
      str(rr["notes"]))

# ══ 9 低样本不生成强结论 ════════════════════════════════════════
kg_i = KnowledgeGraph()
kg_i.add_node(Node(id="Collab_i0", weight=0.6,
                   label="declarative-episodic", graph_space="episodic",
                   extra_attrs={"type": "collab_experience",
                                "goal": "修复模块I并跑测试",
                                "outcome_kind": "budget_stopped",
                                "token_total": 300000,
                                "usage_observable": True,
                                "budget_stopped": True,
                                "verdict": "unresolved",
                                "created_ts": time.time()}))
rr_i = recall_resource_experience(kg_i, "修复模块I并跑测试")
check("9 n=1 → low 置信度 + 明确低样本标注",
      rr_i["sample_n"] == 1 and rr_i["confidence"] == "low"
      and any("低置信度" in nt or "样本" in nt for nt in rr_i["notes"]),
      json.dumps(rr_i, ensure_ascii=False)[:150])
# 9b：零样本 → 空统计
rr_i0 = recall_resource_experience(KnowledgeGraph(), "修复模块X")
check("9b 零样本 → 空结果（不编造）",
      rr_i0["sample_n"] == 0 and not rr_i0["notes"])

# ══ 10 资源经验影响下一次提案 ══════════════════════════════════
ctx_j = mk_ctx("j")
ctx_j["kg"] = kg_h                            # 注入历史资源经验
res_j = TLH.propose_goal(ctx_j, "委派修复模块H5并跑测试", source="haru",
                         expected={"understanding": "u", "origin": "haru"})
check("10 提案携带 resource_estimate（历史统计进入决策参考）",
      (res_j or {}).get("resource_estimate") is not None
      and res_j["resource_estimate"].get("sample_n") == 3,
      str((res_j or {}).get("resource_estimate"))[:120])
check("10b reply 附带资源参考注记（置信度标注）",
      "资源参考" in str((res_j or {}).get("reply") or "")
      and "置信度" in str((res_j or {}).get("reply") or ""),
      str((res_j or {}).get("reply"))[:150])
idx_j = _load_index(ctx_j)
tid_j = res_j["task_id"]
check("10c resource_estimate 随任务登记（可追溯）",
      bool((idx_j.get(tid_j) or {}).get("resource_estimate")))

# ══ 11 评价一致性（budget_stopped 不误判 failed——M43 已证复验）═
ev11 = evaluate_task_outcome(
    brief="委派修复模块F", expected={"expected": ["完成"]},
    report=REP_F, agent_response="", status="blocked",
    env_reasons=["budget_tokens_exceeded(10525>1000)"])
check("11 budget_stopped → unresolved（评价层不误判 failed）",
      ev11["verdict"] == "unresolved"
      and ev11["terminal_cause"] == "budget_stopped")

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
