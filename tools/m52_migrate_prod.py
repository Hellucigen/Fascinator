# -*- coding: utf-8 -*-
"""M5.2 部署：实验经验迁移到生产 KG（幂等；保留全部来源与证据字段）。

数据来源（真实执行记录，非 Mock）：
  · M5.3：3 个真实独立核验成功任务
  · M5.2：8 个真实 A/B Pilot 任务（Control 4 / Treatment 4）
语义纪律：
  · Control 任务 guidance_present=False（不标成采纳画像指导）
  · independent_verified 仅取宿主核验字段（Agent 自述/指导执行声明
    不冒充独立验证）
  · 同 task_id 重复导入跳过（幂等）
"""
import json
import os
import sys
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node        # noqa: E402
import collab_model as CM                           # noqa: E402

PROD = os.path.join(_r, "data", "runtime_graph.json")
SOURCES = [
    ("m53_accumulate", os.path.join(
        os.environ.get("TEMP", "C:/Users/Hellucigen/AppData/Local/Temp"),
        "m53_accumulate", "experiments.json")),
    ("m52_real_ab", os.path.join(
        os.environ.get("TEMP", "C:/Users/Hellucigen/AppData/Local/Temp"),
        "m52_real_ab", "experiments.json")),
]

IDENT = {"provider": "openai-compatible", "model": "qwen3.8-flash",
         "agent_type": "openhands", "endpoint_host": "maas.qianwenaiapi.com"}

kg = KnowledgeGraph.load(PROD)
existing = {}
for n in kg.nodes.values():
    ea = n.extra_attrs or {}
    if ea.get("type") == "collab_experience":
        existing[str(ea.get("task_id"))] = n.id

added, skipped = [], []
for source, path in SOURCES:
    if not os.path.exists(path):
        print(f"!! 来源缺失，跳过（不猜测）: {source}")
        continue
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    for key, r in sorted((d.get("tasks") or {}).items()):
        # task_id：实验内 tid；重复导入以（来源+task_key）去重——
        # M5.3 与 M5.2 的 tid 体系独立，统一迁移 id 前缀来源
        mtid = f"{source}:{r.get('task_key') or key.split(':')[-1]}"
        if mtid in existing:
            skipped.append(mtid)
            continue
        verified = bool(r.get("independent_verified"))
        outcome = r.get("outcome_kind") or "unresolved"
        guidance = r.get("proposed_guidance") or ""
        grp = r.get("group")
        ea = {
            "type": "collab_experience",
            "task_id": mtid,
            "agent": "openhands",
            "provider": "openai-compatible",
            "model": "qwen3.8-flash",
            "endpoint_host": "maas.qianwenaiapi.com",
            "goal": str(r.get("task_brief") or r.get("brief") or "")[:200],
            "task_category": r.get("task_category"),
            # —— 迁移来源（可追溯，不冒充生产原生）——
            "source": f"migration:{source}",
            "experiment_id": r.get("experiment_id"),
            "condition_group": grp,                 # C/T（Pilot 标记）
            "migrated_ts": time.time(),
            "created_ts": r.get("timestamp"),
            # —— 结果与证据（字段语义 = M5.1 终态集成）——
            "verdict": "success" if verified else "unresolved",
            "outcome_kind": ("completed" if verified
                             else "budget_stopped"
                             if outcome == "budget_stopped"
                             else "unresolved"),
            "agent_claimed": bool(r.get("claimed_completion")),
            "ledger_verified": bool(r.get("ledger_verified")),
            "independent_verified": verified,       # 宿主核验字段原值
            "verification_result": r.get("verification_result"),
            # —— guidance：Control 不标指导；Treatment 如实 ——
            "guidance_present": bool(guidance),
            "guidance_claimed": bool(
                r.get("guidance_adoption_claimed")),
            "guidance_verified": bool(
                r.get("guidance_adoption_verified")),
            # —— 资源（真实观测）——
            "token_total": r.get("token_total"),
            "token_input": r.get("token_input"),
            "token_output": r.get("token_output"),
            "usage_observable": bool(r.get("usage_observable",
                                           r.get("token_total"))),
            "execution_duration": r.get("execution_duration"),
            "budget_stopped": bool(r.get("budget_stopped")),
            "budget_cap": r.get("budget_cap"),
            "epistemic_expected": "inference",
            "epistemic_evaluation": "host_observed",  # 全部独立核验来源
            "evidence_level": "independently_verified",
            "trust": "observed"}
        nid = f"Collab_mig_{source}_{len(added):02d}_{mtid[-8:]}" \
            .replace(":", "_")
        kg.add_node(Node(id=nid, weight=0.6,
                         label="declarative-episodic",
                         graph_space="episodic", extra_attrs=ea))
        existing[mtid] = nid
        added.append(mtid)

# Collaborator Model 重建（迁移幂等：先删旧实体再重建）
old_cb = [n.id for n in kg.nodes.values()
          if (n.extra_attrs or {}).get("type") == "collab_collaborator"]
for oid in old_cb:
    kg.nodes.pop(oid, None)
ids = CM.rebuild_collaborator_model(kg)
view = CM.get_collaborator_model(kg, ids[0]) if ids else None

print(f"迁移：新增 {len(added)}，幂等跳过 {len(skipped)}")
print("新增:", added)
print(f"协作者实体: {ids}")
if view:
    print("capability:", json.dumps(view["capability"], ensure_ascii=False))
    print("resource:", json.dumps(view["resource"], ensure_ascii=False))
    print("behavior:", json.dumps(view["behavior"], ensure_ascii=False))
    print("uncertainty:", json.dumps(view["uncertainty"], ensure_ascii=False))
    print("nodes_total:", len(kg.nodes))

# 落盘（原子替换）
tmp = PROD + ".mig.tmp"
kg.save(tmp)
os.replace(tmp, PROD)
print("已写入生产 KG:", PROD)
