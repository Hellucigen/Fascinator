# -*- coding: utf-8 -*-
"""Experience-Guided Reasoning 验收（R-协作 M3，2026-11-20）。

核心实验：**同一 propose_goal 输入**在不同图状态下，expected.reasoning
（判断载体）的差异——Control / Treatment / Negative Control / Updated
Evidence / Unverified 全对照。所有状态变化由真实被测代码产生（落图/
演进边/召回/判断），测试不预写判断结果。

另覆盖：激活层参与（experience 经扩散可达）、可信度与激活强度分离。
全隔离（tmp index/ledger、内存图、Mock Server）。零 LLM、零生产写入。
运行：python tests/test_collab_experience_reasoning.py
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
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.path.insert(0, os.path.join(_cog, "experiments", "general_loop"))
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node, Edge
from collab_eval import (experience_fields, recall_collab_experience_full,
                         build_reasoning, link_experience_update)
import taskloop_host as TLH
import taskloop as TL
from diffusion_engine import DiffusionEngine

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


GOAL = "为模块X补齐单元测试并检查覆盖"

# ══ Mock Agent Server（最小）═════════════════════════════════════
class MockAgentServer:
    def __init__(self, final_text=""):
        self.final_text = final_text
        self.convos = {}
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

    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


def mk_ctx(kg, tmp, mock_base):
    return {"config": {"taskloop": {
        "enabled": True, "parse_enabled": True, "adapters": ["agent"],
        "index_path": os.path.join(tmp, "tasks.json"),
        "ledger_path": os.path.join(tmp, "ledger.json"),
        "queue_path": os.path.join(tmp, "queue.json"),
        "agent_server_url": mock_base,
        "agent_workspace": os.path.join(tmp, "ws"),
        "agent_poll_deadline_s": 3.0}},
        "kg": kg, "engine": None,
        "nlp": types.SimpleNamespace(ask=lambda t, u: json.dumps(
            {"preds": ["agent:responded"], "constraints": {}}))}


def xp_node(kg, nid, goal, finding, verdict, created, *, act=0.9):
    ea = experience_fields(goal, {"expected": [goal], "origin": "haru"},
                           {"verdict": verdict, "met_expectations": [],
                            "unmet_expectations": [], "unverifiable": [],
                            "haru_judgment": "", "evidence_basis": "台账"},
                           nid)
    ea.update({"finding": finding, "id": nid,
               "created_ts": created, "created": time.strftime(
                   "%Y-%m-%d %H:%M:%S", time.localtime(created))})
    n = Node(id=nid, weight=0.6, label="declarative-episodic",
             graph_space="episodic", activation=act, extra_attrs=ea)
    kg.add_node(n)
    return n


T_OLD = time.time() - 86400 * 2          # 两天前
T_NEW = time.time() - 3600               # 一小时前


def propose(kg, tmp, mock_base, utterance=GOAL):
    ctx = mk_ctx(kg, tmp, mock_base)
    res = TLH.propose_goal(ctx, utterance, source="haru")
    tid = (res or {}).get("task_id")
    exp = (_load_index := None) or None
    from taskloop_host import _load_index
    exp = (_load_index(ctx).get(tid) or {}).get("expected") or {}
    return res, exp, ctx


# ══ 实验 A：经验改变问题分析（Control vs Treatment）══════════════
mock_a = MockAgentServer("覆盖报告：模块X 共 3 个函数，2 个无单元测试。")
tmp_c = tempfile.mkdtemp(prefix="m3c_")
res_ctl, exp_ctl, _ = propose(KnowledgeGraph(), tmp_c, mock_a.base)
r_ctl = exp_ctl.get("reasoning") or {}
check("A-CTL 无历史经验 → judgment=None（经验不改变判断——允许不采用）",
      r_ctl.get("judgment") is None
      and r_ctl.get("prior_experiences") == [], str(r_ctl)[:120])

tmp_t = tempfile.mkdtemp(prefix="m3t_")
kg_t = KnowledgeGraph()
xp_node(kg_t, "Collab_x1", "检查模块X的函数测试覆盖",
        "模块X 有 2 个函数无单元测试", "partial", T_OLD)
res_trt, exp_trt, _ = propose(kg_t, tmp_t, mock_a.base)
r_trt = exp_trt.get("reasoning") or {}
check("A-TRT 相关经验 → judgment 形成（重新确认缺口）",
      r_trt.get("judgment") and "重新确认" in r_trt["judgment"],
      str(r_trt)[:150])
check("A-TRT approach 调整（先确认缺口现状再定范围）",
      r_trt.get("approach_adjustment") and
      "先重新检查" in r_trt["approach_adjustment"], str(r_trt)[:150])
check("A-TRT 判断可追溯到具体经验节点",
      r_trt.get("prior_experiences") == ["Collab_x1"], str(r_trt)[:120])
check("A-DIFF Control/Treatment 差异可比较（同输入异图状态）",
      r_ctl.get("judgment") != r_trt.get("judgment"))
mock_a.close()

# ══ 实验 B：经验改变方案选择（成功方案 vs 失败方案共存）══════════
mock_b = MockAgentServer("done")
tmp_b = tempfile.mkdtemp(prefix="m3b_")
kg_b = KnowledgeGraph()
xp_node(kg_b, "Collab_b_ok", "模块X的检索改进",
        "语义召回方案在模块X核验通过", "success", T_OLD)
xp_node(kg_b, "Collab_b_fail", "模块X的检索改进",
        "关键词过滤方案执行失败：召回为零", "failed", T_OLD - 3600)
res_b, exp_b, _ = propose(kg_b, tmp_b, mock_b.base,
                          "为模块X改进检索质量")
r_b = exp_b.get("reasoning") or {}
check("B1 判断引用成功方案经验（当前状态依据）",
      r_b.get("judgment") and "核验" in r_b["judgment"], str(r_b)[:150])
check("B2 失败经验进风险提醒（不泛化为必然失败）",
      r_b.get("judgment") and "不必然重演" in r_b["judgment"],
      str(r_b)[:150])
check("B3 判断载体带两类经验节点（可追溯）",
      len(r_b.get("prior_experiences")) == 2, str(r_b)[:120])

# ══ 实验 C：新证据推翻旧经验（Updated Evidence）═════════════════
mock_c = MockAgentServer("done")
tmp_c2 = tempfile.mkdtemp(prefix="m3c2_")
kg_c2 = KnowledgeGraph()
xp_node(kg_c2, "Collab_c_old", "检查模块X的函数测试覆盖",
        "模块X 有 2 个函数无单元测试", "partial", T_OLD)
xp_node(kg_c2, "Collab_c_new", "检查模块X的函数测试覆盖",
        "重新检查：2 个缺口已补齐，测试全部通过", "success", T_NEW)
link_experience_update(kg_c2, "Collab_c_new")   # 新经验—[验证更新]→旧经验
res_c2, exp_c2, _ = propose(kg_c2, tmp_c2, mock_c.base)
r_c2 = exp_c2.get("reasoning") or {}
check("C1 旧经验被演进边标记（updated_by）",
      kg_c2.nodes["Collab_c_old"].extra_attrs.get("updated_by")
      == "Collab_c_new")
check("C2 judgment 识别更新（旧结论不再作为当前事实）",
      r_c2.get("judgment") and "已被后续经验更新" in r_c2["judgment"]
      and "不再作为" in r_c2["judgment"], str(r_c2)[:150])
check("C3 current 只含新经验（旧结论不再当当前事实）",
      r_c2.get("prior_experiences") == ["Collab_c_new"]
      and any(s["node_id"] == "Collab_c_old"
              for s in r_c2.get("superseded")), str(r_c2)[:150])
# 对照：无新证据的相同目标 → 判断为"需重新确认缺口"（实验 A 同款）
tmp_c3 = tempfile.mkdtemp(prefix="m3c3_")
kg_c3 = KnowledgeGraph()
xp_node(kg_c3, "Collab_c_old_only", "检查模块X的函数测试覆盖",
        "模块X 有 2 个函数无单元测试", "partial", T_OLD)
_, exp_c3, _ = propose(kg_c3, tmp_c3, mock_c.base)
r_c3 = exp_c3.get("reasoning") or {}
check("C4 对照：无更新证据时判断=重新确认缺口（不被跳过）",
      r_c3.get("judgment") and "重新确认" in r_c3["judgment"],
      str(r_c3)[:120])

# ══ 实验 D：负对照（无关经验不影响判断）═════════════════════════
mock_d = MockAgentServer("done")
tmp_d = tempfile.mkdtemp(prefix="m3d_")
kg_d = KnowledgeGraph()
xp_node(kg_d, "Collab_d_unrel", "整理厨房橱柜的调料分类",
        "调料分类完成", "success", T_OLD)
_, exp_d, _ = propose(kg_d, tmp_d, mock_d.base)
r_d = exp_d.get("reasoning") or {}
check("D1 无关经验 → judgment=None（不被词面强行关联）",
      r_d.get("judgment") is None
      and r_d.get("prior_experiences") == [], str(r_d)[:120])

# ══ 实验 E：不确定经验（unverified）+ 激活强度与可信度分离 ══════
mock_e = MockAgentServer("done")
tmp_e = tempfile.mkdtemp(prefix="m3e_")
kg_e = KnowledgeGraph()
xp_node(kg_e, "Collab_e_unv", "模块Y的性能优化",
        "模块Y 性能瓶颈已解决（未经核验）", "unverified", T_OLD, act=5.0)
_, exp_e, _ = propose(kg_e, tmp_e, mock_e.base,
                      utterance="继续优化模块Y的性能")
r_e = exp_e.get("reasoning") or {}
check("E1 unverified → 列为待验证线索（不作判断依据）",
      r_e.get("judgment") and "待验证线索" in r_e["judgment"],
      str(r_e)[:150])
check("E2 高激活（5.0）不改变可信度（不进 approach 依据）",
      not r_e.get("approach_adjustment")
      or "性能瓶颈已解决" not in r_e["approach_adjustment"],
      str(r_e)[:150])

# ══ 激活层：经验参与实际认知过程（扩散可达）═════════════════════
kg_act = KnowledgeGraph()
cfg_act = {"propagation_rules": {}}
eng = DiffusionEngine(kg_act, cfg_act)
xp_node(kg_act, "Collab_act", "检查模块X的函数测试覆盖",
        "模块X 有 2 个函数无单元测试", "partial", T_OLD, act=0.9)
kg_act.add_node(Node(id="模块X", weight=0.8, label="declarative-semantic",
                     graph_space="semantic", activation=2.0))
kg_act.add_edge(Edge(src="模块X", dst="Collab_act", relation="涉及",
                     weight=0.6))
try:
    eng.mark_active(["模块X"])                # 语义种子进活跃前沿
    eng.diffuse_round(max_steps=2)
except Exception as e:                              # noqa: BLE001
    print("  [diffuse 跳过]", type(e).__name__, str(e)[:60])
exp_node = kg_act.nodes.get("Collab_act")
_act = float(exp_node.activation or 0) if exp_node else 0.0
check("F1 experience 节点参与扩散（激活被引擎处理：衰减后在场且>0）",
      exp_node is not None and 0 < _act != 0.9,
      f"act={_act}")
_tk = eng.get_topk(k=30)
_tk_nodes = _tk[0] if isinstance(_tk, tuple) else _tk
topk_ids = [str((x.get("id") if isinstance(x, dict) else getattr(x, "id", x)))
            for x in _tk_nodes]
check("F2 experience 进入活跃前沿（get_topk 可见）",
      any("Collab_act" == x for x in topk_ids), str(topk_ids)[:150])

# ══ 端到端：TaskLoop 全链（reasoning 载体随提案进入执行链）═══════
mock_e2 = MockAgentServer("覆盖报告：模块X 共 3 个函数，2 个无单元测试。")
tmp_e2 = tempfile.mkdtemp(prefix="m3e2e_")
kg_e2 = KnowledgeGraph()
xp_node(kg_e2, "Collab_e2", "检查模块X的函数测试覆盖",
        "模块X 有 2 个函数无单元测试", "partial", T_OLD)
ctx = mk_ctx(kg_e2, tmp_e2, mock_e2.base)
res = TLH.propose_goal(ctx, GOAL, source="haru")
tid = (res or {}).get("task_id")
appr = TLH.handle("批准任务", ctx)
check("G1 批准后执行（reasoning 载体随提案进执行链）",
      (appr or {}).get("kind") == "approved")
while True:
    ev = TLH.handle("继续任务", ctx)
    if (ev or {}).get("status") in ("completed", "partial", "blocked"):
        break
check("G2 全链完成（台账核验）", (ev or {}).get("status") == "completed")
exp_after = TLH._load_index(ctx).get(tid, {}).get("expected") or {}
check("G3 reasoning 载体持久化于 index（审批→执行全程在场）",
      (exp_after.get("reasoning") or {}).get("judgment") is not None,
      str(exp_after.get("reasoning"))[:120])
mock_e2.close()

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
