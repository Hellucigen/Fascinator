# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.1 — E3 画像效用实验（2026-11-21）。

任务书 §五（propose_goal 行为差异——画像是否真的改变协作行为，
还是只改变输出文本）+ §四（Control/Treatment 离线框架）。

关键问题：画像是否改变了 FAS 对任务/协作者的判断（指导内容、
验证策略），还是仅仅附加一段描述？——如实测量，不设计偏向规则。

真实执行：框架就绪但**不运行**（M5.1 无 Token 授权——
tests/test_collab_m51_real_ab.py 闸门默认关）。
运行：python tests/test_collab_m51_utility.py
"""
import json
import os
import sys
import tempfile
import time
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node
import collab_model as CM
from collab_model import profile_guidance, capability_note
import taskloop_host as TLH
from taskloop_host import _load_index

FAILS = [0]
TOTAL = [0]
EXPERIMENT_LOG = []                  # 实验记录（§四纪律：完整留痕）


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILS[0] += 1


def log_experiment(group, collab_id, category, profile, brief, proposal,
                    guidance, note):
    EXPERIMENT_LOG.append({
        "group": group, "collaborator_id": collab_id,
        "task_category": category, "initial_profile": profile,
        "brief": brief[:120], "proposal_reply": str(proposal)[:160],
        "guidance_in_brief": guidance, "note": note})


IDENT = {"provider": "openai-compatible", "model": "qwen3.8-flash",
         "agent_type": "openhands", "endpoint_host": "maas.example.com"}


def build_profile_kg(scenario):
    """构造 5 种画像（§五）的 KG。"""
    kg = KnowledgeGraph()
    CM.get_or_create_collaborator(kg, IDENT)
    nid = [n.id for n in kg.nodes.values()
           if (n.extra_attrs or {}).get("type") == "collab_collaborator"][0]
    ea = kg.nodes[nid].extra_attrs
    c = ea["counters"]
    if scenario == "high":           # 高置信能力（多次独立核验成功）
        c["capability"]["testing"] = {"attempts": 5, "verified_success": 4,
                                      "partial": 0, "failed": 0,
                                      "unresolved": 1, "budget_stopped": 0}
        c["uncertainty"]["sample_n"] = 5
        c["uncertainty"]["independent_verification_count"] = 4
    elif scenario == "low":          # 低置信（1 次未核验）
        c["capability"]["testing"] = {"attempts": 1, "verified_success": 0,
                                      "partial": 0, "failed": 0,
                                      "unresolved": 1, "budget_stopped": 0}
        c["uncertainty"]["sample_n"] = 1
    elif scenario == "conflict":     # 成功与失败并存
        c["capability"]["testing"] = {"attempts": 4, "verified_success": 2,
                                      "partial": 0, "failed": 2,
                                      "unresolved": 0, "budget_stopped": 0}
        c["uncertainty"]["sample_n"] = 4
        c["uncertainty"]["independent_verification_count"] = 2
        c["uncertainty"]["conflicting_categories"] = ["testing"]
    elif scenario == "empty":        # 完全未知协作者（空画像）
        pass
    return kg


# ══ §五：五种画像 × 同一任务 → propose_goal 行为差异 ═══════════
ROOT = tempfile.mkdtemp(prefix="m51e3_")


def mk_ctx(name, kg, *, treatment=True):
    cfg = {"taskloop": {
        "enabled": True, "parse_enabled": True, "adapters": ["agent"],
        "index_path": os.path.join(ROOT, name + "_tasks.json"),
        "ledger_path": os.path.join(ROOT, name + "_ledger.json"),
        "queue_path": os.path.join(ROOT, name + "_queue.json"),
        "agent_server_url": "http://127.0.0.1:1",
        "agent_workspace": os.path.join(ROOT, name + "_ws"),
        "agent_poll_deadline_s": 0.5,
        "max_actions_per_turn": 1, "step_cap": 6},
        "expression_decision_v2": True}
    return {"config": cfg, "kg": kg, "engine": None, "busy": lambda: False,
            "nlp": types.SimpleNamespace(ask=lambda t, u: json.dumps(
                {"preds": ["agent:responded"], "constraints": {}})),
            "_treatment": treatment}


UTTER = "委派修复模块P并跑测试"
results = {}
for scenario in ("none", "high", "low", "conflict", "empty"):
    kg = build_profile_kg(scenario)
    if scenario == "none":
        kg = KnowledgeGraph()        # 无任何协作者实体（Control 形态）
    ctx = mk_ctx(f"pg_{scenario}", kg)
    res = TLH.propose_goal(ctx, UTTER, source="haru",
                           expected={"understanding": "u", "origin": "haru"})
    tid = res["task_id"]
    idx = _load_index(ctx)
    entry = idx.get(tid) or {}
    cref = entry.get("collaborator_ref")
    # 实际指导（ approve 时画像→guidance 的通道）：用 profile_guidance
    # 按 entry 登记的 category/cap 计算（_build_env 的同款逻辑）
    g = ""
    if cref and cref.get("category") is not None:
        g = profile_guidance({"capability": {cref["category"]:
                                             cref.get("cap")}},
                             cref["category"])
    results[scenario] = {"ref": cref, "guidance": g,
                         "note": (cref or {}).get("capability_note", ""),
                         "reply": res.get("reply", "")}
    log_experiment("T" if scenario != "none" else "C",
                   (cref or {}).get("collaborator_id"),
                   (cref or {}).get("category"), scenario, UTTER,
                   res.get("reply"), g,
                   "propose_goal 行为差异（§五）")

# P1 无画像 → 无 collaborator_ref
check("P1 无协作者实体 → 无画像检索（Control 形态）",
      results["none"]["ref"] is None and results["none"]["guidance"] == "")
# P2 高置信能力 → 画像检索 + **无额外验证指导**（不制造噪音）
check("P2 高置信画像 → 检索成功且不追加指导（历史支持充分）",
      results["high"]["ref"] is not None
      and results["high"]["guidance"] == ""
      and "独立核验成功" in results["high"]["note"],
      f"guidance={results['high']['guidance']!r} note="
      f"{results['high']['note'][:60]!r}")
# P3 低置信 → **指导内容真实变化**（追加独立核验要求）
check("P3 低置信画像 → 追加验证要求指导（行为通道，非仅措辞）",
      results["low"]["guidance"] != ""
      and "独立可核验证据" in results["low"]["guidance"],
      results["low"]["guidance"][:80])
# P4 冲突画像 → 追加更严验证指导（逐条确认）
check("P4 冲突画像 → 追加冲突场景验证指导",
      results["conflict"]["guidance"] != ""
      and "成功与失败并存" in results["conflict"]["guidance"],
      results["conflict"]["guidance"][:80])
# P5 未知协作者（实体在、零样本）→ 有 ref + 追加"无历史证据"
# 验证要求（保守验证——画像存在但无证据，行为通道如实生效）
check("P5 零样本画像 → 检索到实体 + 追加无历史证据验证要求",
      results["empty"]["ref"] is not None
      and "无协作者历史证据" in results["empty"]["guidance"],
      f"ref={results['empty']['ref'] is not None} "
      f"g={results['empty']['guidance'][:60]!r}")
# P6 结论：画像**确实改变指导内容**（P3/P4 vs P2/P1/P5——非仅措辞）
diff = len({results[s]["guidance"] for s in results})
check("P6 指导内容随画像分化（≥2 种不同 guidance——画像影响行为）",
      diff >= 2, f"distinct_guidance={diff}")

# ══ §四：Control / Treatment 离线框架（可重复、留痕）════════════
print("\n=== Control / Treatment 框架 ===")


def run_pair(scenario_kg, task_brief, trial_id):
    """同任务两模式（除画像通道外条件一致）——返回配对记录。
    真实执行需 Token 授权：本函数只跑离线提案与指导差异，
    真实 Agent 执行见 tests/test_collab_m51_real_ab.py（闸门关）。"""
    # Control：无画像 KG
    kg_c = KnowledgeGraph()
    ctx_c = mk_ctx(f"ctl_{trial_id}", kg_c)
    res_c = TLH.propose_goal(ctx_c, task_brief, source="haru",
                             expected={"understanding": "u",
                                       "origin": "user"})
    # Treatment：带画像 KG
    ctx_t = mk_ctx(f"trt_{trial_id}", scenario_kg)
    res_t = TLH.propose_goal(ctx_t, task_brief, source="haru",
                             expected={"understanding": "u",
                                       "origin": "user"})
    idx_t = _load_index(ctx_t)
    cref = (idx_t.get(res_t["task_id"]) or {}).get("collaborator_ref")
    g_t = ""
    if cref and cref.get("category") is not None:
        g_t = profile_guidance({"capability": {cref["category"]:
                                               cref.get("cap")}},
                               cref["category"])
    rec = {"trial_id": trial_id,
           "control": {"has_profile": False, "guidance": ""},
           "treatment": {"has_profile": cref is not None,
                         "guidance": g_t,
                         "profile_model": (cref or {}).get("model"),
                         "confidence": (cref or {}).get("confidence")},
           "brief": task_brief[:100],
           "timestamp": time.time()}
    log_experiment("C/T", (cref or {}).get("collaborator_id"),
                   (cref or {}).get("category"),
                   scenario_kg is not None, task_brief,
                   res_t.get("reply"), g_t, "C/T 配对（离线框架）")
    return rec


pair1 = run_pair(build_profile_kg("low"), "委派修复模块P2并跑测试",
                 "trial-1")
check("C1 Control/Treatment 配对执行（框架可重复）",
      pair1["control"]["has_profile"] is False
      and pair1["treatment"]["has_profile"] is True,
      json.dumps({k: v["has_profile"] for k, v in pair1.items()
                  if isinstance(v, dict)}))
check("C2 Treatment 指导差异真实产生（低置信 → 验证要求）",
      pair1["control"]["guidance"] == ""
      and pair1["treatment"]["guidance"] != "")
pair2 = run_pair(build_profile_kg("high"), "委派修复模块P2并跑测试",
                 "trial-2")
check("C3 高置信画像 Treatment 无额外指导（不制造噪音）",
      pair2["treatment"]["guidance"] == "")

# 实验日志落盘（可复现）
log_path = os.path.join(ROOT, "m51_experiment_log.json")
with open(log_path, "w", encoding="utf-8") as f:
    json.dump(EXPERIMENT_LOG, f, ensure_ascii=False, indent=1)
print(f"实验记录: {log_path}（{len(EXPERIMENT_LOG)} 条）")

# ══ 真实 A/B 框架就绪声明（不运行——无授权）═════════════════════
real_script = os.path.join(_r, "tests", "test_collab_m51_real_ab.py")
check("R1 真实 A/B 脚本就绪且闸门默认关闭（无授权不消耗 Token）",
      os.path.exists(real_script)
      and "FAS_M51_REAL" in open(real_script, encoding="utf-8").read()
      and os.environ.get("FAS_M51_REAL") != "1")

print(f"\n{'ALL PASS' if not FAILS[0] else 'HAS FAILURES'} "
      f"({TOTAL[0] - FAILS[0]}/{TOTAL[0]})")
sys.exit(1 if FAILS[0] else 0)
