# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.2 — A/B 实验机制验收（Mock 全流程）。

任务书 §八：配对/分组/隔离/独立核验/记录/幂等/汇总——Mock Server
零真实 Token。真实 A/B 入口闸门默认关（test_collab_m52_real_ab.py）。
运行：python tests/test_collab_m52_experiment.py
"""
import json
import os
import sys
import tempfile
import threading
import time
import time as _time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "tests"))
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node    # noqa: E402
import collab_model as CM                            # noqa: E402
import collab_ab_runner as R                         # noqa: E402
from tests.m52_real_profile import build_real_profile  # noqa: E402
# MockServer 本地定义（避免 import 触发 m42 顶层 sys.exit）

FAILS = [0]
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILS[0] += 1


class MockServer:
    """状态可编程：convos[cid]={"status":…}；usage[cid]=tokens；
    run 允许重复调用（记录次数供防重断言）。"""

    def __init__(self, auto_finish=True, srv_root=None):
        self.auto_finish = auto_finish
        self.srv_root = srv_root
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
                    if outer.auto_finish:
                        def _fin(cid=cid):
                            _time.sleep(0.6)
                            with outer.lock:
                                c = outer.convos.get(cid)
                                if c and c["execution_status"] == "running":
                                    c["execution_status"] = "finished"
                                    c["_final"] = "修复完成，测试通过。"
                            # M4.2 观测链形状：usage 快照落盘（server
                            # 持久化模拟——预算闸/记录读真实链）
                            if outer.srv_root:
                                import uuid as _u
                                ev = os.path.join(
                                    outer.srv_root, "conversations", cid,
                                    "events")
                                os.makedirs(ev, exist_ok=True)
                                with open(os.path.join(
                                        ev, f"event-00001-"
                                        f"{_u.uuid4().hex[:8]}.json"),
                                        "w", encoding="utf-8") as f:
                                    json.dump({"kind":
                                               "ConversationStateUpdate"
                                               "Event", "key": "stats",
                                               "value": {"usage_to_metrics":
                                                         {"default": {
                        "accumulated_cost": 0.0,
                        "accumulated_token_usage": {
                            "prompt_tokens": 93000,
                            "completion_tokens": 2000}}}}}, f)
                        threading.Thread(target=_fin, daemon=True).start()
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


AGENT_SETTINGS = {"llm": {"model": "openai/qwen3.8-flash",
                          "base_url": "https://maas.example.com/v1",
                          "api_key": "unused-in-mock"}}

# ══ 1 真实画像快照（离线只读——真实数据，不 Mock 冒充）══════════
snap = build_real_profile()
check("1 真实画像快照生成（来源=server 持久化，非 Mock）",
      snap["source"].startswith("real server")
      and snap["n_tasks"] > 0, str(snap["n_tasks"]))
check("1b 充分性如实评估（独立核验=0 → 不足，不宣称可产生有意义 "
      "Treatment）",
      snap["total_verified_success"] == 0
      and snap["sufficient_for_meaningful_treatment"] is False
      and "不足" in snap["assessment"],
      snap["assessment"][:80])
check("1c 快照文件持久化",
      os.path.exists(os.path.join(_r, "tests",
                                  "m52_real_profile_snapshot.json")))

# ══ 2 配对任务构造（§二.2：3 对、同类别、内容不同）═════════════
pairs = R.default_paired_tasks()
check("2 三对任务就绪（每对 A/B 变体，6 任务）",
      len(pairs) == 3 and all(len(p) == 2 for p in pairs))
cats = {CM.task_category(t.brief) for p in pairs for t in p}
check("2b 全部同类别（testing）", cats == {"testing"}, str(cats))
contents = set()
for p in pairs:
    for t in p:
        contents.add(tuple(sorted(t.files.items())))
check("2c 任务内容互不相同（避免前次修改污染）",
      len(contents) == 6, str(len(contents)))

# ══ 3 Mock 全流程：Control/Treatment 各 3 任务 ═════════════════
mock = MockServer()
ROOT = tempfile.mkdtemp(prefix="m52_")
# 预填充画像 KG（Treatment 通道有真实信息——历史样本 low 置信）
ident = {"provider": "openai-compatible", "model": "qwen3.8-flash",
         "agent_type": "openhands", "endpoint_host": "maas.example.com"}
base_kg = KnowledgeGraph()
for i in range(2):
    # 历史经验节点（**不带协作者实体**——Control/Treatment 共享；
    # Treatment 由 rebuild 生成实体，Control 保持无——唯一差异=
    # Collaborator Model 通道，其余经验系统两组一致）
    base_kg.add_node(Node(id=f"Collab_hist{i}", weight=0.6,
                          label="declarative-episodic",
                          graph_space="episodic",
                          extra_attrs={
                              "type": "collab_experience",
                              "task_id": f"hist{i}",
                              "goal": "跑测试修复任务（历史样本）",
                              "verdict": "unresolved",
                              "outcome_kind": "unresolved",
                              "token_total": 90000 + i,
                              "usage_observable": True,
                              "agent": "openhands",
                              "provider": "openai-compatible",
                              "model": "qwen3.8-flash",
                              "endpoint_host": "maas.example.com",
                              "agent_claimed": True,
                              "ledger_verified": False,
                              "independent_verified": False,
                              "guidance_present": False,
                              "created_ts": time.time()}))

mock.srv_root = os.path.join(ROOT, "srv")
runner = R.ABRunner("exp-m52-mock", ROOT, pairs,
                    ["C", "T", "T", "C", "C", "T"],
                    mock.base, AGENT_SETTINGS, base_kg=base_kg,
                    server_root=os.path.join(ROOT, "srv"))
kg_t_snapshot = runner.build_group_kg("T")
snap2 = runner.snapshot_profile(kg_t_snapshot)
check("3 实验前画像快照保存（含置信度与样本）",
      snap2 is not None and bool(snap2.get("entities"))
      and (snap2["entities"][0]["uncertainty"].get("confidence"))
      in ("low", "medium"), str(snap2.get("reason"))[:60])

summary = runner.run(drive_max_idle=8)
check("3b 6 任务全部执行（3 对 × 2 组）",
      summary["n"] == 6 and summary["groups"]["C"]["n"] == 3
      and summary["groups"]["T"]["n"] == 3, str(summary["n"]))
order_seq = [r["group"] for r in sorted(runner.records["tasks"].values(),
                                        key=lambda r: r["execution_order"])]
check("3c 执行顺序按设计交替（C/T/T/C/C/T）",
      order_seq == ["C", "T", "T", "C", "C", "T"], str(order_seq))
wss = {r["workspace"] for r in runner.records["tasks"].values()}
check("3d 六个独立工作区（无共享）", len(wss) == 6, str(len(wss)))

# ══ 4 独立核验语义（§四——五态不压缩）═════════════════════════
recs = runner.records["tasks"]
agent_failed = [r for r in recs.values()
                if r["outcome_kind"] == R.V_AGENT_FAIL]
check("4 Mock 未修复 → 独立核验判 agent_failed（独立于声明）",
      len(agent_failed) >= 4, str(len(agent_failed)))
check("4b 声明与核验分离字段齐备",
      all("claimed_completion" in r and "ledger_verified" in r
          and "independent_verified" in r and "verification_result" in r
          for r in recs.values()))
check("4c 资源字段齐备（token_total/observed/duration/budget_stopped/"
      "usage_observable）",
      all(all(k in r for k in ("token_total", "observed_tokens",
                               "execution_duration", "budget_stopped",
                               "usage_observable"))
          for r in recs.values()))
bad = runner.host_verify(pairs[0][0], os.path.join(ROOT, "no_such_ws"))
check("4d 测试环境不可运行 → host_env_failed（不判 Agent 失败）",
      bad["result"] == R.V_HOST_ENV_FAIL, str(bad["result"]))

# ══ 5 指导通道差异（Control 无画像指导 / Treatment 有）═════════
g_c = {r["proposed_guidance"] for r in recs.values() if r["group"] == "C"}
g_t = {r["proposed_guidance"] for r in recs.values() if r["group"] == "T"}
check("5 Control 无画像指导（guidance_append 空）",
      all(not g for g in g_c), str(g_c))
check("5b Treatment 有画像指导（低置信 → 验证要求追加）",
      all("独立可核验证据" in g for g in g_t if g)
      and any(g for g in g_t), str(g_t)[:120])

# ══ 6 记录完整性与幂等/恢复（§八）═════════════════════════════
rec0 = list(recs.values())[0]
required = ["experiment_id", "pair_id", "group", "task_id",
            "collaborator_id", "task_category", "execution_order",
            "initial_profile_snapshot", "initial_profile_confidence",
            "task_brief", "budget_cap", "proposed_guidance",
            "received_initials", "decisions", "replanning_events",
            "claimed_completion", "ledger_verified", "independent_verified",
            "verification_result", "outcome_kind", "token_total",
            "observed_tokens", "execution_duration", "budget_stopped",
            "usage_observable", "timestamp"]
check("6 实验记录字段齐备（§五清单）",
      all(k in rec0 for k in required),
      str([k for k in required if k not in rec0]))
n_before = len(runner.records["tasks"])
runner.run(drive_max_idle=8)
check("6b 重复 run 幂等（不重复执行/不重复消耗）",
      len(runner.records["tasks"]) == n_before,
      f"{len(runner.records['tasks'])}/{n_before}")
runner2 = R.ABRunner("exp-m52-mock", ROOT, pairs,
                     ["C", "T", "T", "C", "C", "T"],
                     mock.base, AGENT_SETTINGS, base_kg=base_kg)
runner2.records = runner2._load()
check("6c 中断恢复：记录持久化重载",
      len(runner2.records["tasks"]) == n_before)

# ══ 7 汇总指标（§六：原始样本+分母）═══════════════════════════
gs = summary["groups"]["C"]
check("7 汇总含原始样本与分母（hits/n/rate）",
      all("hits" in gs[k] and "n" in gs[k] for k in
          ("independently_verified_success_rate", "failed_rate",
           "unresolved_rate", "budget_stopped_rate")),
      json.dumps(gs, ensure_ascii=False)[:150])
check("7b 实验预算=默认档（未擅自提高）",
      all(r["budget_cap"] == 300000 for r in recs.values()),
      str({r["budget_cap"] for r in recs.values()}))

print(f"\n{'ALL PASS' if not FAILS[0] else 'HAS FAILURES'} "
      f"({TOTAL[0] - FAILS[0]}/{TOTAL[0]})")
sys.exit(1 if FAILS[0] else 0)
