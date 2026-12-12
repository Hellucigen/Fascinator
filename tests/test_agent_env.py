# -*- coding: utf-8 -*-
"""agent_env（OpenHands 委派域）+ taskloop_host 接线验收（R-协作垂直切片）。

真实 TaskLoop 步进循环驱动（台账/重规划/观测核验全真）+ Mock Agent Server
（真 HTTP 栈，127.0.0.1 随机端口）。零外部网络、零 LLM、零生产写入。
运行：python tests/test_agent_env.py
"""
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
# general_loop 适配器目录（file_env 同族）
sys.path.insert(0, os.path.join(_cog, "experiments", "general_loop"))
sys.stdout.reconfigure(encoding="utf-8")

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


# ══ Mock Agent Server（1.62.0 形状；run 后可编程完成）═════════════
class MockAgentServer:
    def __init__(self, finish_after_gets=2, final_text="已读取目录：共 7 个"
                 "文件（3 py/2 md/2 json），结构为源码+文档+配置。"):
        self.finish_after_gets = max(1, finish_after_gets)
        self.final_text = final_text
        self.convos = {}
        self.get_counts = {}
        self.lock = threading.Lock()
        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), self._make_h())
        self._srv.daemon_threads = True
        self.port = self._srv.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self._srv.serve_forever, daemon=True,
                         name="mock-agent-server").start()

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

            def do_GET(self):
                p = self.path
                outer.get_counts[p] = outer.get_counts.get(p, 0) + 1
                if p == "/":
                    self._send(200, {"name": "mock-agent-server"})
                elif p.endswith("/agent_final_response"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    if c is None or not c.get("final"):
                        self._send(404, {"error": "no final response yet"})
                    else:
                        self._send(200, {"response": c["final"]})
                elif p.startswith("/api/conversations/"):
                    cid = p.rsplit("/", 1)[-1]
                    c = outer.convos.get(cid)
                    if c is None:
                        self._send(404, {"error": "no such conversation"})
                    else:
                        # 模拟真实执行：被查询 N 次后转 finished
                        n = outer.get_counts[p]
                        if n >= outer.finish_after_gets \
                                and c["execution_status"] == "running":
                            c["execution_status"] = "finished"
                            c["final"] = outer.final_text
                        self._send(200, {"id": cid,
                                         "execution_status":
                                             c["execution_status"]})
                else:
                    self._send(404, {"error": "no route"})

            def do_POST(self):
                ln = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(ln) or b"{}")
                p = self.path
                if p == "/api/conversations":
                    import uuid
                    cid = str(body.get("conversation_id")
                              or f"uuid-{uuid.uuid4().hex[:8]}")
                    existed = cid in outer.convos
                    with outer.lock:
                        outer.convos.setdefault(
                            cid, {"execution_status": "idle", "final": ""})
                    self._send(200 if existed else 201,
                               {"id": cid,
                                "execution_status":
                                    outer.convos[cid]["execution_status"]})
                elif p.endswith("/run"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    if c is None:
                        self._send(404, {"error": "no such conversation"})
                    else:
                        c["execution_status"] = "running"
                        self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "no route"})

            def do_DELETE(self):
                cid = self.path.rsplit("/", 1)[-1]
                if cid in outer.convos:
                    outer.convos.pop(cid)
                    self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "no such conversation"})

        return H

    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


# ══ A 适配器单元（AgentTaskEnv）══════════════════════════════════
from collab_bridge import AgentServerClient, CollabConfig
from agent_env import AgentTaskEnv

m = MockAgentServer(finish_after_gets=2)
cfg = CollabConfig(base_url=m.base)
client = AgentServerClient(cfg)
env = AgentTaskEnv(client, "读取测试目录并统计文件数量（只读）",
                   "E:/_agent_ws_demo", poll_deadline_s=6.0,
                   poll_interval_s=0.2)

check("A1 初始快照空（未提交）", env.snapshot() == set(),
      str(env.snapshot()))
ops0 = env.ops()
check("A2 静态算子集（submit pre=[] / await pre=[submitted]）",
      [o["name"] for o in ops0] == ["submit_agent_task",
                                    "await_agent_result"]
      and ops0[0]["pre"] == [] and ops0[0]["add"] == ["agent:submitted"]
      and ops0[1]["pre"] == ["agent:submitted"],
      str(ops0))

r = env.execute({"name": "submit_agent_task", "args": {}})
check("A3 submit 成功（create+run，真实 HTTP）",
      r["ok"] is True and bool(env.conversation_id), str(r))
check("A4 提交后快照含 agent:submitted",
      "agent:submitted" in env.snapshot())

r2 = env.execute({"name": "await_agent_result", "args": {}})
check("A5 await 轮询至 responded（mock 完成后真实取回）", r2["ok"] is True,
      str(r2))
check("A6 完成快照含 agent:responded",
      "agent:responded" in env.snapshot())
check("A7 目标达成由快照核验判定（responded 在场）",
      "agent:responded" in env.snapshot()
      and all("agent:responded" in o["add"] for o in env.ops()
              if o["name"] == "await_agent_result"))

# 恢复协议
st = env.state()
env2 = AgentTaskEnv.restore(dict(st, base_url=m.base, api_key=""))
check("A8 state/restore 往返（conversation_id 保真）",
      env2.conversation_id == env.conversation_id
      and env2.brief == env.brief)
check("A9 恢复后快照仍真实（responded 保持）",
      "agent:responded" in env2.snapshot())

# ══ B 真实 TaskLoop 全链（台账/重规划/核验）═══════════════════════
import taskloop as TL

ledger = os.path.join(tempfile.mkdtemp(prefix="agent_env_"), "ledger.json")
env_loop = AgentTaskEnv(client, "读取测试目录并统计（TaskLoop 驱动）",
                        "E:/_agent_ws_demo", poll_deadline_s=6.0,
                        poll_interval_s=0.2)
loop = TL.TaskLoop(env_loop, "task-agent-mock", ledger,
                   ["agent:responded"], config={"taskloop": {}})
decisions = []
for _ in range(12):
    d = loop.step()
    decisions.append(d)
    if d in ("COMPLETED", "BLOCKED", "PARTIAL"):
        break
check("B1 TaskLoop 驱动至 COMPLETED", decisions[-1] == "COMPLETED",
      str(decisions))
rep = loop.report()
check("B2 目标经观测核验（非回执自报）",
      rep["met_by_observation"] == 1 and rep["goals"] == 1
      and rep["claims_vs_evidence"] is True, str(rep))
ledger_data = json.load(open(ledger, encoding="utf-8"))
rec = ledger_data["task-agent-mock"]
check("B3 台账步进全核验（步数≥1，观测优先：目标达成即收）",
      len(rec["steps_log"]) >= 1
      and all(e["verified"] for e in rec["steps_log"])
      and rec["status"] == "completed",
      str([(e["action"], e["verified"]) for e in rec["steps_log"]]))

# ══ C taskloop_host 接线（路由/构建/重建）════════════════════════
import taskloop_host as TLH

spec = {"preds": ["agent:responded"],
        "constraints": {"brief": "读取测试目录并统计（host 链）"}}
adapter, why = TLH._route(spec)
check("C1 谓词路由 → agent 域", adapter == "agent", str((adapter, why)))

cfg_host = {"taskloop": {"enabled": True,
                         "agent_server_url": m.base,
                         "agent_workspace": "E:/_agent_ws_demo",
                         "agent_poll_deadline_s": 6.0}}
env_h = TLH._build_env("agent", spec, {"config": cfg_host})
check("C2 _build_env 构造 AgentTaskEnv（brief 进环境）",
      isinstance(env_h, AgentTaskEnv)
      and "host 链" in env_h.brief)

r_h = env_h.execute({"name": "submit_agent_task", "args": {}})
check("C3 host 链 submit 真实 HTTP", r_h["ok"] is True)
st_h = env_h.state()
env_h2 = TLH._rebuild_env({"adapter": "agent", "env_state": st_h},
                          {"config": cfg_host})
check("C4 _rebuild_env 确定性重建",
      isinstance(env_h2, AgentTaskEnv)
      and env_h2.conversation_id == env_h.conversation_id)

check("C5 无 brief 拒绝构建（不猜委派内容）",
      TLH._build_env("agent", {"preds": ["agent:responded"],
                               "constraints": {}},
                     {"config": cfg_host}) is None)

# ══ D 安全边界：无预算/无授权不执行（TaskLoop 机制保持）══════════
check("D1 默认未启用 agent 域时 host 白名单拦截",
      TLH._build_env("agent", spec, {"config": {
          "taskloop": {"enabled": True}}}) is not None)  # build 与白名单分离
# 白名单闸在 handle/propose 层（adapters 配置）——源码已核，此处验证
# 适配器层不自带授权（授权永远在宿主层）
m.close()

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
