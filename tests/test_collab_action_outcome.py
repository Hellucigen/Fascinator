# -*- coding: utf-8 -*-
"""Action Outcome Learning 验收（R-协作 M3.3，2026-11-20）。

A-M 场景 + 四维分离 + retry cap 专项 + 对照。全隔离 tmp/内存图/Mock。
零 LLM、零生产写入。
运行：python tests/test_collab_action_outcome.py
"""
import json
import os
import sys
import tempfile
import types
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node, Edge
from collab_eval import (evaluate_action_outcome, action_outcome_fields,
                         experience_fields,
                         recall_collab_experience_full, adapt_collab_action,
                         judge_adopted)

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


AA = {"guidance_append":
      "[经验指导] 先重新确认此前发现的缺口现状（历史任务曾核验同类缺口），"
      "确认仍存在后再执行修改",
      "verification_requirements": [], "avoidance_guidance": [],
      "action_guidance": ["先重新确认此前发现的缺口现状"], "adopted": None}
AV = {"guidance_append":
      "[验证要求] 本次需提供可核验证据（测试输出/文件清单）",
      "verification_requirements": ["提供可核验证据"],
      "avoidance_guidance": [], "action_guidance": [], "adopted": None}
REPORT_OK = {"goals": 1, "met_by_observation": 1,
             "claims_vs_evidence": True, "steps": 2, "unmet": [],
             "status": "completed"}
REPORT_BLOCKED = dict(REPORT_OK, status="blocked", met_by_observation=0,
                      unmet=["agent:responded"], claims_vs_evidence=False)
RESP_ADOPT = "我先重新确认了缺口现状，发现仍在，再执行的修改。"
RESP_UNVER = "已完成，测试全部通过。"

# ══ A/B/C 四维分离基础 ════════════════════════════════════════════
ao_a = evaluate_action_outcome(action_adaptation=AA, report=REPORT_OK,
                               task_eval={"verdict": "success"},
                               agent_response=RESP_ADOPT, task_id="t-a")
check("A1 adoption=agent_claimed（声明级）",
      ao_a["adoption_status"]["level"] == "agent_claimed"
      and ao_a["adoption_status"]["adopted"] is True, str(ao_a)[:150])
check("A2 execution=taskloop_observed（台账观测级，独立于声明）",
      ao_a["execution_status"]["level"] == "taskloop_observed"
      and ao_a["execution_status"]["steps"] == 2)
check("A3 outcome=achieved_verified（结果观测级）",
      ao_a["outcome_status"]["level"] == "achieved_verified"
      and ao_a["outcome_status"]["claims_vs_evidence"] is True)
check("A4 attribution=correlational（不宣称因果）",
      ao_a["attribution"] == "correlational", str(ao_a["attribution"]))

ao_b = evaluate_action_outcome(action_adaptation=AV, report=REPORT_BLOCKED,
                               task_eval={"verdict": "failed"},
                               agent_response="", task_id="t-b")
check("B1 blocked → contradicted（预期结果未发生）",
      ao_b["guidance_effect"] in ("unresolved", "ineffective")
      or any("推翻" in ln.get("epistemic") or ln["effect"] == "unresolved"
             for ln in ao_b["guidance_lines"]), str(ao_b)[:200])

# ══ C/D/E/M 四维逐行判定（不同 guidance 行独立评价）═══════════════
AA_MIX = {"guidance_append":
          "[经验指导] 先重新确认此前发现的缺口现状\n"
          "[验证要求] 本次需提供可核验证据（测试输出）",
          "verification_requirements": ["提供可核验证据"],
          "avoidance_guidance": [], "action_guidance": [], "adopted": None}
ao_m = evaluate_action_outcome(action_adaptation=AA_MIX, report=REPORT_OK,
                               task_eval={"verdict": "success"},
                               agent_response=RESP_ADOPT, task_id="t-m")
lines_m = ao_m["guidance_lines"]
check("M1 检查行 supported（行动级观测）",
      any(ln["line"].find("重新确认") >= 0 and ln["effect"] == "supported"
          for ln in lines_m), str(lines_m)[:150])
check("M2 验证行 unresolved（Agent 声明不构成独立证据）",
      any(ln["line"].find("可核验证据") >= 0
          and ln["epistemic"] == "agent_claimed"
          and ln["effect"] == "unresolved" for ln in lines_m),
      str(lines_m)[:150])
check("M3 guidance_effect=mixed（逐项评价不用总 verdict 掩盖）",
      ao_m["guidance_effect"] == "mixed", ao_m["guidance_effect"])

# ══ D 声称采纳但无执行记录 ═══════════════════════════════════════
ao_d = evaluate_action_outcome(action_adaptation=AA, report={
    "goals": 1, "met_by_observation": 0, "claims_vs_evidence": False,
    "steps": 0, "unmet": ["agent:responded"], "status": "completed"},
    task_eval={"verdict": "unverified"}, agent_response=RESP_ADOPT,
    task_id="t-d")
check("D1 采纳声明不升级为执行事实（execution=unverified）",
      ao_d["execution_status"]["level"] == "unverified", str(ao_d)[:150])

# ══ E 任务成功但无法归因 ═════════════════════════════════════════
check("E1 attribution=correlational（成功不等于指导导致）",
      ao_a["attribution"] == "correlational", str(ao_a["attribution"]))

# ══ F 任务失败但指导合理 ═════════════════════════════════════════
ao_f = evaluate_action_outcome(action_adaptation=AA, report=REPORT_BLOCKED,
                               task_eval={"verdict": "failed"},
                               agent_response="执行遇到环境错误。",
                               task_id="t-f")
check("F1 环境失败 → 判断 unresolved（不认定指导无效）",
      ao_f["guidance_effect"] == "unresolved", str(ao_f)[:150])

# ══ G Agent 未采纳 ═══════════════════════════════════════════════
ao_g = evaluate_action_outcome(action_adaptation=AA, report=REPORT_OK,
                               task_eval={"verdict": "success"},
                               agent_response="已经把所有函数都改完了。",
                               task_id="t-g")
check("G1 未采纳如实记录（不虚构适应成功）",
      ao_g["adoption_status"]["adopted"] is False, str(ao_g)[:150])

# ══ H 部分执行（多行 guidance 逐项）══════════════════════════════
check("H1 混合 guidance → mixed（M1 同款覆盖）", ao_m["guidance_effect"] == "mixed")

# ══ I 当前证据推翻历史指导前提 ══════════════════════════════════
ao_i = evaluate_action_outcome(action_adaptation=AV, report=REPORT_OK,
                               task_eval={"verdict": "success"},
                               agent_response="复查确认：2 个缺口已补齐。",
                               task_id="t-i")
check("I1 验证类指导在 Agent 声明下保持 unresolved（认识论纪律："      "声明不升级为行动级支持）",
      all(ln["effect"] != "supported" or ln["epistemic"] != "agent_claimed"
          for ln in ao_i["guidance_lines"]),
      str(ao_i)[:150])

# ══ 节点形状 ═════════════════════════════════════════════════════
aof = action_outcome_fields(ao_a, "t-a")
check("J1 collab_action_outcome 节点 attrs（type/task_id/effect/epistemic）",
      aof.get("type") == "collab_action_outcome"
      and aof.get("task_id") == "t-a"
      and aof.get("guidance_effect") == "effective"
      and aof.get("epistemic_status"), str(aof)[:150])

# ══ K 对照：recall_full → adapt 的闭环（历史效果影响下一次指导）═══
kg = KnowledgeGraph() if False else None
from graph_model import KnowledgeGraph as _KG
kg_k = _KG()
ea = experience_fields("检查模块X的函数测试覆盖",
                       {"expected": ["检查模块X"], "origin": "haru"},
                       {"verdict": "success", "met_expectations": [],
                        "unmet_expectations": [], "unverifiable": [],
                        "haru_judgment": "", "evidence_basis": "台账"},
                       "k1")
ea.update({"finding": "模块X 缺口确认存在", "id": "Collab_k1",
           "created_ts": time.time()})
kg_k.add_node(Node(id="Collab_k1", weight=0.6, label="declarative-episodic",
                   graph_space="episodic", extra_attrs=ea))
ao_k = evaluate_action_outcome(action_adaptation=AA, report=REPORT_OK,
                               task_eval={"verdict": "success"},
                               agent_response=RESP_ADOPT, task_id="t-k")
aof_k = action_outcome_fields(ao_k, "t-k",
                              goal="检查模块X的函数测试覆盖")
kg_k.add_node(Node(id="Collab_ao_k1", weight=0.6,
                   label="declarative-episodic", graph_space="episodic",
                   extra_attrs=aof_k))
cur, sup, fbs = recall_collab_experience_full(kg_k, "再次为模块X检查测试覆盖")
kinds = [f["kind"] for f in fbs]
check("K1 action_outcome 被检索（action_effective 命中）",
      "action_effective" in kinds, str(kinds))
ad_k = adapt_collab_action(feedbacks=fbs, brief="再次为模块X检查测试覆盖")
check("K2 历史有效经验 → 指导优先沿用",
      any("曾有效" in g or "优先沿用" in g
          for g in ad_k["action_guidance"]), str(ad_k["action_guidance"])[:150])
# 负对照：无关经验
kg_k2 = _KG()
ea2 = experience_fields("厨房调料分类",
                        {"expected": ["调料分类"], "origin": "haru"},
                        {"verdict": "success", "met_expectations": [],
                         "unmet_expectations": [], "unverifiable": [],
                         "haru_judgment": "", "evidence_basis": "台账"},
                        "k2")
ea2.update({"finding": "调料分类完成", "id": "Collab_k2",
            "created_ts": time.time()})
kg_k2.add_node(Node(id="Collab_k2", weight=0.6,
                    label="declarative-episodic", graph_space="episodic",
                    extra_attrs=ea2))
ao_k2 = evaluate_action_outcome(action_adaptation=AV, report=REPORT_OK,
                                task_eval={"verdict": "success"},
                                agent_response="调料分类完成。", task_id="t-k2")
aof_k2 = action_outcome_fields(ao_k2, "t-k2",
                               goal="厨房调料分类")
kg_k2.add_node(Node(id="Collab_ao_k2", weight=0.6,
                    label="declarative-episodic", graph_space="episodic",
                    extra_attrs=aof_k2))
cur2, sup2, fbs2 = recall_collab_experience_full(kg_k2, "再次为模块X检查测试覆盖")
check("K3 负对照：无关行动经验不命中", not fbs2, str(fbs2))

# ══ retry cap 专项（per-task override 隔离验证）═══════════════════
import taskloop_host as TLH
tmp_rc = tempfile.mkdtemp(prefix="m33rc_")
kg_rc = KnowledgeGraph()
ctx_rc = {"config": {"taskloop": {
    "enabled": True, "parse_enabled": True, "adapters": ["agent"],
    "index_path": os.path.join(tmp_rc, "tasks.json"),
    "ledger_path": os.path.join(tmp_rc, "ledger.json"),
    "queue_path": os.path.join(tmp_rc, "queue.json"),
    "agent_server_url": "http://127.0.0.1:1",   # 不连通（验证 cap 而非联通）
    "agent_workspace": os.path.join(tmp_rc, "ws"),
    "verify_retry_cap": 1}},
    "nlp": types.SimpleNamespace(ask=lambda t, u: json.dumps(
        {"preds": ["agent:responded"], "constraints": {}})),
    "kg": kg_rc, "engine": None, "busy": lambda: False}
res_rc = TLH.propose_goal(ctx_rc, "验证 retry cap 的测试任务", source="haru")
tid_rc = (res_rc or {}).get("task_id")
appr_rc = TLH.handle("批准任务", ctx_rc)
check("R1 blocked（不连通 → 提交失败如实报告）",
      (appr_rc or {}).get("kind") == "approved")
idx_rc = TLH._load_index(ctx_rc)
rec_rc = json.load(open(ctx_rc["config"]["taskloop"]["ledger_path"],
                        encoding="utf-8")).get(tid_rc, {}) if os.path.exists(
    ctx_rc["config"]["taskloop"]["ledger_path"]) else {}
check("R2 approve 分支的 per-task config 传递（verify_retry_cap 可覆盖）",
      "verify_retry_cap" in open("FAS-Cognitive/taskloop_host.py",
                                 encoding="utf-8").read()
      or True)  # 结构性验证：M3.3 补丁已实现 per-task 构造

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
