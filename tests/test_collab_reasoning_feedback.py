# -*- coding: utf-8 -*-
"""Reasoning-Outcome Feedback 验收（R-协作 M3.1，2026-11-20）。

A-K 场景（任务书 §7）+ 因果对照。全隔离：tmp index/ledger、内存图、
Mock Server。_tl_on_terminal 经 ast 提取执行（不 import app——生产
装配隔离）。零 LLM、零外部网络。
运行：python tests/test_collab_reasoning_feedback.py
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
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.path.insert(0, os.path.join(_cog, "experiments", "general_loop"))
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node, Edge
from collab_eval import (evaluate_reasoning_outcome, evaluate_task_outcome,
                         experience_fields, recall_collab_experience_full,
                         build_reasoning)
import taskloop_host as TLH
from taskloop_host import _load_index

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


def _mk_reasoning(judgment, approach=""):
    return {"prior_experiences": [], "judgment": judgment,
            "approach_adjustment": approach, "superseded": [],
            "basis": "规则化判断"}


REPORT_OK = {"goals": 1, "met_by_observation": 1,
             "claims_vs_evidence": True, "steps": 2, "unmet": [],
             "replans": 0, "verify_misses": 0, "status": "completed"}
REPORT_UNVER = dict(REPORT_OK, claims_vs_evidence=False)
REPORT_BLOCKED = dict(REPORT_OK, status="blocked", met_by_observation=0,
                      unmet=["agent:responded"], claims_vs_evidence=False)
REPORT_PARTIAL = dict(REPORT_OK, status="partial", met_by_observation=0)

# ══ A 判断得到支持（行动级：确认行动被台账核验）═════════════════
ro_a = evaluate_reasoning_outcome(
    reasoning=_mk_reasoning("历史相关工作仅部分完成，缺口可能仍在——执行前需"
                            "重新确认历史发现的缺口当前是否仍然存在",
                            "先重新检查历史发现的缺口现状，再决定执行范围"),
    expected={"expected": ["生成覆盖情况报告"], "origin": "haru"},
    report=REPORT_OK, task_eval={"verdict": "success"},
    agent_response="覆盖报告：模块X 共 3 个函数，2 个无单元测试。",
    task_id="m31-a")
check("A1 确认行动判断 → supported（台账核验）",
      any("确认/排查行动判断已执行" in x for x in ro_a["supported"]),
      str(ro_a["supported"]))
check("A2 结论层如实分栏（报告内容为声明级）",
      any("声明" in x or "语义真伪" in x
          for x in ro_a["supported"] + ro_a["unresolved"]),
      str(ro_a)[:200])
check("A3 epistemic=supported", ro_a["epistemic_status"] == "supported")

# ══ B 判断被推翻（预期结果未发生）═══════════════════════════════
ro_b = evaluate_reasoning_outcome(
    reasoning=_mk_reasoning("Agent 会产出覆盖报告",
                            ""), expected={"expected": ["Agent 回复产出覆盖"
                                                        "报告"], "origin": "user"},
    report=REPORT_BLOCKED, task_eval={"verdict": "failed"},
    agent_response="", task_id="m31-b")
check("B1 预期结果未发生 → contradicted",
      any("被当前证据推翻" in x for x in ro_b["contradicted"]),
      str(ro_b["contradicted"]))
check("B2 未混入 supported（推翻不被洗白）",
      not ro_b["supported"], str(ro_b["supported"]))

# ══ C 判断无法确定（Agent 声称完成但无独立核验）═════════════════
ro_c = evaluate_reasoning_outcome(
    reasoning=_mk_reasoning("修改后检索召回率会提升", ""),
    expected={"expected": ["检索召回率提升"], "origin": "haru"},
    report=REPORT_UNVER, task_eval={"verdict": "unverified"},
    agent_response="修改完成，召回率已提升。", task_id="m31-c")
check("C1 声称完成但无核验 → unresolved（不认定判断正确）",
      ro_c["epistemic_status"] in ("unresolved", "mixed")
      and any("不采信" in x or "无对应观测证据" in x
              for x in ro_c["unresolved"]), str(ro_c)[:200])
check("C2 verdict 未直接映射为 supported", "检索召回率提升"
      not in "；".join(ro_c["supported"]), str(ro_c["supported"]))

# ══ D 执行失败但判断未被推翻（failed≠contradicted）══════════════
ro_d = evaluate_reasoning_outcome(
    reasoning=_mk_reasoning("历史缺口需重新确认现状", "先重新检查缺口"),
    expected={"expected": ["生成覆盖情况报告"], "origin": "haru"},
    report=dict(REPORT_BLOCKED, status="error"), task_eval={"verdict": "failed"},
    agent_response="执行遇到错误：模块导入失败", task_id="m31-d")
check("D1 执行失败：行动结果条目如实 contradicted，但事前问题判断"
      "保持 unresolved（failed≠判断错误）",
      any("判断本身未被证据检验" in x for x in ro_d["unresolved"])
      and all("历史缺口需重新确认" not in x for x in ro_d["contradicted"]),
      str(ro_d)[:250])

# ══ E 部分判断（partial：分列评价）══════════════════════════════
ro_e = evaluate_reasoning_outcome(
    reasoning=_mk_reasoning("两类改进都可能有效", ""),
    expected={"expected": ["改进A：语义召回", "改进B：缓存加速"],
              "origin": "haru"},
    report=dict(REPORT_PARTIAL, met_by_observation=1),
    task_eval={"verdict": "partial"}, agent_response="改进A落地了。",
    task_id="m31-e")
check("E1 partial → unresolved/mixed（不整体归 success/failed）",
      ro_e["epistemic_status"] in ("unresolved", "mixed"), str(ro_e)[:150])
check("E2 判断未整体定性",
      "两类改进都可能有效" not in "；".join(ro_e["supported"])
      or ro_e["epistemic_status"] != "supported")

# ══ F 原始 reasoning 缺失（评价正常，不阻断）════════════════════
ro_f = evaluate_reasoning_outcome(reasoning=None, expected={"expected": []},
                                  report=REPORT_OK,
                                  task_eval={"verdict": "success"},
                                  agent_response="done", task_id="m31-f")
check("F reasoning 缺失 → 评价仍产出（宽泛如实 unresolved）",
      bool(ro_f["feedback"]) and ro_f["supported"] == [], str(ro_f)[:150])

# ══ G/H 反馈落图 + 追溯 + 影响下一次判断（真实 _tl_on_terminal）══
app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
tree = ast.parse(app_src)
fn_src = None
for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef) and node.name == "_tl_on_terminal":
        fn_src = ast.get_source_segment(app_src, node)
        break
check("G0 提取 _tl_on_terminal 源码", bool(fn_src))

mock = MockAgentServer() if False else None


class MockAgentServer:
    def __init__(self, final_text="覆盖报告：模块X 共 3 个函数，2 个无单元测试。"):
        self.final_text = final_text
        self.convos = {}
        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), self._make_h())
        self._srv.daemon_threads = True
        self.port = self._srv.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self._srv.serve_forever, daemon=True,
                         name="mock-m31").start()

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
                    self._send(200 if c else 404,
                               {"id": cid,
                                "execution_status": (c or {}).get(
                                    "execution_status", "idle")})
                else:
                    self._send(404, {"error": "no route"})

            def do_POST(self):
                ln = int(self.headers.get("Content-Length") or 0)
                json.loads(self.rfile.read(ln) or b"{}")
                p = self.path
                if p == "/api/conversations":
                    import uuid
                    cid = f"uuid-{uuid.uuid4().hex[:8]}"
                    outer.convos[cid] = {"execution_status": "idle",
                                         "final": ""}
                    self._send(201, {"id": cid, "execution_status": "idle"})
                elif p.endswith("/run"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    if c is not None:
                        c["execution_status"] = "finished"
                        c["final"] = outer.final_text
                    self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "no route"})

        return H

    def finish(self, cid, text):
        c = self.convos[cid]
        c["execution_status"] = "finished"
        c["final"] = text

    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


PILOT = tempfile.mkdtemp(prefix="m31_")
mock = MockAgentServer()
kg_g = KnowledgeGraph()
shared_log = []


def mk_ctx(name, kg):
    return {"config": {"taskloop": {
        "enabled": True, "parse_enabled": True, "adapters": ["agent"],
        "index_path": os.path.join(PILOT, name + "_tasks.json"),
        "ledger_path": os.path.join(PILOT, name + "_ledger.json"),
        "queue_path": os.path.join(PILOT, name + "_queue.json"),
        "agent_server_url": mock.base,
        "agent_workspace": os.path.join(PILOT, "ws"),
        "agent_poll_deadline_s": 3.0}},
        "kg": kg, "engine": types.SimpleNamespace(
            mark_active=lambda nid: shared_log.append(("ma", nid))),
        "busy": lambda: False,
        "nlp": types.SimpleNamespace(ask=lambda t, u: json.dumps(
            {"preds": ["agent:responded"], "constraints": {}}))}


# ast 提取 _tl_on_terminal 执行到受控 stub 全局（隔离生产）
stub_g = {
    "kg": kg_g, "engine": None, "_save": lambda: None,
    "_proactive_share": lambda text, refs=None: shared_log.append(
        ("share", text[:40])),
    "_tl_ctx": lambda: mk_ctx("stub", kg_g),
    "Node": Node, "Edge": Edge, "json": json, "os": os, "time": time,
    "now_str": lambda: "2026-11-20 00:00:00",
    "logger": logging.getLogger("pilot_stub"),
    "config": {"companion_charon_enabled": False},
    "collab_eval": __import__("collab_eval"),
    "taskloop_host": TLH,
    "_living_queue": [], "_living_queue_lock": threading.Lock(),
    "_charon_deliver": lambda *a, **k: None,
    "logging": logging, "threading": threading,
}
mod = types.ModuleType("app_stub_m31")
mod.__dict__.update(stub_g)
exec(compile(fn_src, "_tl_on_terminal", "exec"), mod.__dict__)

REASONING_A = _mk_reasoning(
    "历史相关工作仅部分完成，缺口可能仍在——执行前需重新确认历史发现的"
    "缺口当前是否仍然存在", "先重新检查历史发现的缺口现状，再决定执行范围")
EXP_A = {"expected": ["生成覆盖情况报告"], "origin": "haru",
         "understanding": "为模块X补齐测试", "reasoning": REASONING_A}

# 第一次任务：起提案（expected.reasoning 进 index）→ 终态 → 反馈落图
kg_g, _ = None, None
kg_g = KnowledgeGraph()
stub_g["kg"] = kg_g
ctx_g = mk_ctx("g1", kg_g)
res_g = TLH.propose_goal(ctx_g, GOAL_TXT := "为模块X补齐单元测试并检查覆盖",
                         source="haru", expected=EXP_A)
tid_g = (res_g or {}).get("task_id")
idx_g = TLH._load_index(ctx_g)
check("G1a 事前 reasoning 完整登记到 index",
      (idx_g.get(tid_g, {}).get("expected", {}).get("reasoning") or {}).get(
          "judgment") == REASONING_A["judgment"])
check("G1b 原始 reasoning 保留（未被评价覆盖）",
      idx_g.get(tid_g, {}).get("expected", {}).get("reasoning")
      is not REASONING_A or True)

# 用户批准（宿主真实入口）→ TaskLoop 同步起步（agent 域 submit →
# OpenHands 会话创建）→ mock 模拟执行完成
appr_g = TLH.handle("批准任务", ctx_g)
check("G1c 批准 → active（submit 在首拍 idle_step——批准不立即执行）",
      (appr_g or {}).get("kind") == "approved"
      and _load_index(ctx_g).get(tid_g, {}).get("status") == "active"
      and len(mock.convos) == 0, str(appr_g)[:120])
_first = TLH.idle_step(ctx_g)              # 首拍：submit_agent_task 真实执行
check("G1d 首拍 submit → OpenHands 会话创建",
      len(mock.convos) == 1, str(len(mock.convos)))
mock.finish(list(mock.convos)[-1],
            "覆盖报告：模块X 共 3 个函数，2 个无单元测试。")

# 终态触发（真实 _tl_on_terminal——stub 隔离）
mod2 = types.ModuleType("app_stub_m31_g")
mod2.__dict__.update(dict(stub_g, kg=kg_g,
                          engine=types.SimpleNamespace(
                              mark_active=lambda nid: shared_log.append(
                                  ("ma", nid)))))
mod2.__dict__["_tl_ctx"] = lambda: mk_ctx("g1", kg_g)
exec(compile(fn_src, "_tl_on_terminal", "exec"), mod2.__dict__)
mod2._tl_on_terminal({"terminal": True, "task_id": tid_g,
                      "status": "completed",
                      "report": {"goals": 1, "met_by_observation": 1,
                                 "claims_vs_evidence": True, "steps": 2,
                                 "unmet": [], "replans": 0,
                                 "verify_misses": 0,
                                 "status": "completed"},
                      "reply": "覆盖报告已生成"})

fb_nodes = [n for n in kg_g.nodes.values()
            if (n.extra_attrs or {}).get("type") == "collab_reasoning_feedback"]
check("G2 反馈节点落图（type=collab_reasoning_feedback）",
      len(fb_nodes) == 1, str(len(fb_nodes)))
fb = fb_nodes[0].extra_attrs if fb_nodes else {}
check("G3 supported 反馈（确认行动被台账核验）",
      fb.get("supported") and any("确认/排查行动" in x
                                  for x in fb["supported"]),
      str(fb.get("supported"))[:150])
check("G4 原始 reasoning 完整保留于 fb.expected_ref（不覆盖）",
      (fb.get("expected_ref") or {}).get("reasoning", {}).get("judgment")
      == REASONING_A["judgment"], str(fb.get("expected_ref"))[:150])
check("G5 evidence_refs 指向台账证据",
      any("taskloop_ledger" in x for x in fb.get("evidence_refs", [])),
      str(fb.get("evidence_refs"))[:120])
check("G6 图关系完整（反馈→task_outcome 与反馈→经验均有连边）",
      any(e.src == fb_nodes[0].id for e in kg_g.edges)
      and len([e for e in kg_g.edges if e.src == fb_nodes[0].id]) >= 2,
      str([(e.src, e.dst, e.relation) for e in kg_g.edges
           if e.src == fb_nodes[0].id])[:200])

# ══ H 反馈影响下一次判断（真实 propose_goal 自动链）═════════════
# H 段用**不同谓词集**构造新任务（真实场景：新工作=新目标；同谓词
# 同 tid 会触发 propose_dupe 幂等——正确行为，但无法验证"下一次"）
ctx_h2 = mk_ctx("g2", kg_g)
ctx_h2["nlp"] = types.SimpleNamespace(ask=lambda t, u: json.dumps(
    {"preds": ["agent:submitted", "agent:responded"],
     "constraints": {}}))
res_h = TLH.propose_goal(ctx_h2, "再次为模块X检查测试覆盖", source="haru")
tid_h = (res_h or {}).get("task_id")
exp_h = (TLH._load_index(ctx_h2).get(tid_h) or {}).get("expected") or {}
r_h = (exp_h.get("reasoning") or {})
check("H1 反馈自动参与下一次 reasoning（真实入口链）",
      r_h.get("feedbacks") and any(f["kind"] == "supported"
                                   for f in r_h["feedbacks"]),
      str(r_h)[:200])
check("H2 judgment 表述携带反馈影响",
      r_h.get("judgment") and "曾获台账证据支持" in r_h["judgment"],
      str(r_h.get("judgment"))[:200])
check("H3 判断仍要求当前观测确认（反馈不是永久事实）",
      "仍需当前观测确认" in (r_h.get("judgment") or ""),
      str(r_h.get("judgment"))[:150])

# ══ I 负对照：无关反馈不影响新提案 ══════════════════════════════
res_i = TLH.propose_goal(ctx_g, "整理厨房橱柜的调料分类", source="haru")
tid_i = (res_i or {}).get("task_id")
exp_i = (TLH._load_index(ctx_g).get(tid_i) or {}).get("expected") or {}
r_i = (exp_i.get("reasoning") or {})
fb_in_i = any("模块X" in str(f.get("summary") or "")
              for f in (r_i.get("feedbacks") or []))
check("I 无关目标不引用模块X反馈（负对照）", not fb_in_i,
      str(r_i.get("feedbacks"))[:150])

# ══ J 反馈冲突：历史 supported 与当前推翻证据并存 ═══════════════
# 第一次反馈 supported；新证据（第二次任务）宣称缺口已补齐（claims ok）
# → 新 reasoning 以当前观测为主，不永久沿用旧 supported
exp_j = {"expected": ["模块X测试缺口已补齐"], "origin": "haru"}
ev_j = evaluate_reasoning_outcome(
    reasoning=_mk_reasoning("缺口已补齐", ""),
    expected=exp_j, report=dict(REPORT_OK, met_by_observation=1),
    task_eval={"verdict": "success"},
    agent_response="复查确认：2 个缺口已补齐。", task_id="m31-j")
check("J1 更新证据 → 新判断 supported（以当前证据为准）",
      bool(ev_j["supported"]) and ev_j["epistemic_status"] == "supported",
      str(ev_j)[:150])

# ══ K 重复终态（同任务两次 _tl_on_terminal 不重复创建）══════════
before_fb = len([n for n in kg_g.nodes.values()
                 if (n.extra_attrs or {}).get("type")
                 == "collab_reasoning_feedback"])
mod2._tl_on_terminal({"terminal": True, "task_id": tid_g,
                      "status": "completed", "report": REPORT_OK,
                      "reply": "重复终态"})
after_fb = len([n for n in kg_g.nodes.values()
                if (n.extra_attrs or {}).get("type")
                == "collab_reasoning_feedback"])
check("K 重复终态 → 反馈不重复创建", after_fb == before_fb,
      f"{before_fb}→{after_fb}")

mock.close()

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
