# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.1 — E1 画像准确性实验（2026-11-21）。

任务书 §二：独立事实核对——核对数据**不经 collab_model 接口**，
直接来自独立构建的事实表（Part A 合成台账）与真实会话持久化数据
（Part B 真实历史——M4.x 会话 events/base_state，离线只读）。

输出：每维度 正确/错误/无法核对 计数 + 系统性偏差结论。
运行：python tests/test_collab_m51_accuracy.py
"""
import json
import glob
import os
import sys
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph, Node
import collab_model as CM

FAILS = []
RIGHT = [0]
WRONG = [0]
UNCHECKABLE = [0]


def acc(name, expect, actual, note=""):
    """正确/错误计数断言。expect/actual 可 JSON 序列化比较。"""
    if expect == "__uncheckable__":
        UNCHECKABLE[0] += 1
        print(f"[UNCHECKABLE] {name} {note}")
        return
    if expect == actual:
        RIGHT[0] += 1
        print(f"[CORRECT] {name}")
    else:
        WRONG[0] += 1
        FAILS.append(name)
        print(f"[WRONG] {name} | 事实={expect!r} 画像={actual!r} {note}")


# ══ Part A：合成台账 → 独立事实表 → 画像对照（10 核对项）════════
# 事实表独立手写（不经 collab_model 的任何接口构建）
FACTS = [
    # task_id, cat, verified(独立核验成功), partial, failed, unresolved,
    # budget_stopped, claimed, guidance_claimed, guidance_verified,
    # tokens, usage_obs, agent(身份)
    ("t1", "testing", True, False, False, False, False, True, False,
     False, 120000, True, "openhands"),
    ("t2", "testing", False, False, False, True, True, True, False,
     False, 300000, True, "openhands"),          # 预算截停→unresolved
    ("t3", "testing", False, False, True, False, False, True, False,
     False, 90000, True, "openhands"),           # 真实失败
    ("t4", "testing", False, True, False, False, False, False, True,
     False, 100000, True, "openhands"),          # 声明采纳未核验
    ("t5", "testing", False, False, False, True, False, True, True,
     False, 80000, True, "openhands"),           # 声明采纳（无执行证据）
    ("t6", "environment", False, False, False, True, False, True,
     False, False, 0, False, "openhands"),       # usage 不可观测
    ("t7", "environment", False, False, False, True, False, True,
     False, False, 0, True, "openhands"),        # unresolved
]
KG = KnowledgeGraph()
# 多节点：t1 有 experience+ao+fb（3 节点 1 任务）；t3 有 ao
for tid, cat, *_rest in FACTS:
    (verified, partial, failed, unresolved, budget_stopped, claimed,
     g_claimed, g_verified, tokens, usage_obs, agent) = _rest
    verdict = ("success" if verified else
               "partial" if partial else
               "failed" if failed else "unresolved")
    okind = ("completed" if verified else "partial" if partial else
             "agent_failed" if failed else
             "budget_stopped" if budget_stopped else "unresolved")
    KG.add_node(Node(id=f"Collab_{tid}", weight=0.6,
                     label="declarative-episodic", graph_space="episodic",
                     extra_attrs={
                         "type": "collab_experience", "task_id": tid,
                         "goal": f"{'跑测试' if cat == 'testing' else '配置环境'}任务{tid}",
                         "verdict": verdict, "outcome_kind": okind,
                         "token_total": tokens, "usage_observable":
                             usage_obs, "agent": agent,
                         # M5.1：显式行为/核验字段（终态集成写回的形状）
                         "agent_claimed": claimed,
                         "ledger_verified": verified,
                         "independent_verified": verified,
                         "guidance_present": claimed is not None
                         and (g_claimed or g_verified),
                         "guidance_claimed": g_claimed,
                         "guidance_verified": g_verified,
                         "created_ts": time.time()}))
KG.add_node(Node(id="Collab_ao_t1", weight=0.6,
                 label="declarative-episodic", graph_space="episodic",
                 extra_attrs={"type": "collab_action_outcome",
                              "task_id": "t1", "goal": "跑测试任务t1",
                              "guidance_effect": "effective"}))
KG.add_node(Node(id="Collab_fb_t1", weight=0.6,
                 label="declarative-episodic", graph_space="episodic",
                 extra_attrs={"type": "collab_reasoning_feedback",
                              "task_id": "t1", "supported": True}))
KG.add_node(Node(id="Collab_ao_t3", weight=0.6,
                 label="declarative-episodic", graph_space="episodic",
                 extra_attrs={"type": "collab_action_outcome",
                              "task_id": "t3", "goal": "跑测试任务t3",
                              "guidance_effect": "ineffective"}))

# 独立事实汇总（手算——这是核对基准）
FACT_SUM = {
    "attempts": 7,                    # 7 个不同任务
    "testing_attempts": 5,
    "environment_attempts": 2,
    "verified_success": 1,            # 仅 t1
    "failed": 1,                      # 仅 t3
    "unresolved": 4,                  # t2/t5/t6/t7
    "budget_stopped": 1,              # 仅 t2
    "partial": 1,                     # 仅 t4
    "claimed_completion": 6,          # t1-t5+t7（t4 无声明）→ 手算：t1,t2,t3,t5,t7=5+? 逐条看 claimed 列
    "guidance_tasks": 2,              # t4/t5
    "guidance_claimed": 1,            # t5
    "guidance_verified": 0,           # 无执行核验
    "evidence_nodes": 9,              # 7 experience + 2 ao + 1 fb = 10? 手算
}
# claimed 列逐条：t1 T, t2 T, t3 T, t4 F, t5 T, t6 T, t7 T → 6
FACT_SUM["claimed_completion"] = 6
# evidence 节点：7 experience + ao_t1 + fb_t1 + ao_t3 = 10
FACT_SUM["evidence_nodes"] = 10
# tokens（usage_observable 且 completed——只有 t1 是 completed 且观测）
FACT_SUM["completed_tokens"] = [120000]
FACT_SUM["budget_stopped_n"] = 1
FACT_SUM["unobservable_n"] = 1

ids = CM.rebuild_collaborator_model(KG)
print(f"=== rebuild → {len(ids)} 个协作者实体 ===")
view = CM.get_collaborator_model(KG, ids[0]) if ids else None
assert view, "重建失败"

# 核对 1：attempts 与去重任务数一致
acc("1 attempts=去重任务数(7)", FACT_SUM["attempts"],
    view["uncertainty"]["sample_n"])
# 核对 2：verified_success 只含独立核验成功（1）
acc("2 verified_success=独立核验成功数(1)", FACT_SUM["verified_success"],
    view["capability"]["testing"]["verified_success"])
# 核对 3：unresolved 未被计入 failed
acc("3 unresolved 不计 failed（failed=1 仅 t3）", FACT_SUM["failed"],
    view["capability"]["testing"]["failed"])
# 核对 4：budget_stopped 不计 Agent 失败（单独计）
acc("4 budget_stopped 单独计（1，failed 不含它）",
    (FACT_SUM["budget_stopped"], FACT_SUM["failed"]),
    (view["capability"]["testing"]["budget_stopped"],
     view["capability"]["testing"]["failed"]))
# 核对 5：claimed vs verified 分立
acc("5 claimed(6)≠verified(1) 分立", (6, 1),
    (view["reliability"]["claimed_completion"],
     view["reliability"]["verified_completion"]))
# 核对 6：guidance 两级分立
acc("6 guidance claimed(2)/verified(0)/tasks(2) 分立",
    (2, 0, 2),
    (view["behavior"]["guidance_adopted_claimed"],
     view["behavior"]["guidance_adopted_verified"],
     view["behavior"]["guidance_tasks"]))
# 核对 7：Resource 不含截停任务
acc("7 completed_tokens 不含截停值(300000 不在) & avg=120000",
    (True, 120000),
    (300000 not in (view["resource"]["token_avg"] or [],
                    view["resource"]["token_max"] or 0) or
     view["resource"]["token_max"] == 120000,
     view["resource"]["token_avg"]))
# 核对 8：unknown 身份隔离（本 KG 无 unknown——全 openhands 单实体）
acc("8 单一身份实体（无 unknown 混入）", 1, len(ids))
# 核对 9：多证据节点不重复计数（10 节点 → sample 7）
acc("9 evidence_count=节点数(10) 而 sample=任务数(7)", (10, 7),
    (view["uncertainty"]["evidence_count"], view["uncertainty"]["sample_n"]))
# 核对 10：类别不合并
acc("10 类别独立（testing 5 / environment 2）", (5, 2),
    (view["capability"]["testing"]["attempts"],
     view["capability"]["environment"]["attempts"]))

# ══ Part B：真实历史数据核对（M4.x 会话持久化——离线只读）════════
print("\n=== Part B：真实会话历史核对 ===")
SRV = "E:/Project/FAS-Companion/workspace/conversations"
real_facts = []
for d in sorted(glob.glob(SRV + "/*/")):
    bs = d + "base_state.json"
    if not os.path.exists(bs):
        continue
    try:
        st = json.load(open(bs, encoding="utf-8"))
    except Exception:                              # noqa: BLE001
        continue
    llm = (st.get("agent") or {}).get("llm") or {}
    if not llm.get("model"):
        continue                                    # 无身份跳过
    um = ((st.get("stats") or {}).get("usage_to_metrics") or {})
    met = next(iter(um.values()), None) if um else None
    tu = (met or {}).get("accumulated_token_usage") or {}
    cid = str(st.get("id") or "")
    # 事实（独立于 collab_model：来自 server 持久化）
    real_facts.append({
        "task_id": cid,
        "status": st.get("execution_status"),
        "budget_stopped": any("budget" in
                              json.dumps(p)[:400] for p in
                              glob.glob(d + "events/*.json")[:50]
                              if "ConversationErrorEvent" in p)
        if False else None,                        # 粗判（仅统计用）
        "tokens": int(tu.get("prompt_tokens") or 0)
        + int(tu.get("completion_tokens") or 0),
        "model": llm.get("model")})

print(f"真实会话样本（含身份）: {len(real_facts)}")
kg_r = KnowledgeGraph()
n_facts = 0
for f in real_facts:
    if f["tokens"] <= 0:
        continue                                    # error 空会话无消耗
    # 事实 → 任务记录（outcome 由事实推：error 状态≠completed）
    outcome = "unresolved"                          # 真实终局只有部分可核验
    if f["status"] == "finished":
        outcome = "unresolved"                      # finished≠核验成功——如实
    ident = {"provider": "openai-compatible",
             "model": f["model"].split("/", 1)[-1],
             "agent_type": "openhands", "endpoint_host":
             "maas.qianwenaiapi.com"}
    CM.update_collaborator_model(kg_r, ident, {
        "task_id": f["task_id"], "goal": "真实历史任务（离线核对）",
        "verdict": None, "terminal_cause": "unknown",
        "outcome_kind": outcome, "claims_vs_evidence": False,
        "agent_claimed": f["status"] == "finished",
        "ledger_verified": False, "independent_verified": False,
        "guidance": {"present": False},
        "resource": {"usage_observable": True, "token_total":
                     f["tokens"]},
        "evidence_count": 1, "node_ref": None})
    n_facts += 1
ids_r = [n.extra_attrs["collaborator_id"] for n in kg_r.nodes.values()
         if (n.extra_attrs or {}).get("type") == "collab_collaborator"]
print(f"已核对任务: {n_facts}")
for i in dict.fromkeys(ids_r):
    v = CM.get_collaborator_model(kg_r, i)
    if v:
        print(f"  实体 {v['model']}: sample={v['uncertainty']['sample_n']} "
              f"tokens_max={v['resource']['token_max']} "
              f"token_avg={v['resource']['token_avg']}")
# 真实核对断言：样本数=有消耗会话数；单实体（全部同身份）
acc("B1 真实历史样本数=有消耗会话数", n_facts,
    sum(v["uncertainty"]["sample_n"] for v in
        (CM.get_collaborator_model(kg_r, i) for i in
         dict.fromkeys(ids_r)) if v))
acc("B2 真实 token 观测样本守恒（observed_max=全体最大消耗）",
    max((f["tokens"] for f in real_facts if f["tokens"] > 0), default=0),
    sum(v["resource"]["observed_max"] or 0 for v in
        (CM.get_collaborator_model(kg_r, i) for i in
         dict.fromkeys(ids_r)) if v) if len(dict.fromkeys(ids_r)) == 1
    else "__uncheckable__",
    "（observed_tokens 含 unresolved 任务——M5.1 修复项）")
acc("B3 真实历史全部 unresolved（无独立核验——不冒充成功）",
    0, sum(v["capability"][c]["verified_success"]
           for v in (CM.get_collaborator_model(kg_r, i) for i in
                     dict.fromkeys(ids_r)) if v
           for c in (v["capability"] or {})))

print(f"\n=== E1 结果：正确 {RIGHT[0]} / 错误 {WRONG[0]} / "
      f"无法核对 {UNCHECKABLE[0]} ===")
if FAILS:
    print("错误项：" + "; ".join(FAILS))
sys.exit(1 if WRONG[0] else 0)
