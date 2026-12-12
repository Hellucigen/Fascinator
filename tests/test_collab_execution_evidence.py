# -*- coding: utf-8 -*-
"""Execution Evidence & Behavioral Verification（R-协作 M3.4，2026-11-20）。

全隔离（tmp index/ledger/图/Mock）。零 LLM、零生产写入。
证据来源分级：host_observed / externally_observed / agent_claimed。
运行：python tests/test_collab_execution_evidence.py
"""
import json, os, sys, tempfile, threading, time, types, logging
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
from collab_eval import (collect_execution_evidence,
                         associate_guidance_evidence,
                         evaluate_action_outcome, evaluate_task_outcome,
                         experience_fields, recall_collab_experience_full,
                         adapt_collab_action, judge_adopted)
import taskloop_host as TLH

FAILURES = []
TOTAL = [0]
def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" | {detail}" if detail and not cond else ""))
    if not cond: FAILURES.append(name)


class MockAgentServer:
    def __init__(self, final_text="覆盖报告：模块X 共 3 个函数，2 个无单元测试。"):
        self.final_text = final_text
        self.convos = {}
        self.received_initial = []
        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), self._make_h())
        self._srv.daemon_threads = True
        self.port = self._srv.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self._srv.serve_forever, daemon=True, name="mock-m34").start()
    def _make_h(self):
        outer = self
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _send(self, code, obj):
                payload = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            def do_GET(self):
                p = self.path
                if p == "/": self._send(200, {"name": "mock"})
                elif p.startswith("/api/conversations/"):
                    cid = p.rsplit("/", 1)[-1]
                    c = outer.convos.get(cid)
                    self._send(200 if c else 404, {"id": cid, "execution_status": (c or {}).get("execution_status", "idle")})
                else: self._send(404, {"error": "no route"})
            def do_POST(self):
                ln = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(ln) or b"{}")
                p = self.path
                if p == "/api/conversations":
                    im = (body.get("initial_message") or {}).get("content", [{}])
                    text = im[0].get("text", "") if im else ""
                    outer.received_initial.append(text)
                    import uuid
                    cid = f"uuid-{uuid.uuid4().hex[:8]}"
                    outer.convos[cid] = {"execution_status": "idle", "final": ""}
                    self._send(201, {"id": cid, "execution_status": "idle"})
                elif p.endswith("/run"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    if c is not None:
                        c["execution_status"] = "finished"
                        c["final"] = outer.final_text
                    self._send(200, {"ok": True})
                else: self._send(404, {"error": "no route"})
        return H
    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


mock = MockAgentServer()
PILOT = tempfile.mkdtemp(prefix="m34_")

def mk_ctx(name, kg):
    return {"config": {"taskloop": {
        "enabled": True, "parse_enabled": True, "adapters": ["agent"],
        "index_path": os.path.join(PILOT, name + "_tasks.json"),
        "ledger_path": os.path.join(PILOT, name + "_ledger.json"),
        "queue_path": os.path.join(PILOT, name + "_queue.json"),
        "agent_server_url": mock.base,
        "agent_workspace": os.path.join(PILOT, "ws"),
        "agent_poll_deadline_s": 3.0}},
        "kg": kg, "engine": None, "busy": lambda: False,
        "nlp": types.SimpleNamespace(ask=lambda t, u: json.dumps(
            {"preds": ["agent:responded"], "constraints": {}}))}


# A 证据采集与关联
LEDGER_A = {"steps_log": [
    {"action": "submit_agent_task", "args": {"brief": "检查模块X"}, "verified": True, "env_ok": True, "ts": "2026-11-20"},
    {"action": "await_agent_result", "args": {}, "verified": True, "env_ok": True, "ts": "2026-11-20"}],
    "status": "completed", "claims_vs_evidence": True}
EV_A = collect_execution_evidence("t-a", LEDGER_A, "检查模块X的函数测试覆盖", "覆盖报告：2 个无单元测试")
check("A1 证据来源分级", any(e["source"] == "host_observed" for e in EV_A) and any(e["source"] == "agent_claimed" for e in EV_A))
check("A2 证据条数", len(EV_A) >= 3)
check("A3 task_id 关联", all(e["task_id"] == "t-a" for e in EV_A))
GL_A = [{"line": "先重新确认此前发现的缺口现状", "effect": "supported", "epistemic": "observed"}]
assoc_A = associate_guidance_evidence(GL_A, EV_A)
check("A4 guidance 与证据关联", assoc_A[0].get("evidence_refs"))
check("A5 执行状态=executed", assoc_A[0].get("execution_status") == "executed")

# B 评价升级（evidence 参数）
AA = {"guidance_append": "[经验指导] 先重新确认此前发现的缺口现状", "verification_requirements": [], "avoidance_guidance": [], "action_guidance": [], "adopted": None}
ao_e = evaluate_action_outcome(action_adaptation=AA, report=LEDGER_A, task_eval={"verdict": "success"}, agent_response="覆盖报告：2 个无单元测试。", task_id="t-a", evidence_list=EV_A)
check("B1 评价含 evidence_refs", all(ln.get("evidence_refs") is not None for ln in ao_e["guidance_lines"]))
check("B2 判断 supported", ao_e["guidance_effect"] in ("effective", "mixed"))

# C 无证据 fallback
ao_c = evaluate_action_outcome(action_adaptation=AA, report=LEDGER_A, task_eval={"verdict": "success"}, agent_response="覆盖报告", task_id="t-c", evidence_list=[])
check("C1 无证据 → 评价仍产出（台账判定独立于 evidence 覆盖率）", bool(ao_c["guidance_effect"]), str(ao_c)[:150])

# D 声明与证据矛盾
LEDGER_D = dict(LEDGER_A, status="completed", claims_vs_evidence=False)
ro_d = evaluate_action_outcome(action_adaptation=AA, report=LEDGER_D, task_eval={"verdict": "unverified"}, agent_response="All tests passed.", task_id="t-d", evidence_list=EV_A)
check("D1 声明与证据矛盾 → unresolved", ro_d["epistemic_status"] in ("mixed", "unresolved"))

# E state/restore
from agent_env import AgentTaskEnv
from collab_bridge import AgentServerClient, CollabConfig
env_e = AgentTaskEnv(AgentServerClient(CollabConfig(base_url=mock.base)), "测试 brief", "E:/_m34_ws", guidance_append="[经验指导] 测试指导")
st = env_e.state()
env_e2 = AgentTaskEnv.restore(dict(st, base_url=mock.base))
check("E1 guidance_append 恢复不丢失", env_e2.guidance_append == "[经验指导] 测试指导")

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} ({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
