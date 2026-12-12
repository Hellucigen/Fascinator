# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.3 — 真实经验积累入口（**闸门默认关**）。

任务书 §六：本任务**不自动获得 Token 消耗授权**——默认 SKIP。
授权后（FAS_M53_REAL=1）执行 3 个真实任务，为 Collaborator Model
积累独立核验能力/行为证据：

## 停止点报告（§六）

| 项 | 值 |
|---|---|
| 任务列表 | p1_A（sub 加减号）、p2_B（safe_abs 负数）、p3_A（get_name 缺键）|
|  | ——均来自 collab_ab_runner.default_paired_tasks（testing 类，|
|  | 独立 tmp 工作区，宿主可独立核验）|
| 单任务预算上限 | 300,000 tokens（M4.4 默认档，不提高不关闭）|
| 总预算上限 | 900,000 tokens（3×300K 硬上界）|
| 预计实际消耗 | 25-50 万 tokens（单任务实测 8-16 万）|
| 预计时长 | 5-15 分钟 |
| 需要的启动授权 | 明确批准 3 个真实任务的 Token 消耗 + `FAS_M53_REAL=1` |

## 执行流程（授权后）

每任务：propose→批准→idle_step 推进（M4.3 预算闸全程在线）→
宿主独立核验（host_verify）→ 终态显式字段写回 → update_collaborator_model
→ 前后画像快照。记录落 experiments.json（与生产记忆隔离）。
"""
import json
import os
import sys
import tempfile
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.path.insert(0, _r)
sys.stdout.reconfigure(encoding="utf-8")

if os.environ.get("FAS_M53_REAL") != "1":
    print("SKIP — 真实经验积累未获 Token 授权（FAS_M53_REAL 未设置）。")
    print("准备状态：任务设计/独立核验/积累语义/快照机制全部就绪"
          "（离线 13/13 + 核验 7/7）。")
    print("所需：3 任务授权（总上限 900K tokens，预计实际 25-50 万）。")
    sys.exit(0)

# ── 授权后执行（M4.3/M4.4 预算保护全程在线，不得关闭）────────────
from graph_model import KnowledgeGraph                # noqa: E402
import collab_ab_runner as R                          # noqa: E402
import collab_model as CM                             # noqa: E402
import taskloop_host as TLH                           # noqa: E402
from taskloop_host import _load_index                 # noqa: E402

SERVER = os.environ.get("FAS_M53_SERVER", "http://127.0.0.1:8020")
SECRET = json.load(open(os.path.join(_r, "data", "llm_secret.json"),
                        encoding="utf-8"))
AGENT_SETTINGS = {"agent_kind": "openhands", "llm": {
    "model": "openai/qwen3.8-flash",
    "base_url": "https://maas.qianwenaiapi.com/compatible-mode/v1",
    "api_key": SECRET["api_key"], "usage_id": "fas-m53",
    "temperature": 0.1, "max_output_tokens": 4096}}
ROOT = os.environ.get("FAS_M53_EXP_DIR") or os.path.join(
    tempfile.gettempdir(), "m53_accumulate")
os.makedirs(ROOT, exist_ok=True)

# 任务：3 个（来自配对任务库——同 testing 类、互不相同、独立可核验）
all_pairs = R.default_paired_tasks()
chosen = [all_pairs[0][0], all_pairs[1][1], all_pairs[2][0]]  # p1_A/p2_B/p3_A

kg = KnowledgeGraph()          # 实验 KG（隔离；生产记忆零写入）
runner = R.ABRunner("exp-m53-accumulate", ROOT, [],
                    ["C"] * 3, SERVER, AGENT_SETTINGS,
                    server_root=os.environ.get(
                        "FAS_M53_SERVER_ROOT",
                        "E:/Project/FAS-Companion/workspace"),
                    base_kg=kg)

ident = CM.identity_from_env_state({"agent_settings": AGENT_SETTINGS})
cid = CM.collaborator_id(ident)
SNAPS = []


def profile_snapshot(label):
    v = CM.get_collaborator_model(kg, cid) or {}
    s = {"label": label, "sample": (v.get("uncertainty") or {}).get(
        "sample_n", 0),
        "indep": (v.get("uncertainty") or {}).get(
            "independent_verification_count", 0),
        "cap": v.get("capability"), "conf": (v.get("uncertainty") or {})
        .get("confidence"),
        "rel": v.get("reliability"), "behavior": v.get("behavior"),
        "resource": v.get("resource")}
    SNAPS.append(s)
    print(f"[SNAP] {label}: sample={s['sample']} indep={s['indep']} "
          f"conf={s['conf']}", flush=True)
    return s


profile_snapshot("实验前（真实画像：21 unresolved/0 verified）")

for i, task in enumerate(chosen):
    # 幂等保护（§八.9）：已记录的任务不重复执行（不重复消耗 Token）
    if runner.already_done("C", task):
        prev = runner.records["tasks"][f"C:{task.task_key}"]
        print(f"\n=== 任务 {i+1}/3: {task.task_key} 已完成（幂等跳过，"
              f"outcome={prev.get('outcome_kind')}）===", flush=True)
        profile_snapshot(f"任务{i+1}（幂等跳过，不重复消耗）")
        continue
    print(f"\n=== 任务 {i+1}/3: {task.task_key} ===", flush=True)
    ws = os.path.join(ROOT, f"ws_{task.task_key}")
    os.makedirs(ws, exist_ok=True)
    for fn, c in task.files.items():
        with open(os.path.join(ws, fn), "w", encoding="utf-8") as f:
            f.write(c)
    ctx = runner._mk_ctx("C", kg, ws)
    res = TLH.propose_goal(ctx, task.brief, source="haru",
                           expected={"understanding":
                                     f"修复 {task.task_key} 缺陷",
                                     "expected": ["测试全部通过"],
                                     "origin": "haru"})
    tid = (res or {}).get("task_id")
    TLH.handle("批准任务", ctx)
    t0 = time.time()
    decisions, ev_final = runner._drive(ctx, tid, max_idle=20)
    dur = round(time.time() - t0, 1)
    # 宿主独立核验
    hv = runner.host_verify(task, ws)
    idx = _load_index(ctx)
    entry = idx.get(tid) or {}
    est = entry.get("env_state") or {}
    rec_ledger = {}
    try:
        with open(ctx["config"]["taskloop"]["ledger_path"],
                  encoding="utf-8") as f:
            rec_ledger = (json.load(f) or {}).get(tid) or {}
    except Exception:                               # noqa: BLE001
        pass
    # 终态显式字段写回（M5.1 集成同款）
    outcome = (R.V_BUDGET if est.get("budget_stopped")
               else R.V_PASS if hv["result"] == R.V_PASS
               and rec_ledger.get("status") == "completed"
               else hv["result"])
    verified = outcome == R.V_PASS
    resp = ""
    try:
        resp = str(runner and __import__(
            "collab_bridge").AgentServerClient(__import__(
                "collab_bridge").CollabConfig(
                base_url=SERVER, server_root=runner.server_root
            )).final_response(est.get("conversation_id") or "").get(
                "response") or "")
    except Exception:                               # noqa: BLE001
        pass
    # 入图（M5.0/M5.1 机制）
    CM.update_collaborator_model(kg, CM.identity_from_env_state(
        {"agent_settings": AGENT_SETTINGS}), {
        "task_id": tid, "goal": task.brief, "verdict":
        "success" if verified else "unresolved",
        "terminal_cause": "budget_stopped" if est.get("budget_stopped")
        else "unknown",
        "outcome_kind": ("completed" if verified else
                         "budget_stopped" if est.get("budget_stopped")
                         else "unresolved"),
        "agent_claimed": bool(resp.strip()), "ledger_verified":
            rec_ledger.get("status") == "completed",
        "independent_verified": verified,
        "guidance": {"present": bool(est.get("guidance_append"))},
        "resource": {"usage_observable":
                     est.get("usage_info") is not None,
                     "token_total": (est.get("usage_info") or {}).get(
                         "token_total"),
                     "execution_duration": est.get("execution_duration")},
        "evidence_count": 2, "node_ref": None})
    # 实验记录（完整）
    runner.records["tasks"][f"C:{task.task_key}"] = {
        "experiment_id": "exp-m53-accumulate", "group": "C",
        "task_id": tid, "task_key": task.task_key,
        "brief": task.brief, "decisions": decisions,
        "claimed_completion": bool(resp.strip()),
        "ledger_verified": rec_ledger.get("status") == "completed",
        "independent_verified": verified, "verification_result":
            hv["result"], "verification_detail": hv,
        "outcome_kind": outcome, "token_total":
            (est.get("usage_info") or {}).get("token_total"),
        "execution_duration": est.get("execution_duration"),
        "budget_stopped": bool(est.get("budget_stopped")),
        "duration_wallclock": dur, "timestamp": time.time()}
    runner._save()
    profile_snapshot(f"任务{i+1}后（{outcome}）")

runner.records["snapshots"] = SNAPS
runner._save()
print(f"\n=== 积累完成 ===")
print(f"记录: {runner.records_path}")
indep = sum(1 for s in SNAPS[1:] if s["indep"] > SNAPS[0]["indep"])
print(f"新增独立核验成功样本: {indep}")
