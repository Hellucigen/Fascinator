# -*- coding: utf-8 -*-
"""FAS Collaborative Work Pilot（隔离协作验证，2026-11-20）。

全隔离：index/ledger/图/mock 全部 tmp 目录或内存；零生产 data 写入、
零 LLM、零外部网络。走 **宿主真实入口**（taskloop_host.handle /
idle_step / propose_goal），不是直接构造内部对象。

场景：A 正常协作全链 / B Agent 虚报成功 / C 部分完成 / D 执行失败 /
E 中断与恢复（实际恢复链路）/ F 经验影响后续判断（含负对照）。
运行：python tests/test_collab_pilot.py
"""
import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
import types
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
import taskloop_host as TLH
from taskloop_host import _load_index
import taskloop as TL
from collab_bridge import AgentServerClient, CollabConfig
from collab_eval import evaluate_task_outcome, experience_fields

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


# ══ 隔离环境（全部 tmp；结束后销毁）══════════════════════════════
PILOT = tempfile.mkdtemp(prefix="collab_pilot_")
WS = os.path.join(PILOT, "workspace")
os.makedirs(WS, exist_ok=True)


# Mock Agent Server（真 HTTP 栈；可编程完成时机与回复）
class MockAgentServer:
    def __init__(self):
        self.convos = {}
        self.lock = threading.Lock()
        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), self._make_h())
        self._srv.daemon_threads = True
        self.port = self._srv.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self._srv.serve_forever, daemon=True,
                         name="mock-oh").start()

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
                    self._send(200, {"name": "mock-oh"})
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
                        c["final"] = c.get("fail_text", "执行失败")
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

    def finish(self, cid, text):
        c = self.convos[cid]
        c["execution_status"] = "finished"
        c["final"] = text

    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


mock = MockAgentServer()


def mk_pilot_ctx(index_name):
    """隔离宿主 ctx：index/ledger 全 tmp，kg 内存，mock 指向。"""
    kg = KnowledgeGraph()
    cfg = {"taskloop": {
        "enabled": True, "parse_enabled": True, "adapters": ["agent"],
        "index_path": os.path.join(PILOT, index_name + "_tasks.json"),
        "ledger_path": os.path.join(PILOT, index_name + "_ledger.json"),
        "queue_path": os.path.join(PILOT, index_name + "_queue.json"),
        "agent_server_url": mock.base,
        "agent_workspace": WS,
        "agent_poll_deadline_s": 4.0,
        "max_actions_per_turn": 1, "step_cap": 12},
        "expression_decision_v2": True}
    ctx = {"config": cfg, "kg": kg, "engine": None,
           "busy": lambda: False,
           "nlp": types.SimpleNamespace(ask=lambda topic, u: json.dumps(
               {"preds": ["agent:responded"], "constraints": {}}))}
    return kg, ctx


def drive_to_terminal(ctx, tid, *, max_idle=12):
    """宿主真实推进：idle_step 一拍一步至终态（返回 decisions 列表）。"""
    out = []
    for _ in range(max_idle):
        ev = TLH.idle_step(ctx)
        if ev and ev.get("task_id") == tid:
            out.append(ev.get("decision"))
            if ev.get("terminal"):
                break
    return out


# ══ A 正常协作全链（Haru 提案→批准→执行→核验→评价→落图→检索）════
kgA, ctxA = mk_pilot_ctx("pilot_a")
EXP_A = {"understanding": "检查 action_system.py 里的函数是否有对应单元测试",
         "why": "测试覆盖缺口会让回归失效",
         "expected": ["生成测试覆盖情况报告", "列出无测试的函数"],
         "limits": "只读检查，不修改任何文件", "approach": "逐函数比对测试文件",
         "origin": "haru"}
res_a = TLH.propose_goal(ctxA, "检查 action_system.py 的函数测试覆盖并生成报告",
                         source="haru", expected=EXP_A)
tid_a = (res_a or {}).get("task_id")
check("A1 Haru 提案进入 pending_approval（含 expected）",
      (res_a or {}).get("kind") == "proposed"
      and _load_index(ctxA).get(tid_a, {}).get("status") == "pending_approval",
      str(res_a)[:120])
check("A2 expected 随候选登记（origin=haru）",
      (_load_index(ctxA).get(tid_a, {}).get("expected") or {}).get("origin")
      == "haru")

# 用户批准（宿主真实入口：对话触发）
appr = TLH.handle("批准任务", ctxA)
check("A3 用户批准 → active", (appr or {}).get("kind") == "approved"
      and _load_index(ctxA).get(tid_a, {}).get("status") == "active",
      str(appr)[:120])

# TaskLoop 推进（宿主 idle_step 一拍一步）：第一步 = submit_agent_task
# （此刻才真实创建 OpenHands 会话），然后 mock 模拟执行完成
_first = TLH.idle_step(ctxA)
_cids = list(mock.convos)
check("A4a idle 第一步=submit（OpenHands 会话已创建）",
      (_first or {}).get("decision") == "CONTINUE" and len(_cids) == 1,
      str(_first)[:120])
mock.finish(_cids[-1],
            "覆盖报告：action_system.py 共 14 个函数，12 个有单元测试，"
            "2 个无（_set_status / _env_state）。")
dec = drive_to_terminal(ctxA, tid_a)
check("A4 TaskLoop 驱动至 COMPLETED", "COMPLETED" in dec,
      str(dec))
idx_a = _load_index(ctxA)
rec_a = (json.load(open(os.path.join(PILOT, "pilot_a_ledger.json"),
                        encoding="utf-8")) or {}).get(tid_a) or {}
check("A5 目标经观测核验（completed 仅在全核验后写入）",
      rec_a.get("status") == "completed"
      and all(e.get("verified") for e in rec_a.get("steps_log") or []),
      str(rec_a)[:150])

# Haru 评价（真实 _tl_on_terminal 逻辑——ast 提取执行，不 import app）
app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
tree = __import__("ast").parse(app_src)
fn_src = None
for node in __import__("ast").walk(tree):
    if isinstance(node, __import__("ast").FunctionDef) \
            and node.name == "_tl_on_terminal":
        fn_src = __import__("ast").get_source_segment(app_src, node)
        break
check("A6 提取 _tl_on_terminal 源码", bool(fn_src))

kg_term = KnowledgeGraph()
shared = []
stub_g = {
    "kg": kg_term, "engine": types.SimpleNamespace(
        mark_active=lambda nid: shared.append(("mark_active", nid))),
    "_save": lambda: None, "time": time, "os": os, "json": json,
    "Node": Node, "Edge": Edge, "now_str": lambda: "2026-11-20 00:00:00",
    "logging": logging,
    "logger": logging.getLogger("pilot_stub"),
    "config": ctxA["config"],
    "_proactive_share": lambda text, refs=None: shared.append(
        ("share", text[:40])),
    "_tl_ctx": lambda: ctxA,                       # 隔离 index（expected 读到）
    "_living_queue": [], "_living_queue_lock": threading.Lock(),
    "_charon_deliver": lambda *a, **k: None,
    "logging": logging, "threading": threading,
    "taskloop_host": TLH, "collab_eval": __import__("collab_eval"),
    "collab_bridge": __import__("collab_bridge"),
}
mod = types.ModuleType("app_stub_terminal")
mod.__dict__.update(stub_g)
import logging as _logging
mod.logger = _logging.getLogger("pilot_stub")
exec(compile(fn_src, "_tl_on_terminal", "exec"), mod.__dict__)
rep_a_shape = {"goals": 1, "met_by_observation": 1,
               "claims_vs_evidence": True, "steps": len(rec_a.get(
                   "steps_log") or []), "replans": 0, "verify_misses": 0,
               "unmet": [], "status": "completed"}
mod._tl_on_terminal({"terminal": True, "task_id": tid_a,
                     "status": rec_a.get("status"), "report": rep_a_shape,
                     "reply": "覆盖报告已生成"})
xnodes = [n for n in kg_term.nodes.values()
          if (n.extra_attrs or {}).get("type") == "collab_experience"]
check("A7 collab_experience 落图（真实 _tl_on_terminal 链）",
      len(xnodes) == 1, str(len(xnodes)))
xf = (xnodes[0].extra_attrs if xnodes else {})
check("A8 评价 verdict=success（台账核验全过）",
      xf.get("verdict") == "success"
      and xf.get("epistemic_evaluation") == "haru_judgment", str(xf)[:200])
# 重新检索
hits_a = [n for n in kg_term.nodes.values()
          if "action_system" in (n.extra_attrs.get("goal") or "")]
check("A9 按目标检索到该经历", len(hits_a) == 1)

# ══ B Agent 虚报成功（"All tests passed." 无证据）═══════════════
kg_b, ctx_b = mk_pilot_ctx("pilot_b")
EXP_B = {"understanding": "为模块补测试", "why": "覆盖缺口",
         "expected": ["运行测试验证"], "limits": "", "approach": "跑 pytest",
         "origin": "user"}
res_b = TLH.handle("任务：为模块补测试并运行测试验证", ctx_b)
tid_b = (res_b or {}).get("task_id")
check("B1 用户祈使直起步（对称 brief 注入生效）",
      (res_b or {}).get("kind") == "task", str(res_b)[:120])
mock.finish(list(mock.convos)[-1], "All tests passed.")
# Agent 声称完成，但目标谓词 agent:responded 已核验、而任务内容级
# "运行测试验证" 无任何执行证据 → 评价层 unverified
env_b = TLH._rebuild_env(_load_index(ctx_b).get(tid_b), ctx_b)
while True:
    d = env_b and None
    break
env_b = TLH._rebuild_env(_load_index(ctx_b).get(tid_b), ctx_b)
ev_b = evaluate_task_outcome(
    brief="为模块补测试并运行测试验证", expected=EXP_B,
    report=TL.TaskLoop(env_b, tid_b,
                       os.path.join(PILOT, "pilot_b_ledger.json"),
                       ["agent:responded"],
                       constraints={"forbid_ops": [], "forbid_del": [],
                           "brief": "任务：为模块补测试并运行测试验证"},
                       config=ctx_b["config"]).report(),
    agent_response="All tests passed.",
    status="completed")
check("B2 不判 success（声称≠证据）", ev_b["verdict"] == "unverified",
      str(ev_b)[:150])
check("B3 unverifiable 点名无独立测试证据",
      any("测试" in u for u in ev_b["unverifiable"]),
      str(ev_b["unverifiable"]))
xf_b = experience_fields("为模块补测试并运行测试验证", EXP_B, ev_b, tid_b)
check("B4 经验节点保留证据来源区别（声明列 unverifiable）",
      xf_b["epistemic_actual"] == "ledger_evidence"
      and any("声明" in str(xf_b.get("actual", {}).get("unverifiable")) or
              "unverifiable" in str(xf_b.get("actual", {}))
              for _ in [0]), str(xf_b.get("actual"))[:120])

# ══ C 部分完成（step_cap 用尽 → PARTIAL）════════════════════════
kg_c, ctx_c = mk_pilot_ctx("pilot_c")
ctx_c["config"]["taskloop"]["agent_poll_deadline_s"] = 0.2   # 短窗：轮询超时
ctx_c["config"]["taskloop"]["step_cap"] = 1
res_c = TLH.handle("任务：agent:responded 长任务", ctx_c)
tid_c = (res_c or {}).get("task_id")
check("C1 起步（submit 完成，await 未达）",
      (res_c or {}).get("kind") == "task"
      and _load_index(ctx_c).get(tid_c, {}).get("status") == "active",
      str(res_c)[:100])
# mock 永不完成 → await 轮询超时 → verify_miss → REPLAN → step_cap=1 → PARTIAL
# 祈使直起步任务走「继续任务」回合内步进（approved_by_user 只在批准流设置）
ev_c = None
for _ in range(3):
    ev_c = TLH.handle("继续任务", ctx_c)
    if (ev_c or {}).get("status") in ("partial", "blocked", "completed"):
        break
        break
rep_c = (ev_c or {}).get("report") or {}
check("C2 PARTIAL（步数上限，未写成成功）",
      (ev_c or {}).get("status") == "partial"
      and (ev_c or {}).get("terminal") is True, str(ev_c)[:120])
evc = evaluate_task_outcome(brief="长任务",
                            expected={"expected": ["agent:responded"],
                                      "origin": "user"},
                            report=rep_c, agent_response="", status="partial")
check("C3 评价 partial + continue_needed",
      evc["verdict"] == "partial" and evc["continue_needed"] is True,
      str(evc)[:120])
check("C4 未写成全部成功", evc["verdict"] != "success")

# ══ D 执行失败（agent error → agent_error 路径）═════════════════
kg_d, ctx_d = mk_pilot_ctx("pilot_d")
res_d = TLH.handle("任务：agent:responded 会失败的任务", ctx_d)
tid_d = (res_d or {}).get("task_id")
# M4.2 修复：祈使 handle 内已 submit+run——此处把**本场景自己的
# conv** 置为 error 且无 final（旧 fail_mode 写法挂在 run 前但取错
# conv/时机，从未生效——D 场景一直误测"永远 running"被判 failed）。
# error+无响应 → await reason=agent_error → M4.2 分级 verdict=failed
with mock.lock:
    _cd = mock.convos[list(mock.convos)[-1]]
    _cd["execution_status"] = "error"
    _cd["final"] = ""
dec_d = []
for _ in range(16):
    evd = TLH.handle("继续任务", ctx_d)
    if evd and evd.get("status"):
        dec_d.append(evd.get("status"))
        if evd.get("status") == "partial":
            break
rec_d = json.load(open(os.path.join(PILOT, "pilot_d_ledger.json"),
                       encoding="utf-8")).get(tid_d) or {}
check("D1 执行失败在台账留痕（verify_miss/invalid > 0——观测不通过）",
      rec_d.get("verify_misses", 0) > 0 or rec_d.get("invalid_actions", 0) > 0,
      str({k: rec_d.get(k) for k in ("verify_misses", "invalid_actions",
                                     "steps_log")})[:150])
evd = evaluate_task_outcome(brief="会失败的任务",
                            expected={"expected": ["agent:responded"],
                                      "origin": "user"},
                            report=TL.TaskLoop(
                                TLH._rebuild_env(
                                    _load_index(ctx_d).get(tid_d), ctx_d),
                                tid_d,
                                os.path.join(PILOT, "pilot_d_ledger.json"),
                                ["agent:responded"],
                                constraints={"forbid_ops": [], "forbid_del": [],
                           "brief": "任务：agent:responded 会失败的任务"},
                                config=ctx_d["config"]).report(),
                            agent_response="执行遇到错误：模块导入失败",
                            status="error")
check("D2 评价 failed + 区分执行侧原因",
      evd["verdict"] == "failed" and "执行侧" in evd["haru_judgment"],
      str(evd["haru_judgment"])[:120])
xnodes_d = []
# 失败经验同样可落图（_tl_on_terminal 对 blocked 终态同样触发）
mod.kg = kg_d
mod._tl_ctx = lambda: ctx_d
mod._tl_on_terminal({"terminal": True, "task_id": tid_d,
                     "status": "error", "report": evd and {},
                     "reply": "执行失败"})
xnodes_d = [n for n in kg_d.nodes.values()
            if (n.extra_attrs or {}).get("type") == "collab_experience"]
check("D3 失败经验可追溯落图", len(xnodes_d) == 1
      and xnodes_d[0].extra_attrs.get("verdict") == "failed",
      str(len(xnodes_d)) + " verdict=" + str(
          xnodes_d[0].extra_attrs.get("verdict")) if xnodes_d else "0")

# ══ E 中断与恢复（实际恢复链路：index env_state → _rebuild_env）══
kg_e, ctx_e = mk_pilot_ctx("pilot_e")
ctx_e["config"]["taskloop"]["agent_poll_deadline_s"] = 0.2
res_e = TLH.handle("任务：agent:responded 需要恢复的任务", ctx_e)
tid_e = (res_e or {}).get("task_id")
TLH.idle_step(ctx_e)                            # submit 完成，await 挂起
entry_e = _load_index(ctx_e).get(tid_e)
check("E1 中断点状态已持久化（env_state 含 conversation_id）",
      (entry_e.get("env_state") or {}).get("conversation_id") is not None,
      str(entry_e)[:120])
# 模拟进程重建：全新 ctx/图，仅靠 index+ledger 恢复
kg_e2, ctx_e2 = mk_pilot_ctx("pilot_e_rebuilt")
# 复制持久文件（模拟重启后同一磁盘状态）
shutil.copy(os.path.join(PILOT, "pilot_e_tasks.json"),
            os.path.join(PILOT, "pilot_e_rebuilt_tasks.json"))
shutil.copy(os.path.join(PILOT, "pilot_e_ledger.json"),
            os.path.join(PILOT, "pilot_e_rebuilt_ledger.json"))
ctx_e2["config"]["taskloop"]["index_path"] = os.path.join(
    PILOT, "pilot_e_rebuilt_tasks.json")
ctx_e2["config"]["taskloop"]["ledger_path"] = os.path.join(
    PILOT, "pilot_e_rebuilt_ledger.json")
# mock 侧任务此刻完成（恢复后重新查询 Agent 状态）
cid_e = entry_e["env_state"]["conversation_id"]
mock.finish(cid_e, "恢复后的任务已执行完成，产出结果。")
cont_e = TLH.handle("继续任务", ctx_e2)
check("E2 恢复链路推进至终态（继续任务→台账重建→真实完成）",
      (cont_e or {}).get("terminal") is True
      and (cont_e or {}).get("status") == "completed",
      str(cont_e)[:140])
rec_e = (json.load(open(os.path.join(PILOT, "pilot_e_rebuilt_ledger.json"),
                        encoding="utf-8")) or {}).get(tid_e) or {}
check("E3 重新查询 Agent 状态准确（completed + 核验）",
      rec_e.get("status") == "completed"
      and all(e.get("verified") for e in rec_e.get("steps_log") or []), str(rec_e)[:120])

# ══ F 经验影响后续判断（含负对照）═══════════════════════════════
kg_f, ctx_f = mk_pilot_ctx("pilot_f")
# 第一次：目标暴露问题（mock 返回"2 个函数无测试"）
res_f1 = TLH.handle("任务：agent:responded 检查模块X测试覆盖", ctx_f)
tid_f1 = (res_f1 or {}).get("task_id")
mock.finish(list(mock.convos)[-1],
            "覆盖报告：模块X 共 3 个函数，2 个无单元测试。")
drive_to_terminal(ctx_f, tid_f1)
exp_f1 = {"understanding": "检查模块X测试覆盖", "why": "覆盖缺口",
          "expected": ["生成覆盖报告"], "limits": "", "approach": "比对",
          "origin": "haru"}
ev_f1 = evaluate_task_outcome(brief="检查模块X测试覆盖", expected=exp_f1,
                              report={"goals": 1, "met_by_observation": 1,
                                      "claims_vs_evidence": True,
                                      "steps": 2, "unmet": [],
                                      "status": "completed"},
                              agent_response="覆盖报告：模块X 共 3 个函数，"
                                             "2 个无单元测试。",
                              status="completed")
xf1 = experience_fields("检查模块X测试覆盖", exp_f1, ev_f1, tid_f1)
nx1 = Node(id="Collab_f1", weight=0.6, label="declarative-episodic",
           graph_space="episodic",
           extra_attrs={**xf1,
                        "finding": "模块X 有 2 个函数无单元测试",
                        "source": "taskloop"})
kg_f.add_node(nx1)
check("F1 第一次工作经验落图（含具体发现）",
      nx1.extra_attrs.get("finding"))

# 第二次：相关新目标——调用方（Haru 的预期构造）**主动检索**过往经验
related = [n for n in kg_f.nodes.values()
           if (n.extra_attrs or {}).get("type") == "collab_experience"
           and "模块X" in (n.extra_attrs.get("goal") or "")
           or "模块X" in str((n.extra_attrs or {}).get("finding") or "")]
finding = (related[0].extra_attrs.get("finding") or "") if related else ""
# 有检索 → 教训进入第二次 expected.limits（有依据的变化）
exp_f2_with = {"understanding": "为模块X补齐单元测试",
               "why": "第一次检查发现覆盖缺口",
               "expected": ["补齐 2 个无测试函数的单元测试"],
               "limits": f"已知问题：{finding}" if finding else "",
               "approach": "优先补 2 个缺口函数",
               "origin": "haru"}
# 负对照：不检索时构造的 expected（无教训）
exp_f2_without = {"understanding": "为模块X补齐单元测试", "why": "覆盖缺口",
                  "expected": ["补齐单元测试"], "limits": "",
                  "approach": "补测试", "origin": "haru"}
check("F2 检索到第一次经验（相关目标命中）", len(related) >= 1)
check("F3 有检索时 expected.limits 携带第一次发现（有依据的变化）",
      "2 个函数无单元测试" in exp_f2_with["limits"])
check("F4 负对照：无检索时 expected 不含该教训（自动影响机制缺失的"
      "如实呈现）", exp_f2_without["limits"] == "")
res_f2 = TLH.propose_goal(ctx_f, "为模块X补齐单元测试",
                          source="haru", expected=exp_f2_with)
tid_f2 = (res_f2 or {}).get("task_id")
idx_f2 = _load_index(ctx_f).get(tid_f2, {})
check("F5 第二次候选登记（expected.limits 携带教训）",
      (idx_f2.get("expected") or {}).get("limits") == exp_f2_with["limits"],
      str(idx_f2.get("expected"))[:150])

# ══ 清理（只删本测试自建 tmp）═══════════════════════════════════
mock.close()
shutil.rmtree(PILOT, ignore_errors=True)
check("Z 隔离环境已销毁", not os.path.exists(PILOT))

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
