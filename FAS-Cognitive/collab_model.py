# -*- coding: utf-8 -*-
"""collab_model — 协作者认知模型（R-协作 M5.0，2026-11-21）。

让 FAS 对外部协作者形成**基于真实经历、保留证据来源、持续修正**的
内部认识。不是排行榜，不是静态评分——五维认知分别保留、独立置信度、
随终态回调幂等更新。

设计约束（任务书 §一/§十）：
  · 复用 FAS KG——协作者实体是 KG 节点（semantic 空间：对协作者的
    认识是脱离单次任务的持续事实），不建平行数据库
  · 零 LLM——全部规则统计
  · 身份连续性：provider+model+agent_type+endpoint(host) 稳定派生
    collaborator_id；不含 API key/敏感参数
  · 证据等级严格分层：Agent 声明（agent_claimed）≠ 台账观测
    （taskloop_observed）≠ 宿主独立核验（independently_verified）
    ——只有后者是强能力证据
  · unresolved ≠ failed；budget_stopped ≠ Agent 失败（M4.2-M4.4 语义）
  · 幂等：同 task_id 重复回调不重复计数
  · 冲突保留：新证据与旧认识冲突 → 两者并存 + conflicting 标注
"""
from __future__ import annotations

import hashlib
import time
import urllib.parse

from graph_model import Node, Edge

# ── 身份识别 ────────────────────────────────────────────────────────


def _endpoint_host(base_url) -> str:
    """endpoint 只保留 host（不含 path/query/key——敏感信息不入图）。"""
    try:
        h = urllib.parse.urlparse(str(base_url or "")).netloc
        return h or "unknown"
    except Exception:                              # noqa: BLE001
        return "unknown"


def identity_key(provider: str, model: str, agent_type: str,
                 endpoint_host: str) -> str:
    """稳定身份键（可检索、可跨进程一致）。缺省成分记 unknown——
    不同 model 不合并；provider+model 相同而 agent_type 不同也不合并。"""
    raw = "|".join(str(x or "unknown").strip().lower() for x in
                   (provider, model, agent_type, endpoint_host))
    return "cb_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def identity_from_env_state(env_state: dict, agent_type: str = None) -> dict:
    """从任务 env_state 提取协作者身份（无敏感信息）。
    历史记录缺身份 → unknown（不猜测）。"""
    st = env_state or {}
    aset = st.get("agent_settings") or {}
    llm = aset.get("llm") or {}
    model = str(llm.get("model") or "") or None
    base = llm.get("base_url") or ""
    # provider：openai/ 前缀 + 自定义 base_url = openai-compatible；
    # 无 model → unknown
    if not model:
        provider = None
    elif str(model).lower().startswith("openai/") and base:
        provider = "openai-compatible"
    elif "/" in str(model):
        provider = str(model).split("/", 1)[0]
    else:
        provider = "unknown"
    bare_model = str(model).split("/", 1)[1] if model and "/" in \
        str(model) else model
    return {"provider": provider or "unknown",
            "model": bare_model or "unknown",
            "agent_type": str(agent_type or st.get("agent")
                              or "openhands"),
            "endpoint_host": _endpoint_host(base) if base else "unknown"}


def collaborator_id(identity: dict) -> str:
    return identity_key(identity.get("provider"),
                        identity.get("model"),
                        identity.get("agent_type"),
                        identity.get("endpoint_host"))


# ── 任务分类（零 LLM 词面规则——capability 按类统计用）─────────────
_CATEGORY_RULES = [
    # environment 前置（M5.2 实锤：配置/环境类任务的核验命令也含
    # "test_"，testing 词面会抢占——按任务语义优先归类）
    (("配置", "环境", "config", "env", "安装", "部署"), "environment"),
    (("测试", "test", "跑测"), "testing"),
    (("修复", "fix", "缺陷", "bug"), "code_fix"),
    (("文档", "doc", "报告", "总结"), "docs"),
    (("数据", "统计", "分析"), "data"),
]


def task_category(goal: str) -> str:
    g = str(goal or "").lower()
    for kws, cat in _CATEGORY_RULES:
        if any(k in g for k in kws):
            return cat
    return "general"


# ── 五维 counters（全部可从原始证据重算——rebuild 依据）────────────
def _new_counters():
    return {
        # Behavior：指导采纳分声明级与执行级（Agent 声称≠实际执行）
        "behavior": {"guidance_adopted_claimed": 0,
                     "guidance_adopted_verified": 0,
                     "guidance_ignored": 0,
                     "guidance_partial": 0,
                     "guidance_tasks": 0},
        # Capability：按任务类别；verified_success 只计宿主独立核验
        "capability": {},           # cat -> {attempts, verified_success,
        #                            partial, failed, unresolved,
        #                            budget_stopped}
        # Reliability：声称 vs 核验
        "reliability": {"claimed_completion": 0, "verified_completion": 0,
                        "claim_evidence_gap": 0, "unresolved": 0},
        # Resource：区分正常消耗与截停消耗（截停值≠任务真实需求）
        "resource": {"completed_tokens": [], "completed_durations": [],
                     "budget_stopped_n": 0, "unobservable_n": 0,
                     "completed_n": 0},
        # Uncertainty：样本与证据计数（置信度由此派生，非人为赋值）
        "uncertainty": {"sample_n": 0, "evidence_count": 0,
                        "independent_verification_count": 0,
                        "conflicting_categories": [],
                        "first_updated": None, "last_updated": None},
    }


def _bump(d, *keys):
    cur = d
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    cur[keys[-1]] = cur.get(keys[-1], 0) + 1


def _confidence(sample_n: int, indep_n: int) -> str:
    """置信度来自样本量与独立核验质量（非人为赋值）。"""
    if sample_n <= 0:
        return "no_data"
    if indep_n >= 3 and sample_n >= 5:
        return "high"
    if indep_n >= 1 and sample_n >= 3:
        return "medium"
    if sample_n >= 2:
        return "low"
    return "very_low"


def _merge_counters(dst: dict, src: dict) -> dict:
    """重建用：把节点上旧 counters 丢弃、以重算结果为准。"""
    return src


# ── 实体：创建/查询 ────────────────────────────────────────────────


def get_or_create_collaborator(kg, identity: dict, *, now=None):
    """按身份键幂等取/建协作者实体。返回 (node_id, created_bool)。"""
    cid = collaborator_id(identity)
    now = float(now or time.time())
    for n in kg.nodes.values():
        if (n.extra_attrs or {}).get("type") == "collab_collaborator" \
                and (n.extra_attrs or {}).get("collaborator_id") == cid:
            n.extra_attrs["last_seen"] = now
            return n.id, False
    ident = {k: str(identity.get(k) or "unknown")
             for k in ("provider", "model", "agent_type", "endpoint_host")}
    nid = f"Collaborator_{cid}"
    kg.add_node(Node(
        id=nid, weight=0.6, label="declarative-semantic",
        graph_space="semantic",
        extra_attrs={
            "type": "collab_collaborator",
            "collaborator_id": cid,
            "provider": ident["provider"], "model": ident["model"],
            "agent_type": ident["agent_type"],
            "endpoint_host": ident["endpoint_host"],
            "first_seen": now, "last_seen": now,
            "counters": _new_counters(),
            "processed_tasks": [],          # 幂等：已计入的任务 id
            "epistemic_status": "observed",
            "trust": "observed"}))
    return nid, True


def get_collaborator_model(kg, collaborator_id_: str):
    """按身份查询完整画像（counters + 派生视图）。无 → None。"""
    for n in kg.nodes.values():
        ea = n.extra_attrs or {}
        if ea.get("type") == "collab_collaborator" \
                and ea.get("collaborator_id") == collaborator_id_:
            return _view(ea)
    return None


def find_collaborator_by_identity(kg, identity: dict):
    nid, _ = get_or_create_collaborator(kg, identity)
    return nid


def _view(ea: dict) -> dict:
    """画像派生视图（含五维 + 置信度 + unknown 标注）。"""
    c = ea.get("counters") or _new_counters()
    un = c.get("uncertainty") or {}
    caps = c.get("capability") or {}
    cap_view = {}
    for cat, st in caps.items():
        indep = int(st.get("verified_success") or 0)
        cap_view[cat] = {
            **st,
            "confidence": _confidence(int(st.get("attempts") or 0), indep),
            "unknown": int(st.get("attempts") or 0) < 2
            or indep == 0 and int(st.get("unresolved") or 0) > 0}
    un_conf = _confidence(int(un.get("sample_n") or 0),
                          int(un.get("independent_verification_count")
                              or 0))
    return {"collaborator_id": ea.get("collaborator_id"),
            "provider": ea.get("provider"), "model": ea.get("model"),
            "agent_type": ea.get("agent_type"),
            "endpoint_host": ea.get("endpoint_host"),
            "first_seen": ea.get("first_seen"),
            "last_seen": ea.get("last_seen"),
            "behavior": c.get("behavior"),
            "capability": cap_view,
            "reliability": c.get("reliability"),
            "resource": _resource_view(c.get("resource") or {}),
            "uncertainty": {**un, "confidence": un_conf},
            "processed_tasks": list(ea.get("processed_tasks") or [])}


def _resource_view(r: dict) -> dict:
    toks = sorted(r.get("completed_tokens") or [])
    durs = sorted(r.get("completed_durations") or [])
    obs = sorted(r.get("observed_tokens") or [])
    return {"completed_n": int(r.get("completed_n") or 0),
            "token_avg": int(sum(toks) / len(toks)) if toks else None,
            "token_max": max(toks) if toks else None,
            # M5.1：全部观测消耗（含 unresolved——真实历史多为
            # unresolved，资源画像需要全体消耗样本）
            "observed_avg": int(sum(obs) / len(obs)) if obs else None,
            "observed_max": max(obs) if obs else None,
            "duration_avg_s": round(sum(durs) / len(durs), 1) if durs
            else None,
            "budget_stopped_n": int(r.get("budget_stopped_n") or 0),
            "unobservable_n": int(r.get("unobservable_n") or 0)}


# ── 更新（幂等）───────────────────────────────────────────────────


def update_collaborator_model(kg, identity: dict, task: dict) -> str:
    """终态回调 → 幂等更新协作者五维。

    task: {task_id, goal, verdict, terminal_cause, outcome_kind,
           claims_vs_evidence, agent_claimed, ledger_verified,
           independent_verified, guidance:{claimed, verified, ignored,
           partial, present}, resource:{token_total, token_input,
           token_output, execution_duration, usage_observable,
           budget_stopped}, evidence_count, node_ref}
    同 task_id 重复回调 → 不重复计数（返回既有 nid）。
    """
    nid, created = get_or_create_collaborator(kg, identity)
    node = kg.nodes.get(nid)
    ea = node.extra_attrs
    tid = str(task.get("task_id") or "")
    if not tid or tid in (ea.get("processed_tasks") or []):
        return nid                                  # 幂等
    c = ea.setdefault("counters", _new_counters())
    un = c["uncertainty"]
    un["sample_n"] = int(un.get("sample_n") or 0) + 1
    un["evidence_count"] = int(un.get("evidence_count") or 0) + \
        int(task.get("evidence_count") or 0)
    if task.get("independent_verified"):
        un["independent_verification_count"] = \
            int(un.get("independent_verification_count") or 0) + 1
    now = time.time()
    un["last_updated"] = now
    if not un.get("first_updated"):
        un["first_updated"] = now

    # Capability（按任务类别；强证据只认独立核验）
    cat = task_category(task.get("goal"))
    cap = c["capability"].setdefault(cat, {
        "attempts": 0, "verified_success": 0, "partial": 0, "failed": 0,
        "unresolved": 0, "budget_stopped": 0})
    cap["attempts"] = int(cap.get("attempts") or 0) + 1
    outcome = str(task.get("outcome_kind") or "unresolved")
    if task.get("independent_verified") and outcome == "completed":
        cap["verified_success"] = int(cap.get("verified_success") or 0) + 1
    elif outcome == "partial":
        cap["partial"] = int(cap.get("partial") or 0) + 1
    elif outcome == "agent_failed":
        cap["failed"] = int(cap.get("failed") or 0) + 1
    elif outcome == "budget_stopped":
        cap["budget_stopped"] = int(cap.get("budget_stopped") or 0) + 1
    else:                                           # unresolved（≠failed）
        cap["unresolved"] = int(cap.get("unresolved") or 0) + 1
    # 冲突保留：同一类别既有独立核验成功又有失败 → 标注，不删除
    if cap.get("verified_success") and (cap.get("failed") or
                                        cap.get("unresolved")):
        conf = un.setdefault("conflicting_categories", [])
        if cat not in conf:
            conf.append(cat)

    # Behavior（声明级与执行级分离）
    g = task.get("guidance") or {}
    if g.get("present"):
        bh = c["behavior"]
        bh["guidance_tasks"] = int(bh.get("guidance_tasks") or 0) + 1
        if g.get("verified"):
            bh["guidance_adopted_verified"] = \
                int(bh.get("guidance_adopted_verified") or 0) + 1
        elif g.get("claimed"):
            bh["guidance_adopted_claimed"] = \
                int(bh.get("guidance_adopted_claimed") or 0) + 1
        elif g.get("partial"):
            bh["guidance_partial"] = int(bh.get("guidance_partial") or 0) + 1
        else:
            bh["guidance_ignored"] = int(bh.get("guidance_ignored") or 0) + 1

    # Reliability（声称 vs 核验；unresolved 不算 failed）
    rel = c["reliability"]
    if task.get("agent_claimed"):
        rel["claimed_completion"] = int(rel.get("claimed_completion")
                                        or 0) + 1
    if task.get("ledger_verified"):
        rel["verified_completion"] = int(rel.get("verified_completion")
                                         or 0) + 1
    if task.get("agent_claimed") and not task.get("ledger_verified"):
        rel["claim_evidence_gap"] = int(rel.get("claim_evidence_gap")
                                        or 0) + 1
    if outcome == "unresolved":
        rel["unresolved"] = int(rel.get("unresolved") or 0) + 1

    # Resource（截停消耗单独记，不当任务真实需求；
    # M5.1：observed_tokens=全部观测消耗（不分 outcome）——真实历史
    # 多为 unresolved，资源画像不能只统计 completed 而丢掉真实消耗）
    res = task.get("resource") or {}
    rr = c["resource"]
    if res.get("usage_observable") is False:
        rr["unobservable_n"] = int(rr.get("unobservable_n") or 0) + 1
    if res.get("usage_observable") and res.get("token_total"):
        rr["observed_tokens"] = (rr.get("observed_tokens") or [])[-49:] \
            + [int(res["token_total"])]
    if outcome == "budget_stopped":
        rr["budget_stopped_n"] = int(rr.get("budget_stopped_n") or 0) + 1
    elif outcome == "completed" and res.get("usage_observable") \
            and res.get("token_total"):
        rr["completed_n"] = int(rr.get("completed_n") or 0) + 1
        rr["completed_tokens"] = (rr.get("completed_tokens") or [])[-19:] \
            + [int(res["token_total"])]
        if res.get("execution_duration"):
            rr["completed_durations"] = \
                (rr.get("completed_durations") or [])[-19:] \
                + [float(res["execution_duration"])]

    ea["processed_tasks"] = (ea.get("processed_tasks") or [])[-99:] + [tid]
    ea["last_seen"] = now
    # 关联边：协作者 —[协作于]→ 任务经验（保留原始历史可追溯）
    ref = task.get("node_ref")
    if ref and ref in kg.nodes:
        kg.add_edge(Edge(src=nid, dst=ref, relation="协作于", weight=0.5))
    return nid


# ── 历史重建（幂等可重复）──────────────────────────────────────────


def rebuild_collaborator_model(kg) -> list:
    """从 KG 已有协作经验重建全部画像（可重复运行——先清统计再重算，
    不产生重复实体；经验节点与身份信息保持原样，不静默改写）。

    身份来源：经验节点自身字段（provider/model 若 M5.0 起有记录），
    无则 agent 字段推 agent_type、provider/model 归 unknown——不猜测。
    返回 [collaborator_id,...]。"""
    # 收集任务级记录（同一 task_id 的多节点只算一次——§四.4/5）
    tasks = {}
    for n in kg.nodes.values():
        ea = n.extra_attrs or {}
        t = ea.get("type")
        tid = str(ea.get("task_id") or "")
        if t == "collab_experience":
            rec = tasks.setdefault(tid, {
                "task_id": tid, "goal": ea.get("goal"),
                "verdict": ea.get("verdict"),
                "identity": {
                    "provider": ea.get("provider") or "unknown",
                    "model": ea.get("model") or "unknown",
                    "agent_type": ea.get("agent") or "openhands",
                    "endpoint_host": ea.get("endpoint_host") or "unknown"},
                "evidence_count": 1, "node_ref": n.id,
                "resource": {
                    "usage_observable": ea.get("usage_observable", True),
                    "token_total": ea.get("token_total")
                    or ea.get("agent_tokens"),
                    "execution_duration": ea.get("execution_duration")},
                "outcome_kind": ea.get("outcome_kind"),
                # M5.1：显式行为/核验字段（终态集成写回）——缺失=None
                # （rebuild 保守跳过该维度计数，不用猜测值充数）
                "_claimed_field": ea.get("agent_claimed"),
                "_ledger_field": ea.get("ledger_verified"),
                "_indep_field": ea.get("independent_verified"),
                "_guidance_field": (
                    {"present": bool(ea.get("guidance_present")),
                     "claimed": bool(ea.get("guidance_claimed")),
                     "verified": bool(ea.get("guidance_verified"))}
                    if ea.get("guidance_present") is not None else None),
                "agent_claimed": False, "ledger_verified": False,
                "independent_verified": False, "guidance": {}})
        elif t in ("collab_action_outcome", "collab_reasoning_feedback"):
            rec = tasks.setdefault(tid, {
                "task_id": tid, "goal": ea.get("goal"),
                "verdict": None, "identity": None, "evidence_count": 0,
                "node_ref": None, "resource": {}, "outcome_kind": None,
                "agent_claimed": False, "ledger_verified": False,
                "independent_verified": False, "guidance": {}})
            rec["evidence_count"] += 1
            if t == "collab_action_outcome":
                if not rec.get("outcome_kind"):
                    rec["outcome_kind"] = ea.get("guidance_effect")
                if not rec.get("identity"):
                    rec["identity"] = {
                        "provider": ea.get("provider") or "unknown",
                        "model": ea.get("model") or "unknown",
                        "agent_type": ea.get("agent") or "openhands",
                        "endpoint_host": ea.get("endpoint_host")
                        or "unknown"}
    # 身份兜底：纯 ao/feedback 记录（无 experience 主记录）→ unknown
    for rec in tasks.values():
        if not rec.get("identity"):
            rec["identity"] = {"provider": "unknown", "model": "unknown",
                               "agent_type": "openhands",
                               "endpoint_host": "unknown"}

    # 清理旧统计（重建语义），重建不重复建实体
    ids = []
    for tid, rec in tasks.items():
        if not rec.get("identity"):
            continue
        # M5.1 实锤：agent_claimed/guidance 从 verdict 推导不可靠
        # （历史节点无显式字段）——显式字段优先，缺失维度保守跳过
        # 计数（update 收 None → claimed 不计数），不用猜测值充数。
        verdict = rec.get("verdict")
        outcome = rec.get("outcome_kind")
        rec.setdefault("evidence_count", 0)
        _cf = rec.pop("_claimed_field", None)
        _lf = rec.pop("_ledger_field", None)
        _ifield = rec.pop("_indep_field", None)
        _gf = rec.pop("_guidance_field", None)
        if _cf is not None:
            rec["agent_claimed"] = _cf
            rec["ledger_verified"] = _lf
            rec["independent_verified"] = _ifield
            rec["guidance"] = _gf or {"present": False}
        else:
            rec["agent_claimed"] = None          # 未知（不计数）
            rec["ledger_verified"] = False
            rec["independent_verified"] = False
            rec["guidance"] = {"present": False}
        if not rec.get("resource", {}).get("token_total"):
            rec["resource"].setdefault("usage_observable",
                                       bool(rec["resource"].get(
                                           "token_total")))
        nid = update_collaborator_model(kg, rec["identity"], rec)
        if nid not in ids:
            ids.append(nid)
    return [kg.nodes[i].extra_attrs.get("collaborator_id") for i in ids
            if i in kg.nodes]


# ── 主题检索（propose_goal 集成用）────────────────────────────────


def recall_collaborator(kg, text: str, *, top: int = 1) -> list:
    """按任务主题检索协作者画像参考（相似任务类别的历史表现）。
    返回 [{**view, matched_categories, note}]——低置信度如实标注。"""
    task_category = globals().get('task_category')
    from collab_eval import _relevance, _bigrams
    cat = task_category(text)
    target = _bigrams(text)
    out = []
    for n in kg.nodes.values():
        ea = n.extra_attrs or {}
        if ea.get("type") != "collab_collaborator":
            continue
        view = _view(ea)
        cap = view["capability"] or {}
        matched = [c for c in cap if c == cat] or \
            [c for c, blob in []]
        # 词面相关度（goal 样本在节点上没有——用 capability 类别匹配
        # + 身份词面作基本相关性）
        rel = _relevance(target, _bigrams(" ".join(
            str(ea.get(k) or "") for k in
            ("provider", "model", "agent_type"))))
        out.append({**view, "matched_categories": [cat] if cat in cap
                    else [], "relevance": round(rel, 3)})
    out.sort(key=lambda x: (-x["relevance"],))
    return out[:top]


def capability_note(view: dict, category: str) -> str:
    """某任务类别的能力措辞（§六示例的代码化——只描述证据现状，
    不替代当前核验）。"""
    cap = (view.get("capability") or {}).get(category)
    if not cap or int(cap.get("attempts") or 0) == 0:
        return (f"{category} 类任务无历史记录——证据未知，"
                "按常规核验策略执行")
    conf = cap.get("confidence")
    indep = int(cap.get("verified_success") or 0)
    att = int(cap.get("attempts") or 0)
    if indep >= 2:
        return (f"{category} 类任务有 {indep}/{att} 次独立核验成功"
                f"（{conf} 置信）——历史支持较充分，仍需本次独立核验")
    if conf in ("low", "very_low"):
        return (f"{category} 类任务历史样本 {att} 次（{conf} 置信）"
                "——证据不足，采用更谨慎的核验策略")
    return (f"{category} 类任务历史 {att} 次（{conf} 置信）——"
            "参考既往，本次照常核验")


def profile_guidance(view: dict, category: str) -> str:
    """M5.1：画像 → **实际指导内容**（不只是输出文本）。

    返回追加到 brief 的指导行（""=不需要追加）。规则保守：
      · 类别无历史 / 低置信 / 证据冲突 → 验证要求（加强核验）
      · 历史支持充分 → 不追加（不制造噪音）
    这是画像影响协作行为的通道——E3 Treatment 的作用机制。
    预算不受影响（不自动改 cap）。"""
    cap = (view.get("capability") or {}).get(category)
    if not cap or int(cap.get("attempts") or 0) == 0:
        return ("[验证要求] 该任务类别无协作者历史证据——完成后必须"
                "提供独立可核验证据（测试输出/文件清单原文）")
    conf = cap.get("confidence")
    if int(cap.get("failed") or 0) and int(cap.get("verified_success")
                                           or 0):
        # M4.2 纪律：unresolved≠failed——只有真实失败才触发冲突指导
        return ("[验证要求] 协作者在该任务类别曾有成功与失败并存"
                "——完成后必须提供独立可核验证据（测试输出原文），"
                "并逐条确认目标谓词")
    if conf in ("low", "very_low"):
        return ("[验证要求] 该任务类别历史样本不足——完成后必须"
                "提供独立可核验证据（测试输出/文件清单原文）")
    return ""
