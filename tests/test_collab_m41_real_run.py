# -*- coding: utf-8 -*-
"""FAS Collaborative Work M4.1 — 真实 Agent 执行闭环（2026-11-21）。

默认跳过（保证回归密闭性）；真跑需同时满足：
    FAS_M41_REAL=1 且真实 OpenHands Agent Server 可达（默认 8020）。

真跑内容（零生产写入；index/ledger/图全 tmp；工作区全 tmp）：
  R 真实 Agent 任务：隔离工作区（含缺陷模块+失败测试）→ 宿主真实入口
    propose_goal → 批准 → idle_step 一拍一步（真实 Bridge 轮询真实
    Server）→ 终态 → 独立核验（宿主侧真实运行测试）→ _tl_on_terminal
    五段落图（真实 ast 提取）→ M3.4 证据采集/关联 → recall 检索。
  C/T 对照（首跑成功后）：同款任务 Control（无指导）/ Treatment（带
    M3.2 指导）两跑，四维评价在真实数据上分离。

LLM 修复（M4.1 诊断结论）：FAS data/llm_secret.json 的 key 是
Qwen MaaS（maas.qianwenaiapi.com）的 key——对 api.deepseek.com 401。
OpenHands 会话级 LLM 配置 = openai/qwen3.8-flash + Qwen MaaS base_url。
运行：python tests/test_collab_m41_real_run.py   （无 FAS_M41_REAL=1 → SKIP）
"""
import ast
import json
import logging
import os
import shutil
import subprocess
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
import taskloop_host as TLH
from taskloop_host import _load_index
import collab_eval
from collab_bridge import AgentServerClient, CollabConfig

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""), flush=True)
    if not cond:
        FAILURES.append(name)


# ══ 真跑闸门 ══════════════════════════════════════════════════════
REAL = os.environ.get("FAS_M41_REAL") == "1"
SERVER = os.environ.get("FAS_M41_SERVER", "http://127.0.0.1:8020")
if not REAL:
    print("SKIP — set FAS_M41_REAL=1 且启动真实 OpenHands Agent Server 后运行")
    sys.exit(0)

cli = AgentServerClient(CollabConfig(base_url=SERVER))
if not cli.ping():
    print(f"SKIP — 真实 Agent Server 不可达：{SERVER}")
    sys.exit(0)
print(f"REAL RUN — server {SERVER} ok", flush=True)

# ══ LLM 修复配置（诊断结论见文件头）═══════════════════════════════
# 首跑实锤（2026-11-21）：裸 agent dict（{"kind":"Agent","llm":...}）
# 只装配 SDK 内置 FinishTool（include_default_tools 默认即此）——Agent
# 报告"只有 finish 工具"。真实通道是 agent_settings：server 端按
# OpenHandsAgentSettings 构建 CodeActAgent 全工具集（terminal/
# file_editor 等 23 个，ping().usable_tools 同源）。
_secret = json.load(open(os.path.join(_r, "data", "llm_secret.json"),
                         encoding="utf-8"))
QWEN_BASE = os.environ.get(
    "FAS_M41_LLM_BASE", "https://maas.qianwenaiapi.com/compatible-mode/v1")
QWEN_MODEL = os.environ.get("FAS_M41_LLM_MODEL", "openai/qwen3.8-flash")
AGENT_SETTINGS = {"agent_kind": "openhands", "llm": {
    "model": QWEN_MODEL, "base_url": QWEN_BASE,
    "api_key": _secret["api_key"], "usage_id": "fas-m41",
    "temperature": 0.1, "max_output_tokens": 4096}}

ROOT = tempfile.mkdtemp(prefix="m41_real_")


def mk_task_ws(name, bug_body):
    """隔离任务工作区：缺陷模块 + 失败测试（宿主可独立核验）。"""
    ws = os.path.join(ROOT, name)
    os.makedirs(ws, exist_ok=True)
    with open(os.path.join(ws, "mood_counter.py"), "w",
              encoding="utf-8") as f:
        f.write('"""简单心情计数器（含一个待修复缺陷）。"""\n\n\n'
                "def next_mood(level: int) -> int:\n"
                '    """等级+1，上限 5。"""\n'
                + bug_body)
    with open(os.path.join(ws, "test_mood.py"), "w", encoding="utf-8") as f:
        f.write(
            "from mood_counter import next_mood\n\n"
            "assert next_mood(1) == 2, \"mood 1 -> 2\"\n"
            "assert next_mood(3) == 4, \"mood 3 -> 4\"\n"
            "assert next_mood(5) == 5, \"mood 5 -> cap 5\"\n"
            "print(\"ALL TESTS PASSED\")\n")
    return ws


BUG_WRONG_INC = ("    if level >= 5:\n"
                 "        return 5\n"
                 "    return level + 2\n")     # 缺陷：步进 2 而非 1

BUG_CAP_BROKEN = ("    return min(level + 1, 4)\n")  # 缺陷：上限 4 而非 5


def mk_ctx(name, ws):
    kg = KnowledgeGraph()
    cfg = {"taskloop": {
        "enabled": True, "parse_enabled": True, "adapters": ["agent"],
        "index_path": os.path.join(ROOT, name + "_tasks.json"),
        "ledger_path": os.path.join(ROOT, name + "_ledger.json"),
        "queue_path": os.path.join(ROOT, name + "_queue.json"),
        "agent_server_url": SERVER,
        "agent_workspace": ws,
        "agent_poll_deadline_s": float(
            os.environ.get("FAS_M41_POLL_S", "45")),
        "agent_max_budget_per_run": float(
            os.environ.get("FAS_M41_BUDGET", "0.3")),
        "agent_settings": AGENT_SETTINGS,
        "max_actions_per_turn": 1, "step_cap": 14},
        "expression_decision_v2": True}
    ctx = {"config": cfg, "kg": kg, "engine": None,
           "busy": lambda: False,
           "nlp": types.SimpleNamespace(ask=lambda topic, u: json.dumps(
               {"preds": ["agent:responded"], "constraints": {}}))}
    return kg, ctx


def drive_to_terminal(ctx, tid, *, max_idle=20):
    """返回 (decisions, 终态事件)。事件携带 loop.report() 正确形状。"""
    out, ev_final = [], None
    for _ in range(max_idle):
        ev = TLH.idle_step(ctx)
        if ev and ev.get("task_id") == tid:
            out.append(ev.get("decision"))
            if ev.get("terminal"):
                ev_final = ev
                break
    return out, ev_final


def host_verify(ws):
    """宿主侧独立核验：真实运行测试（不经 Agent、不经 LLM）。"""
    for py in (sys.executable, "python", "py"):
        try:
            p = subprocess.run(
                [py, "test_mood.py"], cwd=ws, capture_output=True,
                text=True, timeout=60, encoding="utf-8", errors="replace")
            if p.returncode == 0 or "No module named" not in (p.stderr or ""):
                return p
        except Exception:                     # noqa: BLE001
            continue
    return None


def terminal_to_graph(ctx, tid, ev):
    """真实 _tl_on_terminal 五段（ast 提取执行——pilot A6 同款）。
    ev 为 idle_step 终态事件（report=loop.report() 正确形状）。"""
    app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
    fn_src = None
    for node in ast.walk(ast.parse(app_src)):
        if isinstance(node, ast.FunctionDef) and node.name == "_tl_on_terminal":
            fn_src = ast.get_source_segment(app_src, node)
            break
    assert fn_src, "_tl_on_terminal 未找到"
    kg = KnowledgeGraph()
    shared = []
    stub_g = {
        "kg": kg, "engine": types.SimpleNamespace(
            mark_active=lambda nid: shared.append(("mark_active", nid))),
        "_save": lambda: None, "time": time, "os": os, "json": json,
        "Node": Node, "Edge": Edge, "now_str": lambda: "2026-11-21 00:00:00",
        "logger": logging.getLogger("m41_stub"), "logging": logging,
        "threading": threading,
        "_proactive_share": lambda text, refs=None: shared.append(
            ("share", text[:40])),
        "_tl_ctx": lambda: ctx,
        "_living_queue": [], "_living_queue_lock": threading.Lock(),
        "_charon_deliver": lambda *a, **k: None,
        "taskloop_host": TLH, "collab_eval": collab_eval,
        "collab_bridge": __import__("collab_bridge"),
        "config": ctx["config"],
    }
    mod = types.ModuleType("app_stub_m41")
    mod.__dict__.update(stub_g)
    exec(compile(fn_src, "_tl_on_terminal", "exec"), mod.__dict__)
    mod._tl_on_terminal(dict(ev))
    return kg, shared


def recall_kg(kg, query):
    cur, sup, fbs = collab_eval.recall_collab_experience_full(kg, query)
    return cur, sup, fbs


# ══ R：真实 Agent 任务全链 ═══════════════════════════════════════
ws_r = mk_task_ws("ws_run", BUG_WRONG_INC)
kg_r, ctx_r = mk_ctx("run", ws_r)
goal_r = ("委派修复 mood_counter.py：next_mood 应为等级+1、上限 5，"
          "当前实现步进错误。修复后运行 test_mood.py 确认全部通过。")
exp_r = {"understanding": "next_mood 步进错误（+2 而非 +1），上限逻辑待核",
         "why": "外部 Agent 真实执行闭环验证（M4.1）",
         "expected": ["test_mood.py 三条断言全部通过", "缺陷行被修复"],
         "limits": "只改 mood_counter.py 与工作区内文件",
         "approach": "委派 OpenHands Agent（真实 LLM）",
         "origin": "haru"}
res_r = TLH.propose_goal(ctx_r, goal_r, source="haru", expected=exp_r)
tid_r = (res_r or {}).get("task_id")
check("R1 提案进入 pending_approval", (res_r or {}).get("kind") == "proposed"
      and _load_index(ctx_r).get(tid_r, {}).get("status") == "pending_approval",
      str(res_r)[:150])
appr_r = TLH.handle("批准任务", ctx_r)
check("R2 批准 → active", (appr_r or {}).get("kind") == "approved"
      and _load_index(ctx_r).get(tid_r, {}).get("status") == "active",
      str(appr_r)[:150])

print("… 真实 Agent 执行中（每步轮询 ≤45s，全程可暂停 Ctrl+C）…", flush=True)
t0 = time.time()
dec_r, ev_r_term = drive_to_terminal(ctx_r, tid_r)
dur = time.time() - t0
print(f"    decisions={dec_r} 耗时={dur:.0f}s", flush=True)
check("R3 TaskLoop 驱动至终态", bool(dec_r) and dec_r[-1] in
      ("COMPLETED", "BLOCKED"), str(dec_r))

rec_r = (json.load(open(ctx_r["config"]["taskloop"]["ledger_path"],
                        encoding="utf-8")) or {}).get(tid_r) or {}
# 独立核验（宿主侧真实运行测试——不经 Agent 声明）
vp = host_verify(ws_r)
host_ok = bool(vp) and vp.returncode == 0 and "ALL TESTS PASSED" in (
    vp.stdout or "")
check("R4 宿主独立核验：修复后测试真实通过（host_observed）", host_ok,
      f"rc={getattr(vp, 'returncode', None)} out={(vp.stdout or '')[:120]!r}"
      f" err={(vp.stderr or '')[:200]!r}")
check("R5 台账 completed 不变量 + 至少一条核验步（REPLAN 轮询超时步"
      "unverified=设计内，completed 仅在全核验后写入）",
      rec_r.get("status") == "completed"
      and any(e.get("verified") for e in rec_r.get("steps_log") or []),
      "status=" + str(rec_r.get("status")) + " steps=" + json.dumps(
          rec_r.get("steps_log"), ensure_ascii=False)[:300])

# Agent 声明（agent_claimed 级——不升级为执行事实）
env_r = TLH._rebuild_env(_load_index(ctx_r)[tid_r], ctx_r)
resp_r = ""
try:
    resp_r = str(cli.final_response(env_r.conversation_id).get(
        "response") or "")
except Exception:                             # noqa: BLE001
    resp_r = ""
check("R6 final_response 非空（agent_claimed）", bool(resp_r.strip()),
      resp_r[:150])

# 五段落图（真实 _tl_on_terminal，report=loop.report() 正确形状）
kg_r2, shared_r = terminal_to_graph(ctx_r, tid_r, ev_r_term or
                                    {"terminal": True, "task_id": tid_r,
                                     "report": None, "reply": ""})
xnodes = [n for n in kg_r2.nodes.values()
          if (n.extra_attrs or {}).get("type") == "collab_experience"]
aonodes = [n for n in kg_r2.nodes.values()
           if (n.extra_attrs or {}).get("type") == "collab_action_outcome"]
check("R7 collab_experience 落图（M1）", bool(xnodes),
      str(len(xnodes)))
check("R8 collab_action_outcome 落图（M3.3）", bool(aonodes),
      str(len(aonodes)))
ev_levels = set()
if aonodes:
    _xl = str(aonodes[0].extra_attrs.get("evidence_levels") or "")
    if _xl:
        try:
            ev_levels = set(json.loads(_xl))
        except json.JSONDecodeError:
            ev_levels = {lv for lv in ("host_observed",
                                       "externally_observed",
                                       "agent_claimed") if lv in _xl}
    else:                                     # 旧形状：从截断 JSON 前缀推
        ev_raw = str(aonodes[0].extra_attrs.get("evidence") or "")
        try:
            ev_levels = {e.get("epistemic")
                         for e in json.loads(ev_raw)}
        except json.JSONDecodeError:
            ev_levels = {lv for lv in ("host_observed",
                                       "externally_observed",
                                       "agent_claimed") if lv in ev_raw}
check("R9 三级证据齐备（host_observed/externally_observed/agent_claimed）",
      {"host_observed", "externally_observed", "agent_claimed"} <= ev_levels,
      str(ev_levels))
try:
    gassoc = json.loads(aonodes[0].extra_attrs.get(
        "guidance_evidence_assoc") or "[]") if aonodes else []
except json.JSONDecodeError:
    gassoc = str(aonodes[0].extra_attrs.get("guidance_evidence_assoc") or "")
check("R10 guidance-证据关联结构在位（本轮无指导 → 空表合法）",
      isinstance(gassoc, (list, str)), str(gassoc)[:120])

# recall（M2/M3 检索在真实经验上）
cur, sup, fbs = recall_kg(kg_r2, "修复 mood_counter 步进缺陷并跑测试")
check("R11 recall 命中真实经验", bool(cur or fbs),
      f"cur={len(cur)} fb={len(fbs)}")

print(f"\n=== R 全链完成（耗时 {dur:.0f}s）===", flush=True)
R_OK = not FAILURES

# ══ C/T 对照（首跑成功才做——M4.1 任务书）═══════════════════════
if R_OK:
    FAILURES.clear(); TOTAL[0] = 0
    # Control：无指导 brief
    ws_c = mk_task_ws("ws_ctl", BUG_CAP_BROKEN)
    kg_c, ctx_c = mk_ctx("ctl", ws_c)
    res_c = TLH.propose_goal(
        ctx_c, "委派修复 mood_counter.py：next_mood 等级+1、上限 5，"
        "当前上限错误。修复后运行 test_mood.py 确认全部通过。",
        source="haru", expected={
            "understanding": "上限错误（4 而非 5）",
            "expected": ["test_mood.py 全部通过"], "origin": "haru"})
    tid_c = (res_c or {}).get("task_id")
    TLH.handle("批准任务", ctx_c)
    dec_c, _ev_c = drive_to_terminal(ctx_c, tid_c)
    rec_c = (json.load(open(ctx_c["config"]["taskloop"]["ledger_path"],
                            encoding="utf-8")) or {}).get(tid_c) or {}
    vp_c = host_verify(ws_c)
    ctl_ok = bool(vp_c) and vp_c.returncode == 0
    print(f"[CTL] decisions={dec_c} host_verify={ctl_ok} "
          f"耗时同流程", flush=True)
    check("C1 Control 真实执行完成（宿主核验）", ctl_ok,
          f"dec={dec_c} rc={getattr(vp_c, 'returncode', None)}")

    # Treatment：带 M3.2 指导（验证要求类——进 env_state，Agent 真实收到）
    ws_t = mk_task_ws("ws_trt", BUG_CAP_BROKEN)
    kg_t, ctx_t = mk_ctx("trt", ws_t)
    guidance = ("[验证要求] 修复完成后必须实际运行 python test_mood.py，"
                "并把命令输出原文放进最终回复。")
    res_t = TLH.propose_goal(
        ctx_t, "委派修复 mood_counter.py：next_mood 等级+1、上限 5，"
        "当前上限错误。修复后运行 test_mood.py 确认全部通过。",
        source="haru", expected={
            "understanding": "上限错误（4 而非 5）",
            "expected": ["test_mood.py 全部通过"], "origin": "haru"})
    tid_t = (res_t or {}).get("task_id")
    TLH.handle("批准任务", ctx_t)
    # M3.2 指导注入：写进 env_state（idle_step 每步从 env_state 重建
    # env——首拍 submit 前注入即真实进 brief；approve 分支同款载体）
    idx_t = _load_index(ctx_t)
    idx_t[tid_t].setdefault("env_state", {})["guidance_append"] = guidance
    idx_t[tid_t].setdefault("action_adaptation", {
        "guidance_append": guidance,
        "verification_requirements": ["运行测试并附输出"],
        "avoidance_guidance": [], "action_guidance": [], "adopted": None})
    TLH._save_index(ctx_t, idx_t)
    dec_t, _ev_t = drive_to_terminal(ctx_t, tid_t)
    rec_t = (json.load(open(ctx_t["config"]["taskloop"]["ledger_path"],
                            encoding="utf-8")) or {}).get(tid_t) or {}
    vp_t = host_verify(ws_t)
    trt_ok = bool(vp_t) and vp_t.returncode == 0
    check("T1 Treatment 真实执行完成（宿主核验）", trt_ok,
          f"dec={dec_t} rc={getattr(vp_t, 'returncode', None)}")
    # 指导是否真的进了 Agent 收到的指令（externally_observed）
    env_t = TLH._rebuild_env(_load_index(ctx_t)[tid_t], ctx_t)
    got_guidance = any("必须实际运行" in (s or "")
                       for s in env_t.received_initials)
    check("T2 指导真实进入 Agent 指令（externally_observed）", got_guidance,
          str(env_t.received_initials)[:150])
    # 采纳判定（M3.2 judge_adopted 在真实 final_response 上）
    try:
        resp_t = str(cli.final_response(env_t.conversation_id).get(
            "response") or "")
    except Exception:                         # noqa: BLE001
        resp_t = ""
    adopted_t = collab_eval.judge_adopted(guidance, resp_t)
    check("T3 Treatment 采纳判定在真实声明上运行（声明级）",
          isinstance(adopted_t, dict) and "adopted" in adopted_t,
          f"adopted={adopted_t} resp={resp_t[:120]}")
    # 对照记录（不宣称因果——M3.3 归因纪律）
    print(f"[C/T] control={ctl_ok} treatment={trt_ok} adopted={adopted_t} "
          f"（correlational，不宣称因果）", flush=True)
    check("T4 对照结果如实记录", isinstance(ctl_ok, bool)
          and isinstance(trt_ok, bool))

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})", flush=True)
if not R_OK:
    print("（R 段失败——C/T 未执行，符合任务书门槛）")
shutil.rmtree(ROOT, ignore_errors=True)
sys.exit(1 if FAILURES else 0)
