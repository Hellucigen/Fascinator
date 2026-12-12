# -*- coding: utf-8 -*-
"""FAS Collaborative Work M4.2 — 真实验证：可靠性 + 成本观测（2026-11-21）。

默认跳过；真跑需 FAS_M42_REAL=1 且真实 Agent Server 可达。
前置（M4.1 已验证）：Qwen MaaS LLM 配置 + agent_settings 全工具通道。
M4.2 验证点（任务书 §四）：
  R1 长（>45s）任务不被错误终止（REPLAN 续等 → COMPLETED）
  R2 usage 真实观测链（server events → get_usage → 台账记录）
  R3 token 预算闸在真实任务上配置生效（未超限=不截停；如实记录用量）
  R4 final_response / 三级证据 / 终态评价 / 经验写回 / recall 全链
运行：python tests/test_collab_m42_real_run.py   （无 FAS_M42_REAL=1 → SKIP）
"""
import ast
import json
import logging
import os
import shutil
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


REAL = os.environ.get("FAS_M42_REAL") == "1"
SERVER = os.environ.get("FAS_M42_SERVER", "http://127.0.0.1:8020")
if not REAL:
    print("SKIP — set FAS_M42_REAL=1 且启动真实 OpenHands Agent Server 后运行")
    sys.exit(0)

# M4.2 成本保护确认后才允许真跑（闸门断言在 D 组——Mock 已验证）
cli0 = AgentServerClient(CollabConfig(base_url=SERVER))
if not cli0.ping():
    print(f"SKIP — 真实 Agent Server 不可达：{SERVER}")
    sys.exit(0)
print(f"REAL RUN — server {SERVER} ok", flush=True)

_secret = json.load(open(os.path.join(_r, "data", "llm_secret.json"),
                         encoding="utf-8"))
AGENT_SETTINGS = {"agent_kind": "openhands", "llm": {
    "model": "openai/qwen3.8-flash",
    "base_url": os.environ.get(
        "FAS_M42_LLM_BASE",
        "https://maas.qianwenaiapi.com/compatible-mode/v1"),
    "api_key": _secret["api_key"], "usage_id": "fas-m42",
    "temperature": 0.1, "max_output_tokens": 4096}}
# server 持久化根（真实 server cwd=E:/Project/FAS-Companion）
SRV_ROOT = os.environ.get("FAS_M42_SERVER_ROOT",
                          "E:/Project/FAS-Companion/workspace")
# 独立 token 预算闸（M4.1 实测单任务 ~17 万 tokens；300K 留裕量，
# 超限即 interrupt——独立于 OpenHands 内部失效的金额闸）
MAX_TOKENS = int(os.environ.get("FAS_M42_MAX_TOKENS", "300000"))

ROOT = tempfile.mkdtemp(prefix="m42_real_")


def mk_task_ws():
    ws = os.path.join(ROOT, "ws")
    os.makedirs(ws, exist_ok=True)
    with open(os.path.join(ws, "str_utils.py"), "w", encoding="utf-8") as f:
        f.write('"""字符串工具（含一个待修复缺陷）。"""\n\n\n'
                "def shout(s: str) -> str:\n"
                '    """大写并加感叹号。"""\n'
                "    return s.upper()\n")
    with open(os.path.join(ws, "test_str.py"), "w", encoding="utf-8") as f:
        f.write("from str_utils import shout\n\n"
                "assert shout('hi') == 'HI!', 'hi -> HI!'\n"
                "assert shout('go') == 'GO!', 'go -> GO!'\n"
                "print('ALL TESTS PASSED')\n")
    return ws


def mk_ctx(name, ws):
    kg = KnowledgeGraph()
    cfg = {"taskloop": {
        "enabled": True, "parse_enabled": True, "adapters": ["agent"],
        "index_path": os.path.join(ROOT, name + "_tasks.json"),
        "ledger_path": os.path.join(ROOT, name + "_ledger.json"),
        "queue_path": os.path.join(ROOT, name + "_queue.json"),
        "agent_server_url": SERVER,
        "agent_workspace": ws,
        "agent_poll_deadline_s": 45.0,      # 刻意用旧默认值——验证 REPLAN
        # 续等跨越多个窗口（任务 >45s 不被错误终止）
        "agent_max_tokens_per_run": MAX_TOKENS,
        "agent_settings": AGENT_SETTINGS,
        "agent_server_root": SRV_ROOT,
        "max_actions_per_turn": 1, "step_cap": 16},
        "expression_decision_v2": True}
    ctx = {"config": cfg, "kg": kg, "engine": None, "busy": lambda: False,
           "nlp": types.SimpleNamespace(ask=lambda topic, u: json.dumps(
               {"preds": ["agent:responded"], "constraints": {}}))}
    return kg, ctx


def drive(ctx, tid, max_idle=20):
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
    for py in (sys.executable, "python", "py"):
        try:
            p = __import__("subprocess").run(
                [py, "test_str.py"], cwd=ws, capture_output=True,
                text=True, timeout=60, encoding="utf-8", errors="replace")
            if p.returncode == 0 or "No module named" not in (p.stderr or ""):
                return p
        except Exception:                     # noqa: BLE001
            continue
    return None


ws_r = mk_task_ws()
kg_r, ctx_r = mk_ctx("run", ws_r)
# server_root 接进 taskloop_host 的 CollabConfig（_build_env/_rebuild_env）
ctx_r["config"]["taskloop"]["agent_server_root"] = SRV_ROOT

goal_r = ("委派修复 str_utils.py：shout 应返回大写+感叹号，当前缺少感叹号。"
          "修复后运行 test_str.py 确认全部通过。")
res_r = TLH.propose_goal(ctx_r, goal_r, source="haru", expected={
    "understanding": "shout 缺少感叹号",
    "why": "真实执行可靠性 + 成本观测验证（M4.2）",
    "expected": ["test_str.py 两条断言全部通过"],
    "limits": "只改工作区内文件",
    "approach": "委派 OpenHands Agent（真实 LLM）", "origin": "haru"})
tid_r = (res_r or {}).get("task_id")
check("R0 提案+批准", (res_r or {}).get("kind") == "proposed"
      and TLH.handle("批准任务", ctx_r).get("kind") == "approved")

print("… 真实 Agent 执行中（deadline=45s 窗口 × N，预算闸 300K tokens）…",
      flush=True)
t0 = time.time()
dec_r, ev_r = drive(ctx_r, tid_r)
dur = time.time() - t0
print(f"    decisions={dec_r} 耗时={dur:.0f}s", flush=True)
check("R1 长(>45s)任务不被错误终止（REPLAN 续等 → COMPLETED）",
      "COMPLETED" in dec_r, f"{dec_r} dur={dur:.0f}s")
check("R1b REPLAN 续等真实发生（跨窗口等待）", "REPLAN" in dec_r,
      str(dec_r))

rec_r = (json.load(open(ctx_r["config"]["taskloop"]["ledger_path"],
                        encoding="utf-8")) or {}).get(tid_r) or {}
vp = host_verify(ws_r)
host_ok = bool(vp) and vp.returncode == 0 and "ALL TESTS PASSED" in (
    vp.stdout or "")
check("R2 宿主独立核验（host_observed）", host_ok,
      f"rc={getattr(vp, 'returncode', None)} out={(vp.stdout or '')[:100]!r}")

env_r = TLH._rebuild_env(_load_index(ctx_r)[tid_r], ctx_r)
check("R3 usage 真实观测链（server events → get_usage）",
      bool(env_r and (env_r._usage_total() or 0) > 0),
      f"tokens={env_r._usage_total() if env_r else None}")
check("R4 预算闸配置生效且未误截停（未超限 → 任务完成）",
      env_r.budget_stopped is False
      and (env_r._usage_total() or 0) <= MAX_TOKENS,
      f"stopped={env_r.budget_stopped} tokens={env_r._usage_total()}")

resp_r = ""
try:
    resp_r = str(cli0.final_response(env_r.conversation_id).get(
        "response") or "")
except Exception:                             # noqa: BLE001
    resp_r = ""
check("R6 final_response 可获取（agent_claimed）", bool(resp_r.strip()),
      resp_r[:120])

# 五段落图（真实 _tl_on_terminal）
app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
fn_src = None
for node in ast.walk(ast.parse(app_src)):
    if isinstance(node, ast.FunctionDef) and node.name == "_tl_on_terminal":
        fn_src = ast.get_source_segment(app_src, node)
        break
kg_t = KnowledgeGraph()
shared = []
stub_g = {
    "kg": kg_t, "engine": types.SimpleNamespace(
        mark_active=lambda nid: shared.append(("mark_active", nid))),
    "_save": lambda: None, "time": time, "os": os, "json": json,
    "Node": Node, "Edge": Edge, "now_str": lambda: "2026-11-21 00:00:00",
    "logger": logging.getLogger("m42_stub"), "logging": logging,
    "threading": threading,
    "_proactive_share": lambda text, refs=None: shared.append(
        ("share", text[:40])),
    "_tl_ctx": lambda: ctx_r,
    "_living_queue": [], "_living_queue_lock": threading.Lock(),
    "_charon_deliver": lambda *a, **k: None,
    "taskloop_host": TLH, "collab_eval": collab_eval,
    "collab_bridge": __import__("collab_bridge"),
    "config": ctx_r["config"],
}
mod = types.ModuleType("app_stub_m42")
mod.__dict__.update(stub_g)
exec(compile(fn_src, "_tl_on_terminal", "exec"), mod.__dict__)
mod._tl_on_terminal(dict(ev_r or {"terminal": True, "task_id": tid_r,
                                  "report": None, "reply": ""}))
xnodes = [n for n in kg_t.nodes.values()
          if (n.extra_attrs or {}).get("type") == "collab_experience"]
aonodes = [n for n in kg_t.nodes.values()
           if (n.extra_attrs or {}).get("type") == "collab_action_outcome"]
check("R7 经验落图（防重后唯一）", len(xnodes) == 1, str(len(xnodes)))
check("R8 verdict=success（真实完成 + 独立核验）",
      xnodes and xnodes[0].extra_attrs.get("verdict") == "success",
      str(xnodes[0].extra_attrs.get("verdict")) if xnodes else "none")
check("R9 action_outcome 落图 + 三级证据", bool(aonodes)
      and {"host_observed", "externally_observed", "agent_claimed"}
      <= set(json.loads(aonodes[0].extra_attrs.get("evidence_levels")
                        or "[]")), str(bool(aonodes)))
check("R5 usage 进经验节点（真实观测 token 数，不编造）",
      bool(xnodes and xnodes[0].extra_attrs.get("agent_tokens")),
      str(xnodes[0].extra_attrs.get("agent_tokens")
          if xnodes else "no-node"))
cur, sup, fbs = collab_eval.recall_collab_experience_full(
    kg_t, "修复 str_utils 的 shout 并跑测试")
# recall_full 的 cur 无 inject 字段（M2 版才有）——按 verdict 查
check("R10 recall 命中真实经验（success 判定）",
      bool(cur) and cur[0].get("verdict") == "success",
      f"cur={json.dumps(cur, ensure_ascii=False)[:150]}")

print(f"\n=== M42 真实验证完成（耗时 {dur:.0f}s，"
      f"tokens≈{env_r._usage_total() if env_r else '?'}）===", flush=True)
print(f"{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})", flush=True)
shutil.rmtree(ROOT, ignore_errors=True)
sys.exit(1 if FAILURES else 0)
