# -*- coding: utf-8 -*-
"""FAS Collaborative Work M4.3 — 预算闸执行验收（2026-11-21）。

任务书 M1 的 8 场景（全 Mock/离线，零 LLM、零真实网络）：
  1 预算未超限：正常继续
  2 即将超限（94%）：不提前误截停
  3 已超限：触发 interrupt 且**验证真实停止**
  4 interrupt 失败：记录失败（interrupt_unconfirmed），不假装已停
  5 usage=None：安全停止（曾有值=立即；从未有值=宽限期后），不无限执行
  6 usage 暂时不增长：区分空闲与故障（值持平 → 不截停）
  7 多次读取相同 usage：不重复累计（幂等）
  8 REPLAN/恢复/重试：不绕过预算（budget_stopped 终局 + 跨恢复）
运行：python tests/test_collab_m43_budget.py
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

from agent_env import AgentTaskEnv
from collab_bridge import AgentServerClient, CollabConfig
from collab_eval import evaluate_task_outcome

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


ROOT = tempfile.mkdtemp(prefix="m43_")


class MockServer:
    """可编程 usage（events 文件）+ 状态 + interrupt 计数/可编程失败。"""

    def __init__(self, *, interrupt_fails=False, interrupt_no_effect=False):
        self.convos = {}
        self.usage = {}
        self.interrupt_calls = []
        self.interrupt_fails = interrupt_fails
        self.interrupt_no_effect = interrupt_no_effect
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
                if outer.interrupt_fails and self.path.endswith(
                        "/interrupt"):
                    self._send(500, {"error": "boom"})
                    return
                if self.path.endswith("/interrupt"):
                    cid = self.path.split("/")[-2]
                    with outer.lock:
                        outer.interrupt_calls.append(cid)
                        if cid in outer.convos and \
                                not outer.interrupt_no_effect:
                            outer.convos[cid]["execution_status"] = "paused"
                    self._send(200, {"success": True})
                    return
                if self.path == "/api/conversations":
                    import uuid
                    cid = str(uuid.uuid4()).replace("-", "")
                    with outer.lock:
                        outer.convos[cid] = {"execution_status": "running"}
                        outer.usage[cid] = 0
                    self._send(201, {"id": cid,
                                     "execution_status": "running"})
                    return
                if self.path.endswith("/run"):
                    self._send(200, {"success": True})
                    return
                self._send(404, {"error": "nf"})

            def do_GET(self):
                if self.path == "/":
                    self._send(200, {"name": "mock-m43"})
                    return
                parts = self.path.strip("/").split("/")
                cid = parts[2] if len(parts) > 2 else ""
                with outer.lock:
                    if cid in outer.convos:
                        if self.path.endswith("/agent_final_response"):
                            self._send(200, {"response":
                                             outer.convos[cid].get("_final",
                                                                   "")})
                            return
                        self._send(200, {"id": cid, "execution_status":
                                         outer.convos[cid][
                                             "execution_status"]})
                        return
                self._send(404, {"error": "nf"})

        return H


def set_usage(root, cid, total):
    """把 usage 快照写进 server 持久化 events（真实观测链形状）。"""
    ev_dir = os.path.join(root, "conversations", cid, "events")
    os.makedirs(ev_dir, exist_ok=True)
    seq = len([f for f in os.listdir(ev_dir) if f.endswith(".json")]) + 1
    with open(os.path.join(ev_dir, f"event-{seq:05d}-x.json"), "w",
              encoding="utf-8") as f:
        json.dump({"kind": "ConversationStateUpdateEvent", "key": "stats",
                   "value": {"usage_to_metrics": {"default": {
                       "accumulated_cost": 0.0,
                       "accumulated_token_usage": {
                           "prompt_tokens": total - 10,
                           "completion_tokens": 10}}}}}, f)


def mk_env(mock, root, *, cap=1000, deadline=2.0, interval=0.2,
           grace=5):
    cli = AgentServerClient(CollabConfig(base_url=mock.base,
                                         server_root=root))
    env = AgentTaskEnv(cli, "预算场景 brief", ROOT,
                       poll_deadline_s=deadline,
                       poll_interval_s=interval,
                       max_tokens_per_run=cap)
    env.usage_grace_polls = grace
    return env


# ══ 1 预算未超限：正常继续 ══════════════════════════════════════
mock1 = MockServer()
R1 = os.path.join(ROOT, "srv1")
with mock1.lock:
    mock1.convos["c1"] = {"execution_status": "running"}
    mock1.usage["c1"] = 0
env1 = mk_env(mock1, R1, cap=1000)
env1.conversation_id = "c1"
set_usage(R1, "c1", 500)
r1 = env1.execute({"name": "await_agent_result", "args": {}})
# conv 一直 running → 等到 deadline（不截停）
check("1 预算未超限（500<1000）→ 不截停，REPLAN 续等",
      not r1["ok"] and "poll_deadline" in r1["reason"]
      and env1.budget_stopped is False, str(r1))

# ══ 2 即将超限（94%）：不提前误截停 ═════════════════════════════
mock2 = MockServer()
R2 = os.path.join(ROOT, "srv2")
with mock2.lock:
    mock2.convos["c2"] = {"execution_status": "running"}
env2 = mk_env(mock2, R2, cap=1000)
env2.conversation_id = "c2"
set_usage(R2, "c2", 940)
r2 = env2.execute({"name": "await_agent_result", "args": {}})
check("2 即将超限（940/1000=94%）→ 不误截停",
      not r2["ok"] and "budget" not in r2["reason"]
      and env2.budget_stopped is False, str(r2))

# ══ 3 已超限：触发 interrupt + 验证真实停止 ═════════════════════
mock3 = MockServer()
R3 = os.path.join(ROOT, "srv3")
with mock3.lock:
    mock3.convos["c3"] = {"execution_status": "running"}
env3 = mk_env(mock3, R3, cap=1000, interval=0.15)
env3.conversation_id = "c3"


def _grow3():
    for n in (600, 1100, 1200):            # 跨过 1000
        set_usage(R3, "c3", n)
        time.sleep(0.2)
threading.Thread(target=_grow3, daemon=True).start()
t3 = time.time()
r3 = env3.execute({"name": "await_agent_result", "args": {}})
d3 = time.time() - t3
check("3 已超限 → 截停（budget_tokens_exceeded）",
      not r3["ok"] and "budget_tokens_exceeded" in r3["reason"], str(r3))
check("3b interrupt 被真实调用且验证到停止（confirmed）",
      "interrupt_unconfirmed" not in r3["reason"]
      and any(l.get("action") == "interrupt" and l.get("ok")
              for l in env3.log), str(r3["reason"]))
check("3c 截停及时（不过度等待，<10s）", d3 < 10, f"{d3:.1f}s")
check("3d 验证轮询看到 paused（真实停止非标记）",
      mock3.convos["c3"]["execution_status"] == "paused",
      mock3.convos["c3"]["execution_status"])

# ══ 4 interrupt 失败：记录失败，不假装已停 ══════════════════════
mock4 = MockServer(interrupt_fails=True)
R4 = os.path.join(ROOT, "srv4")
with mock4.lock:
    mock4.convos["c4"] = {"execution_status": "running"}
env4 = mk_env(mock4, R4, cap=1000, interval=0.15)
env4.conversation_id = "c4"
set_usage(R4, "c4", 5000)
r4 = env4.execute({"name": "await_agent_result", "args": {}})
check("4 interrupt 500 失败 → 截停回执含 interrupt_unconfirmed",
      not r4["ok"] and "budget_tokens_exceeded" in r4["reason"]
      and "interrupt_unconfirmed" in r4["reason"], str(r4))
check("4b 失败如实进 log（不假装已停）",
      any(l.get("action") == "interrupt" and l.get("ok") is False
          for l in env4.log), str(env4.log))
check("4c budget_stopped 仍生效（防重试烧 token——本地保护不因远端失败撤销）",
      env4.budget_stopped is True)

# ══ 5 usage=None：安全停止，不无限执行 ══════════════════════════
# 5a：曾有值后观测中断 → 立即安全停止
mock5 = MockServer()
R5 = os.path.join(ROOT, "srv5")
with mock5.lock:
    mock5.convos["c5"] = {"execution_status": "running"}
env5 = mk_env(mock5, R5, cap=100000, interval=0.15)
env5.conversation_id = "c5"
set_usage(R5, "c5", 300)                   # 先有值
r5 = env5.execute({"name": "await_agent_result", "args": {}})
# running 无超限 → deadline。第二次 await 前删掉 events（观测中断）
import shutil as _sh
_sh.rmtree(os.path.join(R5, "conversations", "c5"), ignore_errors=True)
r5b = env5.execute({"name": "await_agent_result", "args": {}})
check("5a 曾有值后观测中断 → 立即安全停止（after_data）",
      not r5b["ok"] and "budget_usage_unobservable" in r5b["reason"]
      and "after_data" in r5b["reason"], str(r5b))
check("5b 安全停止也调用 interrupt（真实停止尝试）",
      len(mock5.interrupt_calls) >= 1, str(mock5.interrupt_calls))

# 5c：从未可观测 → 宽限期后安全停止（不无限执行）
mock5c = MockServer()
R5c = os.path.join(ROOT, "srv5c")
with mock5c.lock:
    mock5c.convos["c5c"] = {"execution_status": "running"}
env5c = mk_env(mock5c, R5c, cap=100000, interval=0.15, grace=4)
env5c.conversation_id = "c5c"
# 不写任何 usage events
r5c = env5c.execute({"name": "await_agent_result", "args": {}})
check("5c 从未可观测 → 宽限期后安全停止（never_observable）",
      not r5c["ok"] and "budget_usage_unobservable" in r5c["reason"]
      and "never_observable" in r5c["reason"], str(r5c))

# ══ 6 usage 暂时不增长：区分空闲与故障 ══════════════════════════
mock6 = MockServer()
R6 = os.path.join(ROOT, "srv6")
with mock6.lock:
    mock6.convos["c6"] = {"execution_status": "running"}
env6 = mk_env(mock6, R6, cap=100000, interval=0.2)
env6.conversation_id = "c6"
set_usage(R6, "c6", 4000)                  # 持平（agent 空闲/统计延迟）
r6 = env6.execute({"name": "await_agent_result", "args": {}})
check("6 usage 持平 → 不截停（空闲≠观测故障）",
      not r6["ok"] and "budget" not in r6["reason"]
      and env6.budget_stopped is False, str(r6))

# ══ 7 多次读取相同 usage：不重复累计（幂等）═════════════════════
mock7 = MockServer()
R7 = os.path.join(ROOT, "srv7")
with mock7.lock:
    mock7.convos["c7"] = {"execution_status": "running"}
cli7 = AgentServerClient(CollabConfig(base_url=mock7.base, server_root=R7))
set_usage(R7, "c7", 777)
u1 = cli7.get_usage("c7")
u2 = cli7.get_usage("c7")
u3 = cli7.get_usage("c7")
check("7 三次读取同一快照 → 同值（无重复累计）",
      u1["total_tokens"] == u2["total_tokens"] == u3["total_tokens"] == 777,
      f"{u1.get('total_tokens')}/{u2.get('total_tokens')}/"
      f"{u3.get('total_tokens')}")

# ══ 8 REPLAN/恢复/重试不绕过预算 ════════════════════════════════
# 8a：budget_stopped 后再次 await → 立即拒绝（不重新轮询）
r8 = env3.execute({"name": "await_agent_result", "args": {}})
check("8a budget_stopped 后重试 → 立即拒绝（终局）",
      r8 == {"ok": False, "reason": "budget_tokens_exceeded"}, str(r8))
# 8b：budget_stopped 跨恢复持久
st8 = env3.state()
env8r = AgentTaskEnv.restore(st8, client=AgentServerClient(
    CollabConfig(base_url=mock3.base, server_root=R3)))
r8b = env8r.execute({"name": "await_agent_result", "args": {}})
check("8b 恢复后 budget_stopped 仍拦截（REPLAN/重启不绕过）",
      r8b == {"ok": False, "reason": "budget_tokens_exceeded"}, str(r8b))
# 8c：submit 路径不绕过（conversation 已存在 → already_submitted，
# 不会二次 create/run）
creates_before = len(mock3.convos)
env3.execute({"name": "submit_agent_task", "args": {}})
check("8c budget_stopped 后 submit 不新建会话（无二次消耗入口）",
      len(mock3.convos) == creates_before)

# ══ 9 评价层：预算安全停止 → unresolved（不是 failed）═══════════
ev9 = evaluate_task_outcome(
    brief="委派任务", expected={"expected": ["完成"]},
    report={"goals": 1, "met_by_observation": 0,
            "claims_vs_evidence": False, "steps": 2, "unmet": [],
            "status": "blocked"},
    agent_response="", status="blocked",
    env_reasons=["budget_usage_unobservable(after_data)"])
check("9 usage 不可观测截停 → unresolved + budget_stopped 归因",
      ev9["verdict"] == "unresolved"
      and ev9["terminal_cause"] == "budget_stopped"
      and "token 预算" in ev9["haru_judgment"], str(ev9["verdict"]))

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
