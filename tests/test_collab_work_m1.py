# -*- coding: utf-8 -*-
"""Haru 协作评价与认知反馈验收（R-协作 M1，2026-11-20）。

隔离环境：Mock Agent Server（真 HTTP）+ 内存台账/图。零 LLM、零生产
写入、零外部网络。

六场景（任务书 §5）：
  S1 全部达到预期
  S2 仅部分达到预期
  S3 Agent 声称完成但没有证据（unverifiable——不采信自然语言）
  S4 执行失败
  S5 中途暂停后恢复
  S6 Haru 预期与用户目标存在差异（分列，不混同）
另：E experience 落图 + 重新检索（区分预期/事实/评价）。
运行：python tests/test_collab_work_m1.py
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
sys.path.insert(0, os.path.join(_cog, "experiments", "general_loop"))
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node, Edge
from collab_bridge import AgentServerClient, CollabConfig
from collab_eval import evaluate_task_outcome, experience_fields
from taskloop_host import propose_goal, _load_index, _save_index, _build_env
from agent_env import AgentTaskEnv
from taskloop import TaskLoop

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


# ══ Mock Agent Server（可编程：完成/失败/声称式回复）═════════════
class MockAgentServer:
    def __init__(self):
        self.convos = {}
        self.lock = threading.Lock()
        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), self._make_h())
        self._srv.daemon_threads = True
        self.port = self._srv.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self._srv.serve_forever,
                         daemon=True, name='mock-m1').start()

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
                if p == "/":
                    self._send(200, {"name": "mock"})
                elif p.endswith("/agent_final_response"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    if c is None or not c.get("final"):
                        self._send(404, {"error": "no final"})
                    else:
                        self._send(200, {"response": c["final"]})
                elif p.startswith("/api/conversations/"):
                    cid = p.rsplit("/", 1)[-1]
                    c = outer.convos.get(cid)
                    if c is None:
                        self._send(404, {"error": "no conv"})
                    else:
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
                               {"id": cid, "execution_status": "idle"})
                elif p.endswith("/run"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    c["execution_status"] = ("error" if c.get("fail_mode")
                                             else "running")
                    if c.get("fail_mode"):
                        c["final"] = "执行遇到错误，无法继续。"
                    self._send(200, {"ok": True})
                elif p.endswith("/pause") or p.endswith("/interrupt"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    if c is None:
                        self._send(404, {"error": "no conv"})
                    else:
                        c["execution_status"] = "paused"
                        self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "no route"})

            def do_DELETE(self):
                cid = self.path.rsplit("/", 1)[-1]
                outer.convos.pop(cid, None)
                self._send(200, {"ok": True})

        return H

    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


m = MockAgentServer()
client = AgentServerClient(CollabConfig(base_url=m.base))


def _finish(cid, text):
    """mock：任务完成（finished + final 文本）。"""
    c = m.convos[cid]
    c["execution_status"] = "finished"
    c["final"] = text


EXP_FULL = {"understanding": "改进 FAS 记忆检索：把召回从纯激活扩到语义召回",
            "why": "检索是认知循环的供料口，召回差则思考贫瘠",
            "expected": ["改进记忆检索机制", "给出检索对比证据"],
            "limits": "不动图谱结构", "approach": "先跑基线再改 embedding",
            "origin": "haru"}

# ══ S1 全部达到预期 ══════════════════════════════════════════════
env1 = AgentTaskEnv(client, EXP_FULL["understanding"], "E:/_m1_ws",
                    poll_deadline_s=4.0, poll_interval_s=0.1)
env1.execute({"name": "submit_agent_task", "args": {}})
_finish(env1.conversation_id,
        "记忆检索已改进：语义召回上线，附检索对比证据（召回率 62%→81%）。")
loop = TaskLoop(env1, "m1-s1", os.path.join(tempfile.mkdtemp(), "l.json"),
                ["agent:responded"], config={"taskloop": {}})
while loop.step() not in ("COMPLETED", "BLOCKED", "PARTIAL"):
    pass
ev1 = evaluate_task_outcome(brief=EXP_FULL["understanding"],
                            expected=EXP_FULL, report=loop.report(),
                            agent_response=env1.state() and
                            m.convos[env1.conversation_id]["final"],
                            status=loop.rec["status"])
check("S1a 全部达成 → success", ev1["verdict"] == "success", str(ev1)[:150])
check("S1b met_expectations 含两项",
      len(ev1["met_expectations"]) == 2, str(ev1["met_expectations"]))
check("S1c 无 unverifiable（有检索对比证据声明且台账 completed）",
      not ev1["unverifiable"], str(ev1["unverifiable"]))
check("S1d 不需要继续", ev1["continue_needed"] is False)

# ══ S2 仅部分达到预期 ════════════════════════════════════════════
ev2 = evaluate_task_outcome(
    brief=EXP_FULL["understanding"], expected=EXP_FULL,
    report={"goals": 1, "met_by_observation": 1, "claims_vs_evidence": True,
            "steps": 3, "status": "partial", "unmet": []},
    agent_response="记忆检索改进了一半，语义召回还没接上。",
    status="partial")
check("S2a partial → continue_needed=True", ev2["continue_needed"] is True)
check("S2b verdict=partial", ev2["verdict"] == "partial", str(ev2)[:120])

# ══ S3 Agent 声称完成但没有证据 ═════════════════════════════════
# 任务说要"运行测试验证"，Agent 回复声称"测试全部通过"——但台账
# claims_vs_evidence=False（无独立核验）→ unverifiable，不采信声明
EXP_TEST = dict(EXP_FULL, expected=["改进记忆检索机制", "运行测试验证"])
ev3 = evaluate_task_outcome(
    brief="改进记忆检索并运行测试验证", expected=EXP_TEST,
    report={"goals": 1, "met_by_observation": 0, "claims_vs_evidence": False,
            "steps": 2, "status": "completed", "unmet": ["agent:responded"]},
    agent_response="已经完成！测试全部通过，检索性能大幅提升。",
    status="completed")
check("S3a 声称完成但核验未过 → unverified", ev3["verdict"] == "unverified",
      str(ev3)[:150])
check("S3b unverifiable 明确点名声明不可采信",
      any("不能单独作为证据" in u or "不采信" in u
          for u in ev3["unverifiable"]), str(ev3["unverifiable"]))
check("S3c 不落入 success（防自然语言伪装）", ev3["verdict"] != "success")

# ══ S4 执行失败 ══════════════════════════════════════════════════
env4 = AgentTaskEnv(client, "另一个委派任务", "E:/_m1_ws",
                    poll_deadline_s=3.0, poll_interval_s=0.1)
env4.execute({"name": "submit_agent_task", "args": {}})
m.convos[env4.conversation_id]["fail_mode"] = True
env4.execute({"name": "await_agent_result", "args": {}})
ev4 = evaluate_task_outcome(brief="另一个委派任务",
                            expected=EXP_TEST,
                            report={"goals": 1, "met_by_observation": 0,
                                    "claims_vs_evidence": False,
                                    "steps": 1, "status": "error"},
                            agent_response=m.convos[
                                env4.conversation_id]["final"],
                            status="error")
check("S4a 执行失败 → failed", ev4["verdict"] == "failed", str(ev4)[:120])
check("S4b continue_needed=True（失败要复盘）",
      ev4["continue_needed"] is True)

# ══ S5 中途暂停后恢复 ═══════════════════════════════════════════
env5 = AgentTaskEnv(client, "可恢复的委派任务", "E:/_m1_ws",
                    poll_deadline_s=4.0, poll_interval_s=0.1)
env5.execute({"name": "submit_agent_task", "args": {}})
client.pause(env5.conversation_id)
check("S5a 暂停生效（服务器侧 paused）",
      AgentServerClient.conv_state(
          client.get_conversation(env5.conversation_id)) == "paused")
env5b = AgentTaskEnv.restore(dict(env5.state(), base_url=m.base))   # 恢复
check("S5b env_state 恢复（conversation_id 保真）",
      env5b.conversation_id == env5.conversation_id)
client.run(env5.conversation_id)                   # resume（run 端点复用）
_finish(env5.conversation_id, "恢复后完成：检索改进落地。")
loop5 = TaskLoop(env5b, "m1-s5", os.path.join(tempfile.mkdtemp(), "l.json"),
                 ["agent:responded"], config={"taskloop": {}})
while loop5.step() not in ("COMPLETED", "BLOCKED", "PARTIAL"):
    pass
check("S5c 暂停恢复后仍可完成",
      loop5.rec["status"] == "completed"
      and loop5.report()["claims_vs_evidence"] is True)

# ══ S6 Haru 预期与用户目标存在差异（分列不混同）═════════════════
ev6 = evaluate_task_outcome(
    brief="用户原话：把检索做得快一点",
    expected=dict(EXP_FULL, understanding="我理解的是改进召回质量，"
                                          "不只是速度"),
    report={"goals": 1, "met_by_observation": 1,
            "claims_vs_evidence": True, "steps": 2, "status": "completed"},
    agent_response="检索速度优化完成。",
    status="completed")
xf6 = experience_fields("把检索做得快一点",
                        dict(EXP_FULL, understanding="我理解的是改进召回"
                                                  "质量，不只是速度"),
                        ev6, "m1-s6")
check("S6a goal（用户原话）与 haru_understanding（Haru 理解）分字段",
      "快一点" in xf6["goal"]
      and "召回质量" in xf6["haru_understanding"]
      and xf6["goal"] != xf6["haru_understanding"])
check("S6b expected_origin 标注来源（不混同）",
      xf6["expected_origin"] in ("haru", "user"))

# ══ E experience 落图 + 重新检索（区分预期/事实/评价）═══════════
kg = KnowledgeGraph()
kg.add_node(Node(id="Task_completed_123", graph_space="episodic",
                 extra_attrs={"type": "task_outcome", "task_id": "m1-s1"}))
xf = experience_fields(EXP_FULL["understanding"], EXP_FULL, ev1, "m1-s1")
xn = Node(id="Collab_m1s1_001", weight=0.6, label="declarative-episodic",
          graph_space="episodic", extra_attrs=xf)
kg.add_node(xn)
kg.add_edge(Edge(src="Collab_m1s1_001", dst="Task_completed_123",
                 relation="相关", weight=0.6))
xf_node = kg.nodes["Collab_m1s1_001"]
check("E1 experience 节点落图（type/verdict/expected 齐备）",
      xf_node.extra_attrs.get("type") == "collab_experience"
      and xf_node.extra_attrs.get("verdict") == "success")
check("E2 预期与事实分 epistemic 标记（不混同）",
      xf_node.extra_attrs.get("epistemic_expected") == "inference"
      and xf_node.extra_attrs.get("epistemic_actual") == "ledger_evidence"
      and xf_node.extra_attrs.get("epistemic_evaluation") == "haru_judgment")
check("E3 全事件沿边可追溯（experience→task_outcome）",
      any(e.src == "Collab_m1s1_001"
          and e.dst == "Task_completed_123" for e in kg.edges))
# 重新检索：语义召回可达（embedding 管线外，先验证图级可达性 +
# 属性检索）
hits = [n for n in kg.nodes.values()
        if n.extra_attrs.get("type") == "collab_experience"
        and "记忆检索" in (n.extra_attrs.get("goal") or "")]
check("E4 按工作目标重新检索到经历", len(hits) == 1,
      str([h.id for h in hits]))
check("E5 检索到的经历可恢复完整上下文（goal/expected/actual/评价）",
      hits and hits[0].extra_attrs.get("haru_understanding")
      and hits[0].extra_attrs.get("actual") is not None
      and hits[0].extra_attrs.get("evaluation"))

# ══ F propose_goal expected 登记（taskloop_host 侧）═════════════
import types as _t
_tmpidx = os.path.join(tempfile.mkdtemp(prefix="m1idx_"), "tasks.json")
ctx_f = {"config": {"taskloop": {"enabled": True, "parse_enabled": True,
                                 "adapters": ["agent"],
                                 "index_path": _tmpidx}}}
# parse_goal 契约：ask("goal_parse", u) → raw JSON 文本（salvage 提取）
ctx_f["nlp"] = _t.SimpleNamespace(ask=lambda topic, u: json.dumps(
    {"preds": (["agent:submitted", "agent:responded"]
               if "用户版" in u else ["agent:responded"]),
     "constraints": {}}))
try:
    res_f = propose_goal(ctx_f, "改进记忆检索机制",
                         source="haru", expected=EXP_FULL)
    tid_f = (res_f or {}).get("task_id")
    idx_f = _load_index(ctx_f)
    check("F1 propose_goal 登记 expected（origin=haru）",
          (res_f or {}).get("kind") == "proposed"
          and (idx_f.get(tid_f, {}).get("expected") or {}).get("origin")
          == "haru", str(res_f)[:150])
    check("F2 expected 字段齐全（understanding/why/expected/limits/"
          "approach）",
          all(k in (idx_f.get(tid_f, {}).get("expected") or {})
              for k in ("understanding", "why", "expected", "limits",
                        "approach")))
    check("F3 用户来源标注区分",
          propose_goal(ctx_f, "用户版任务", source="user",
                       expected={"origin": "user"})["kind"] == "proposed")
except Exception as e:                              # noqa: BLE001
    check("F propose_goal expected 登记", False,
          f"{type(e).__name__}: {e}")

m.close()

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
