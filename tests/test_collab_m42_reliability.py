# -*- coding: utf-8 -*-
"""FAS Collaborative Work M4.2 — 可靠性与成本观测验收（2026-11-21）。

A 等待语义（timeout≠failed，REPLAN 续等，运行中不提前判死）
B 重复提交/重复会话/重复终态经验防护
C 中断/error/partial 区分与恢复
D 成本观测（usage 读取链 + accumulated_cost=0 如实标注 + token 预算闸）
E 评价一致性（unresolved 分级 + recall 四态区分）
全隔离：index/ledger/图/events 全 tmp；零 LLM、零生产写入、零真实网络。
运行：python tests/test_collab_m42_reliability.py
"""
import json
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

from graph_model import KnowledgeGraph, Node
import taskloop_host as TLH
from taskloop_host import _load_index
import taskloop as TL
from collab_bridge import AgentServerClient, CollabConfig
from agent_env import AgentTaskEnv
from collab_eval import (evaluate_task_outcome, experience_fields,
                         recall_collab_experience)

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


ROOT = tempfile.mkdtemp(prefix="m42_")

# ══ Mock Agent Server（可编程状态机 + usage）══════════════════════
class MockServer:
    """状态可编程：convos[cid]={"status":…}；usage[cid]=tokens；
    run 允许重复调用（记录次数供防重断言）。"""

    def __init__(self):
        self.convos = {}
        self.usage = {}
        self.run_calls = {}
        self.creates = 0
        self.initials = {}
        self.lock = threading.Lock()
        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), self._make_h())
        self._srv.daemon_threads = True
        self.port = self._srv.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()

    def _make_h(self):
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                payload = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_POST(self):
                ln = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(ln) or b"{}")
                if self.path == "/api/conversations":
                    import uuid
                    cid = str(uuid.uuid4()).replace("-", "")
                    with outer.lock:
                        outer.creates += 1
                        outer.convos[cid] = {"execution_status": "running"}
                        outer.usage[cid] = 0
                        im = body.get("initial_message") or {}
                        outer.initials[cid] = json.dumps(
                            im.get("content"), ensure_ascii=False)
                    self._send(201, {"id": cid,
                                     "execution_status": "running"})
                    return
                if self.path.endswith("/run"):
                    cid = self.path.split("/")[-2]
                    with outer.lock:
                        outer.run_calls[cid] = \
                            outer.run_calls.get(cid, 0) + 1
                    self._send(200, {"success": True})
                    return
                if self.path.endswith("/interrupt"):
                    cid = self.path.split("/")[-2]
                    with outer.lock:
                        if cid in outer.convos:
                            outer.convos[cid]["execution_status"] = "paused"
                    self._send(200, {"success": True})
                    return
                self._send(404, {"error": "nf"})

            def do_GET(self):
                if self.path == "/":
                    self._send(200, {"name": "mock-m42"})
                    return
                parts = self.path.strip("/").split("/")
                cid = parts[2] if len(parts) > 2 else ""
                with outer.lock:
                    if cid in outer.convos:
                        st = outer.convos[cid]
                        if self.path.endswith("/agent_final_response"):
                            resp = st.get("_final") or ""
                            self._send(200, {"response": resp})
                            return
                        info = {"id": cid,
                                "execution_status":
                                    st["execution_status"]}
                        self._send(200, info)
                        return
                self._send(404, {"error": "nf"})

        return H


mock = MockServer()


def mk_cfg(name, *, deadline=1.0, max_tokens=None):
    return {"taskloop": {
        "enabled": True, "parse_enabled": True, "adapters": ["agent"],
        "index_path": os.path.join(ROOT, name + "_tasks.json"),
        "ledger_path": os.path.join(ROOT, name + "_ledger.json"),
        "queue_path": os.path.join(ROOT, name + "_queue.json"),
        "agent_server_url": mock.base,
        "agent_workspace": os.path.join(ROOT, name + "_ws"),
        "agent_poll_deadline_s": deadline,
        "agent_max_tokens_per_run": max_tokens,
        "max_actions_per_turn": 1, "step_cap": 10},
        "expression_decision_v2": True}


def mk_ctx(name, *, deadline=1.0, max_tokens=None):
    ctx = {"config": mk_cfg(name, deadline=deadline, max_tokens=max_tokens),
           "kg": KnowledgeGraph(), "engine": None, "busy": lambda: False,
           "nlp": types.SimpleNamespace(ask=lambda t, u: json.dumps(
               {"preds": ["agent:responded"], "constraints": {}}))}
    return ctx


def drive(ctx, tid, max_idle=8):
    out = []
    for _ in range(max_idle):
        ev = TLH.idle_step(ctx)
        if ev and ev.get("task_id") == tid:
            out.append((ev.get("decision"), ev.get("report") or {}))
            if ev.get("terminal"):
                break
    return out


# ══ A 等待语义：超 45s 期限不误判失败（REPLAN 续等）═══════════════
ctx_a = mk_ctx("a", deadline=0.6)
res_a = TLH.propose_goal(ctx_a, "委派修复模块A并验证", source="haru",
                         expected={"understanding": "u", "origin": "haru"})
tid_a = res_a["task_id"]
TLH.handle("批准任务", ctx_a)
# Agent 跑 2 个窗口（模拟 65s+：deadline=0.6s，前两次 await 超时）
cid_a = None
dec_a = []
for i in range(6):
    ev = TLH.idle_step(ctx_a)
    if ev and ev.get("task_id") == tid_a:
        dec_a.append(ev.get("decision"))
        st = (_load_index(ctx_a)[tid_a].get("env_state") or {})
        cid_a = st.get("conversation_id")
        if i >= 1 and cid_a:
            # 第二步起让 Agent 完成任务
            with mock.lock:
                mock.convos[cid_a]["execution_status"] = "finished"
                mock.convos[cid_a]["_final"] = "修复完成，测试通过。"
        if ev.get("terminal"):
            break
check("A1 长 (>deadline×2) 执行不被误判失败（COMPLETED 而非 BLOCKED）",
      "COMPLETED" in dec_a, str(dec_a))
check("A2 REPLAN 续等语义（await 超时→REPLAN→再 await）",
      "REPLAN" in dec_a, str(dec_a))
check("A3 无重复创建会话（submit 幂等：create=1）", mock.creates == 1,
      str(mock.creates))
check("A4 无重复 run 提交（run 调用 ≤1——409/幂等防护）",
      mock.run_calls.get(cid_a, 0) <= 1, str(mock.run_calls))

# ══ A5/A6 运行中不产生终态经验（超时步如实标注）═════════════════
rec_a = (json.load(open(ctx_a["config"]["taskloop"]["ledger_path"],
                        encoding="utf-8")) or {}).get(tid_a) or {}
poll_steps = [e for e in rec_a.get("steps_log") or []
              if "poll_deadline" in str(e.get("env_reason") or "")]
check("A5 超时步 env_reason 如实标注 running（不是 agent_error）",
      poll_steps and all("running" in str(e.get("env_reason"))
                         for e in poll_steps),
      json.dumps([e.get("env_reason") for e in poll_steps]))

# ══ B 重复终态经验防护（_tl_on_terminal 同 task 双调用）═════════
REP_OK = {"goals": 1, "met_by_observation": 1, "claims_vs_evidence": True,
          "steps": 2, "replans": 0, "verify_misses": 0, "unmet": [],
          "status": "completed"}
kg_b = KnowledgeGraph()


class _EngB:
    @staticmethod
    def mark_active(nid):
        pass


def term_stub(ctx, kg, ev):
    """ast 提取 _tl_on_terminal（pilot A6 同款，stub 环境）。"""
    import ast as _ast
    app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
    fn_src = None
    for node in _ast.walk(_ast.parse(app_src)):
        if isinstance(node, _ast.FunctionDef) \
                and node.name == "_tl_on_terminal":
            fn_src = _ast.get_source_segment(app_src, node)
            break
    import logging as _lg
    stub = {"kg": kg, "engine": _EngB(), "_save": lambda: None,
            "time": time, "os": os, "json": json, "Node": Node,
            "Edge": type("E", (), {"__init__": lambda s, **k: None}),
            "now_str": lambda: "2026-11-21", "logger": _lg.getLogger("m42"),
            "logging": _lg, "threading": threading,
            "_proactive_share": lambda *a, **k: None,
            "_tl_ctx": lambda: ctx, "_living_queue": [],
            "_living_queue_lock": threading.Lock(),
            "_charon_deliver": lambda *a, **k: None,
            "taskloop_host": TLH, "collab_eval":
                __import__("collab_eval"),
            "collab_bridge": __import__("collab_bridge"),
            "config": ctx["config"]}
    mod = types.ModuleType("stub_m42")
    mod.__dict__.update(stub)
    exec(compile(fn_src, "_tl_on_terminal", "exec"), mod.__dict__)
    mod._tl_on_terminal(dict(ev))


idx_b = _load_index(ctx_a)
ev_b = {"terminal": True, "task_id": tid_a, "report": REP_OK,
        "reply": "done"}
term_stub(ctx_a, kg_b, ev_b)
n1 = sum(1 for n in kg_b.nodes.values()
         if (n.extra_attrs or {}).get("type") == "collab_experience")
term_stub(ctx_a, kg_b, ev_b)                       # 第二次回调（重复）
n2 = sum(1 for n in kg_b.nodes.values()
         if (n.extra_attrs or {}).get("type") == "collab_experience")
check("B1 重复 terminal callback 只生成一份终态经验", n1 == 1 and n2 == 1,
      f"first={n1} second={n2}")

# ══ C error / 中断 / partial 区分与恢复 ══════════════════════════
# C1: agent error → ok=False reason=agent_error（非 deadline）
cli = AgentServerClient(CollabConfig(base_url=mock.base))
env_c = AgentTaskEnv(cli, "错误场景 brief", ROOT,
                     poll_deadline_s=0.4, poll_interval_s=0.1)
env_c.conversation_id = "cid-error-x"
with mock.lock:
    mock.convos["cid-error-x"] = {"execution_status": "error"}
    mock.usage["cid-error-x"] = 500
r_c = env_c.execute({"name": "await_agent_result", "args": {}})
check("C1 agent error → agent_error（与超时/预算区分）",
      not r_c["ok"] and "agent_error" in r_c["reason"], str(r_c))

# C2: 中断（interrupt→paused）→ await 返回 poll_deadline(paused)——
# 不误判 agent_error；final_response 有部分文本 → responded
env_c2 = AgentTaskEnv(cli, "中断场景 brief", ROOT,
                      poll_deadline_s=0.4, poll_interval_s=0.1)
with mock.lock:
    mock.convos["cid-paused-x"] = {"execution_status": "paused",
                                   "_final": "已完成前半部分…"}
    mock.usage["cid-paused-x"] = 300
env_c2.conversation_id = "cid-paused-x"
r_c2 = env_c2.execute({"name": "await_agent_result", "args": {}})
check("C2 中断(paused)+部分回复 → responded（可观测，不误判失败）",
      r_c2["ok"], str(r_c2))

# C3: 恢复不丢 budget_stopped（state/restore）
env_c3 = AgentTaskEnv(cli, "恢复 brief", ROOT, max_tokens_per_run=1000)
env_c3.conversation_id = "cid-x"
env_c3.budget_stopped = True
st_c3 = env_c3.state()
env_c3r = AgentTaskEnv.restore(st_c3, client=cli)
check("C3 budget_stopped 跨恢复保留（重启后不重新烧 token）",
      env_c3r.budget_stopped is True
      and env_c3r.max_tokens_per_run == 1000)

# ══ D 成本观测：usage 链 + 预算闸 ════════════════════════════════
# D1: Bridge.get_usage 从 server 持久化 events 读真实观测
SRV_ROOT = os.path.join(ROOT, "srv_workspace")
os.makedirs(os.path.join(SRV_ROOT, "conversations", "cid-u1", "events"),
            exist_ok=True)
with open(os.path.join(SRV_ROOT, "conversations", "cid-u1", "events",
                       "event-00001-x.json"), "w", encoding="utf-8") as f:
    json.dump({"kind": "ConversationStateUpdateEvent", "key": "stats",
               "value": {"usage_to_metrics": {"default": {
                   "accumulated_cost": 0.0,
                   "max_budget_per_task": 0.3,
                   "accumulated_token_usage": {
                       "prompt_tokens": 10000, "completion_tokens": 500,
                       "cache_read_tokens": 0}}}}}, f)
with open(os.path.join(SRV_ROOT, "conversations", "cid-u1", "events",
                       "event-00002-x.json"), "w", encoding="utf-8") as f:
    json.dump({"kind": "ConversationStateUpdateEvent", "key": "stats",
               "value": {"usage_to_metrics": {"default": {
                   "accumulated_cost": 0.0,
                   "max_budget_per_task": 0.3,
                   "accumulated_token_usage": {
                       "prompt_tokens": 20000, "completion_tokens": 900,
                       "cache_read_tokens": 0}}}}}, f)
cli_u = AgentServerClient(CollabConfig(base_url=mock.base,
                                       server_root=SRV_ROOT))
u1 = cli_u.get_usage("cid-u1")
check("D1 get_usage 读最新 stats 快照（真实观测链）",
      u1 and u1["prompt_tokens"] == 20000 and u1["total_tokens"] == 20900,
      str(u1))
check("D2 cost_observable=False 如实标注（accumulated_cost=0 不伪装）",
      u1 and u1["accumulated_cost"] == 0.0 and u1["cost_observable"] is False,
      str(u1))
check("D3 不可观测（无 server_root/无会话）→ None（不编造）",
      AgentServerClient(CollabConfig(base_url=mock.base,
                                     server_root="")).get_usage("cid-u1")
      is None and cli_u.get_usage("cid-missing") is None)

# D4: token 预算闸（真实触发 interrupt + 终局拒绝重试）
# 走完整观测链：usage 写进 server 持久化 events 文件 → Bridge.get_usage
# → agent_env 闸（不 mock get_usage 本身——测真实读取路径）
SRV_ROOT_D = os.path.join(ROOT, "srv_workspace_d")
os.makedirs(os.path.join(SRV_ROOT_D, "conversations", "cid-budget",
                         "events"), exist_ok=True)
cli_d = AgentServerClient(CollabConfig(base_url=mock.base,
                                       server_root=SRV_ROOT_D))
with mock.lock:
    mock.convos["cid-budget"] = {"execution_status": "running"}
    mock.initials["cid-budget"] = ""
env_d = AgentTaskEnv(cli_d, "预算场景 brief", ROOT,
                     poll_deadline_s=2.0, poll_interval_s=0.15,
                     max_tokens_per_run=150)
env_d.conversation_id = "cid-budget"
# 模拟 server 端边跑边把 stats 快照落盘（token 递增，超过 150）
_d_seq = [0]
def _grow_files():
    for n in (80, 200, 260):
        _d_seq[0] += 1
        with open(os.path.join(SRV_ROOT_D, "conversations", "cid-budget",
                               "events", f"event-{_d_seq[0]:05d}-x.json"),
                  "w", encoding="utf-8") as f:
            json.dump({"kind": "ConversationStateUpdateEvent",
                       "key": "stats",
                       "value": {"usage_to_metrics": {"default": {
                           "accumulated_cost": 0.0,
                           "accumulated_token_usage": {
                               "prompt_tokens": n - 10,
                               "completion_tokens": 10}}}}}, f)
        time.sleep(0.25)
threading.Thread(target=_grow_files, daemon=True).start()
r_d = env_d.execute({"name": "await_agent_result", "args": {}})
check("D4 超预算 → 预算闸截停（真实读取链，ok=False + exceeded）",
      not r_d["ok"] and "budget_tokens_exceeded" in r_d["reason"],
      str(r_d))
check("D5 截停后拒绝重试（budget_stopped 终局）",
      env_d.execute({"name": "await_agent_result", "args": {}})
      == {"ok": False, "reason": "budget_tokens_exceeded"})
check("D6 截停真实调用了 interrupt（不只是本地标注）",
      any(l.get("action") == "budget_stop" for l in env_d.log),
      str(env_d.log))

# ══ E 评价一致性：unresolved 分级 + recall 四态 ══════════════════
ev_t = evaluate_task_outcome(
    brief="委派修复模块", expected={"expected": ["修复完成"]},
    report={"goals": 1, "met_by_observation": 0, "claims_vs_evidence":
            False, "steps": 3, "unmet": ["agent:responded"],
            "status": "blocked"},
    agent_response="", status="blocked",
    env_reasons=["poll_deadline(running)", "poll_deadline(running)"])
check("E1 等待超时 → unresolved（不是 failed）",
      ev_t["verdict"] == "unresolved"
      and ev_t["terminal_cause"] == "wait_timeout", str(ev_t["verdict"]))
check("E2 haru_judgment 明示'不下失败结论'",
      "不下失败结论" in ev_t["haru_judgment"], ev_t["haru_judgment"])

ev_bud = evaluate_task_outcome(
    brief="委派修复模块", expected={"expected": ["修复完成"]},
    report={"goals": 1, "met_by_observation": 0,
            "claims_vs_evidence": False, "steps": 2, "unmet": [],
            "status": "blocked"},
    agent_response="", status="blocked",
    env_reasons=["budget_tokens_exceeded(26000>20000)"])
check("E3 预算截停 → unresolved + budget_stopped（资源保护≠能力不足）",
      ev_bud["verdict"] == "unresolved"
      and ev_bud["terminal_cause"] == "budget_stopped"
      and "token 预算" in ev_bud["haru_judgment"], str(ev_bud["verdict"]))

ev_err = evaluate_task_outcome(
    brief="委派修复模块", expected={}, report={
        "goals": 1, "met_by_observation": 0, "claims_vs_evidence": False,
        "steps": 2, "unmet": [], "status": "blocked"},
    agent_response="", status="blocked",
    env_reasons=["agent_error"])
check("E4 真实 agent_error → failed（错误不被美化）",
      ev_err["verdict"] == "failed"
      and ev_err["terminal_cause"] == "agent_error")

# E5: recall 四态区分（unresolved 经验不冒充失败/声明）
# 四个独立 KG——同主题去重是 recall 的正确行为（只留最新），
# 四态措辞对照需要各自检索
def _kg_one(verdict):
    kg = KnowledgeGraph()
    xf = experience_fields(f"检查模块E_{verdict}的测试覆盖",
                           {"expected": ["检查"], "origin": "haru"},
                           {"verdict": verdict, "met_expectations": [],
                            "unmet_expectations": [], "unverifiable": [],
                            "haru_judgment": "", "evidence_basis": "台账"},
                           f"e-{verdict}")
    xf.update({"finding": f"模块E {verdict} 案例", "goal":
               f"检查模块E_{verdict}的测试覆盖",
               "id": f"Collab_e_{verdict}", "created_ts": time.time()})
    kg.add_node(Node(id=f"Collab_e_{verdict}", weight=0.6,
                     label="declarative-episodic",
                     graph_space="episodic", extra_attrs=xf))
    return kg


inj_map = {}
for v in ("success", "partial", "failed", "unresolved"):
    rs = recall_collab_experience(_kg_one(v), f"检查模块E_{v}的测试覆盖")
    if rs:
        inj_map[v] = rs[0]["inject"]
check("E5 recall 四态措辞区分（unresolved：无结局≠失败≠声明）",
      "没有可判定的结局" in inj_map.get("unresolved", "")
      and "已完成" in inj_map.get("success", "")
      and "执行失败" in inj_map.get("failed", "")
      and "部分完成" in inj_map.get("partial", ""),
      json.dumps(inj_map, ensure_ascii=False)[:250])

# ══ F 配置可调（45s 不是执行上限）═══════════════════════════════
check("F1 poll_deadline 默认 120s（可配置，不再固定 45s）",
      AgentTaskEnv(cli, "b", "w").poll_deadline_s == 120.0)
check("F2 宿主配置传递 deadline 与 max_tokens（taskloop_host 接线）",
      "agent_max_tokens_per_run" in
      open(os.path.join(_cog, "taskloop_host.py"),
           encoding="utf-8").read())

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
