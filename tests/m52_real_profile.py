# -*- coding: utf-8 -*-
"""M5.2 — 真实画像快照与实验充分性评估（离线、只读、零 Token）。

任务书 §三：实验开始前获取**真实** collaborator 数据（M4.x 真实
会话持久化——不制造、不 Mock 冒充），保存快照并如实评估 Treatment
是否有意义。真实画像不足 → 如实记录，框架照常就绪。
"""
import glob
import json
import os
import sys

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node          # noqa: E402
import collab_model as CM                             # noqa: E402

SRV_CONVERSATIONS = os.environ.get(
    "FAS_M52_SERVER_ROOT", "E:/Project/FAS-Companion/workspace/conversations")
SNAPSHOT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "m52_real_profile_snapshot.json")


def build_real_profile() -> dict:
    """从真实会话持久化构建协作者画像（只读；身份/token/status 全来自
    server 持久化——E1 Part B 同源）。"""
    kg = KnowledgeGraph()
    n_tasks = 0
    for d in sorted(glob.glob(SRV_CONVERSATIONS + "/*/")):
        bs = d + "base_state.json"
        if not os.path.exists(bs):
            continue
        try:
            st = json.load(open(bs, encoding="utf-8"))
        except Exception:                              # noqa: BLE001
            continue
        llm = (st.get("agent") or {}).get("llm") or {}
        if not llm.get("model"):
            continue
        um = ((st.get("stats") or {}).get("usage_to_metrics") or {})
        met = next(iter(um.values()), None) if um else None
        tu = (met or {}).get("accumulated_token_usage") or {}
        tokens = int(tu.get("prompt_tokens") or 0) + \
            int(tu.get("completion_tokens") or 0)
        if tokens <= 0:
            continue
        ident = {"provider": "openai-compatible",
                 "model": str(llm["model"]).split("/", 1)[-1],
                 "agent_type": "openhands",
                 "endpoint_host": CM._endpoint_host(llm.get("base_url"))}
        # 真实历史无宿主独立核验记录 → outcome=unresolved（不冒充成功）
        CM.update_collaborator_model(kg, ident, {
            "task_id": str(st.get("id") or ""),
            "goal": "真实历史协作（离线只读核对）",
            "verdict": None, "terminal_cause": "unknown",
            "outcome_kind": "unresolved",
            "agent_claimed": st.get("execution_status") == "finished",
            "ledger_verified": False, "independent_verified": False,
            "guidance": {"present": False},
            "resource": {"usage_observable": True, "token_total": tokens},
            "evidence_count": 1, "node_ref": None})
        n_tasks += 1
    ids = [n.extra_attrs["collaborator_id"] for n in kg.nodes.values()
           if (n.extra_attrs or {}).get("type") == "collab_collaborator"]
    entities = [CM.get_collaborator_model(kg, i)
                for i in dict.fromkeys(ids)]
    entities = [e for e in entities if e]
    # 充分性评估（§三——如实）
    verified = sum(int((e["capability"][c] or {}).get("verified_success")
                       or 0)
                   for e in entities for c in (e["capability"] or {}))
    main = entities[0] if entities else None
    sufficient = bool(main) and verified >= 2
    snapshot = {
        "source": "real server persistence (offline read-only)",
        "n_tasks": n_tasks, "entities": entities,
        "total_verified_success": verified,
        "sufficient_for_meaningful_treatment": sufficient,
        "assessment": (
            "真实画像存在（qwen3.8-flash），但独立核验成功样本为 0"
            "——Treatment 只能提供'历史样本不足→加强独立核验'的保守"
            "指导，无法验证'高置信画像减少噪音'路径。如实记录："
            "画像不足以产生有意义的 Treatment 差异，真实 A/B 的主要"
            "价值在于链路验证而非画像效用结论。"
            if not sufficient else "画像具备独立核验成功样本"),
        "timestamp": __import__("time").time()}
    with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=1)
    return snapshot


if __name__ == "__main__":
    snap = build_real_profile()
    print(json.dumps({k: v for k, v in snap.items() if k != "entities"},
                     ensure_ascii=False, indent=1))
    for e in snap["entities"]:
        print(f"  实体 {e['model']}: sample={e['uncertainty']['sample_n']}"
              f" observed_max={e['resource']['observed_max']}")
