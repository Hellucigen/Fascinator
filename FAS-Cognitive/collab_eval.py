# -*- coding: utf-8 -*-
"""collab_eval — 协作任务终态评价器（R-协作 M1，2026-11-20）。

Haru 对共同工作结果的**独立评价**：结合原始目标、Haru 的 expected、
TaskLoop 台账（硬证据）、claims_vs_evidence 与 OpenHands 返回内容，
产出结构化评价——区分三类信息源：
    Agent 声明   = OpenHands final_response 的自然语言（待验证）
    客观证据     = TaskLoop 台账（met_by_observation/claims_vs_evidence/
                   steps_log——观测核验记录，M0.5 起零 LLM 编造纪律）
    Haru 判断    = 本评价器产出（epistemic="haru_judgment"，不冒充事实）

**零 LLM**：M1 全部规则化（确定性、离线、可测）。LLM 语义评价留 M2
接口（本模块输出可作其输入，字段不变）。

不可验证纪律（任务书 §3）：Agent 自然语言宣称"测试通过/已完成"不能
升级为 FAS 可信事实——内容级验证无凭据时标 unverifiable，需人工确认。
"""
from __future__ import annotations

import json
import logging
import re
import time

from graph_model import Edge

_CLAIM_WORDS = ("完成", "测试通过", "已修复", "全部搞定", "已经做好",
                "all done", "tests pass", "fixed")
_EVIDENCE_WORDS = ("测试", "test", "验证", "核验")


def evaluate_task_outcome(*, brief: str, expected: dict = None,
                          report: dict = None, agent_response: str = None,
                          status: str = "unknown",
                          env_reasons: list = None) -> dict:
    """终态评价（纯规则、零 LLM）。

    brief          用户/Haru 的原始任务描述
    expected       Haru 预期（propose_goal 登记：understanding/why/
                   expected/limits/approach，origin=haru|user）
    report         TaskLoop.report()（met_by_observation/goals/unmet/
                   steps/claims_vs_evidence——客观证据）
    agent_response OpenHands final_response 文本（**声明**，非证据）
    status         台账终态（completed/partial/blocked/…）
    env_reasons    台账 steps_log 的 env_reason 列表（M4.2，可选）——
                   blocked/partial 的**原因分级**：等待超时/预算截停
                   ≠ Agent 能力不足 ≠ 真实错误
    返回 {verdict, met_expectations, unmet_expectations,
          beyond_expectation, unverifiable, continue_needed,
          haru_judgment, evidence_basis, terminal_cause}
    """
    expected = expected or {}
    report = report or {}
    resp = str(agent_response or "")
    resp_low = resp.lower()

    exp_items = [x for x in (expected.get("expected") or [])
                 if str(x).strip()]
    goals = int(report.get("goals") or 0)
    met = int(report.get("met_by_observation") or 0)
    claims_ok = bool(report.get("claims_vs_evidence"))
    unmet_preds = list(report.get("unmet") or [])

    met_exp, unmet_exp, unverifiable = [], [], []
    # 预期逐项对照：台账硬证据定成败；response 文本只作"提及"旁证
    for item in exp_items:
        kw = str(item)[:12]
        mentioned = kw in resp or kw in resp_low
        if status == "completed" and claims_ok:
            met_exp.append(item)
        elif status == "completed" and not claims_ok:
            unverifiable.append(
                f"「{item}」——台账核验未全过（{met}/{goals}），"
                "Agent 回复不能单独作为证据")
        elif mentioned and status in ("partial",):
            met_exp.append(f"部分：{item}")
        else:
            unmet_exp.append(item)

    # 声称 vs 证据：Agent 宣称完成/通过，但执行证据缺失（台账无核验
    # 步或响应里无 expected 关键词落地）→ 内容级不可验证，需人工
    claimed = any(w in resp or w in resp_low for w in _CLAIM_WORDS)
    if claimed and status != "completed":
        unverifiable.append("Agent 回复声称完成，但任务台账未到 completed"
                            "（声明与执行证据不一致，不采信）")
    elif claimed and "测试" in str(expected.get("expected") or "") + brief \
           :
        unverifiable.append("Agent 声称测试通过，但响应文本不构成测试"
                            "证据（需人工复跑或独立核验记录）——回复措辞不豁免内容级验证")

    beyond = []
    if status == "completed" and claims_ok and goals and met > goals:
        beyond.append("核验通过的目标数超过登记目标（观测超出预期）")

    # ── M4.2：blocked/partial 的**原因分级**（等待与预算截停不是
    # Agent 能力不足——timeout≠failed 的代码化）──
    reasons = [str(r) for r in (env_reasons or []) if str(r).strip()]
    last_reason = reasons[-1] if reasons else ""
    terminal_cause = "unknown"
    if "budget_tokens_exceeded" in last_reason \
            or "budget_usage_unobservable" in last_reason:
        # M4.3：token 超限与 usage 不可观测同属预算安全停止
        # （unobservable=观测链故障下的保守截停，更不是 Agent 之过）
        terminal_cause = "budget_stopped"
    elif "poll_deadline" in last_reason:
        terminal_cause = "wait_timeout"
    elif "agent_error" in last_reason or "agent_stuck" in last_reason:
        terminal_cause = "agent_error"
    elif "agent_cancelled" in last_reason:
        terminal_cause = "interrupted"
    elif "Timeout" in last_reason or "ConnectionError" in last_reason:
        # M4.2：连接/超时类失败是**基础设施侧**（server 忙/慢/断），
        # 不是 Agent 能力问题——如实归类，不写成执行失败
        terminal_cause = "infra_unreachable"
    elif last_reason:
        terminal_cause = "env_refused"

    # verdict 判定（台账硬证据优先，expected 只影响分类细目）
    if status == "completed" and claims_ok:
        verdict = "success" if not unverifiable else "unverified"
    elif status == "partial":
        verdict = "partial"
    elif status in ("blocked", "error", "stuck"):
        verdict = "failed"
        # M4.2：等待超时与预算截停不升级为失败（Agent 可能仍在正常
        # 工作——unresolved 如实保留，不编造结局）
        if terminal_cause in ("wait_timeout", "budget_stopped",
                              "interrupted"):
            verdict = "unresolved"
    elif claimed:
        verdict = "unverified"
    else:
        verdict = {"finished": "unverified", "paused": "partial"}.get(
            status, "unverified")
    # M4.2：基础设施不可达（连接/超时）在任何终态下都不归罪 Agent
    if terminal_cause == "infra_unreachable" and status != "completed":
        verdict = "unresolved"
    continue_needed = verdict in ("partial", "failed", "unverified",
                                  "unresolved") or \
        status in ("paused", "error")

    # Haru 独立判断（规则生成，第一人称；epistemic=haru_judgment）
    basis = (f"台账证据：{met}/{goals} 项目标经观测核验，"
             f"claims_vs_evidence={claims_ok}，执行 {report.get('steps') or 0} 步"
             + (f"；Agent 回复 {len(resp)} 字（声明，未采信为证据）"
                if resp else ""))
    parts = []
    if met_exp:
        parts.append("预期达成：" + "；".join(str(x) for x in met_exp[:3]))
    if unmet_exp:
        parts.append("预期未达成：" + "；".join(str(x) for x in unmet_exp[:3]))
    if unverifiable:
        parts.append("无法验证：" + "；".join(unverifiable[:2]))
    if verdict == "success":
        judge = "结果符合我的预期，这次协作可以收下。"
        if expected.get("limits"):
            judge += f"（我原本担心的限制：{str(expected['limits'])[:40]}——" \
                     f"从台账看没有触发。）"
    elif verdict == "partial":
        judge = "做了一部分，还有没走完的——我记下了差距，需要继续推进。"
    elif verdict == "failed":
        judge = "这次执行失败了。原因在执行侧，我的预期本身还需要重新检查。"
    elif verdict == "unresolved":
        if terminal_cause == "budget_stopped":
            judge = ("任务被我在 token 预算上限处截停了——这是资源保护，"
                     "不是 Agent 做错什么。要不要加大预算重试，由你决定。")
        elif terminal_cause == "wait_timeout":
            judge = ("我等的窗口到了，Agent 还在工作——这次不知道结局，"
                     "先不下失败结论。它可能还需要时间，也可能卡住了。")
        else:
            judge = "这次任务没有走到可判定的结局——我不知道成败，不下结论。"
    else:
        judge = ("Agent 说完成了，但我手上的执行证据不足以独立确认——"
                 "这部分我不能当成已经做到的事实。")
    haru_judgment = " ".join(parts + [judge]) if parts else judge

    return {"verdict": verdict,
            "met_expectations": met_exp,
            "unmet_expectations": unmet_exp,
            "beyond_expectation": beyond,
            "unverifiable": unverifiable,
            "continue_needed": continue_needed,
            "haru_judgment": haru_judgment,
            "evidence_basis": basis,
            "terminal_cause": terminal_cause}


def experience_fields(brief: str, expected: dict, ev: dict,
                      task_id: str, agent: str = "openhands") -> dict:
    """评价结果 → experience 节点 extra_attrs（episodic 落图用）。
    字段自说明 + epistemic 标记区分预期与事实——检索/回忆时
    「Haru 当时预期什么」与「实际发生了什么」不会混同。"""
    expected = expected or {}
    return {"type": "collab_experience",
            "task_id": task_id,
            "agent": agent,
            "goal": str(brief)[:200],
            "expected": expected.get("expected") or [],
            "expected_origin": expected.get("origin") or "haru",
            "haru_understanding": str(expected.get("understanding") or "")[:200],
            "haru_why": str(expected.get("why") or "")[:160],
            "haru_approach": str(expected.get("approach") or "")[:200],
            "epistemic_expected": "inference",     # 预期=推测，不是事实
            "verdict": (ev or {}).get("verdict"),
            "actual": {"met": (ev or {}).get("met_expectations"),
                       "unmet": (ev or {}).get("unmet_expectations"),
                       "unverifiable": (ev or {}).get("unverifiable")},
            "epistemic_actual": "ledger_evidence",  # 实际=台账观测证据
            "evaluation": str((ev or {}).get("haru_judgment") or "")[:400],
            "epistemic_evaluation": "haru_judgment",  # 评价=Haru 判断
            "continue_needed": bool((ev or {}).get("continue_needed")),
            "evidence_basis": str((ev or {}).get("evidence_basis") or "")[:200]}


# ══ M2：提案前自动回忆（Experience-Informed Proposals）════════════
# 接入点：propose_goal（Haru 自主）与 _start_new_task（用户祈使）各一行
# 调用 recall_collab_experience——检索逻辑单点实现，不在调用方重复。

_STOP = set("的了是在和与就都不把为对从被让向到因但而所以及或者一个这个那有没也很还要你我说它他她我们你们他们自己什么怎么如何可以应该需要做进行使用通过等等关于对于其中其中之后之前然后因此由于虽然 however the a an of to in for and or is are".split())


def _bigrams(text: str) -> set:
    """中文友好 2-gram 特征集（去停用词单字/空白/标点）。"""
    t = "".join(ch for ch in str(text or "")
                if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")
    t = re.sub(r"[a-zA-Z0-9]+", " ", t)
    t = "".join(ch for ch in t if not ch.isspace() or ch == " ")
    toks = [w for w in t.split(" ") if len(w) >= 2]
    grams = set()
    for w in toks:
        for i in range(len(w) - 1):
            g = w[i:i + 2]
            if g and g not in _STOP:
                grams.add(g)
    return grams


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / max(1, len(a | b))


def _relevance(target: set, blob: set) -> float:
    """主题相关度 = max(jaccard, containment)——短目标检索长经验文档时
    jaccard 有偏（交/并 被 blob 大分母稀释，M3.1 实锤 0.008）；containment
    （交/|target|）衡量目标被经验覆盖的程度，两者取大。"""
    if not target or not blob:
        return 0.0
    inter = len(target & blob)
    if not inter:
        return 0.0
    jac = inter / max(1, len(target | blob))
    contain = inter / max(1, len(target))
    return max(jac, contain)


def _cts(v):
    """created 时间戳/字符串日期双格式安全解析。"""
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def recall_collab_experience(kg, text: str, *, limit: int = 2,
                             min_relevance: float = 0.10,
                             now=None) -> list:
    """检索与目标主题相关的历史协作经验（按 verdict 认识论分级措辞）。

    返回 [{node_id, verdict, finding, goal, created, relevance, inject}]
    （inject=注入句，已按 verdict 分级措辞；无相关→[]，异常→[]——
    检索失败不阻断提案）。相关性=目标文本与经验的 goal/finding/
    understanding 的 2-gram Jaccard（可解释、零依赖）。同主题多条只取
    最新（created 时间戳）；每条标注经验时点（时效自明）。
    """
    try:
        now = float(now or time.time())
        target = _bigrams(text)
        if not target:
            return []
        cands = []
        for n in kg.nodes.values():
            ea = n.extra_attrs or {}
            if ea.get("type") != "collab_experience":
                continue
            blob = " ".join(str(ea.get(k) or "") for k in
                            ("goal", "haru_understanding", "finding",
                             "haru_why"))
            rel = _relevance(target, _bigrams(blob))
            if rel >= min_relevance:
                created = str(ea.get("created_ts")
                              or ea.get("created") or "")
                cands.append((rel, str(ea.get("created_ts") or 0.0),
                              n.id, ea, created))
        cands.sort(key=lambda x: (-x[0], -_cts(x[1])))
        # 同主题去重：保留最新一条（旧经验若被后续修正/覆盖则不再注入）
        seen_topic, picked = set(), []
        for rel, cts, nid, ea, created in cands:
            topic_key = _bigrams(str(ea.get("goal") or "")) \
                .__len__() and frozenset(_bigrams(str(ea.get("goal") or ""))
                                         & target)
            if topic_key and topic_key in seen_topic:
                continue
            seen_topic.add(topic_key)
            picked.append((rel, nid, ea, created))
            if len(picked) >= limit:
                break
        out = []
        for rel, nid, ea, created in picked:
            verdict = str(ea.get("verdict") or "unverified")
            finding = str(ea.get("finding")
                          or (ea.get("actual") or {}).get("met")
                          or ea.get("goal") or "")
            finding = str(finding)[:120]
            stamp = f"（经验时点 {created[:10]}）" if created else ""
            if verdict == "success":
                inj = (f"此前类似工作已完成（台账核验通过）：{finding}——"
                       f"结论基于当时状态，本次需重新确认当前情况{stamp}")
            elif verdict == "partial":
                unmet = str((ea.get("actual") or {}).get("unmet") or "")[:80]
                inj = (f"此前相关工作仅部分完成：{finding}"
                       + (f"；未完成部分：{unmet}" if unmet else "")
                       + f"——未完成部分仍然待办{stamp}")
            elif verdict == "failed":
                inj = (f"此前类似工作执行失败（{finding}）——不必然重演，"
                       f"建议先确认同类风险{stamp}")
            elif verdict == "unresolved":
                # M4.2：等待超时/预算截停的经验——没有结局，不是失败
                # 也不是声明（recall 四态区分：成功/部分/失败/无结局）
                inj = (f"此前同类工作没有可判定的结局（{finding}）——"
                       f"不知道成败，本次需自行确认现状，不要沿用其结论"
                       f"{stamp}")
            else:  # unverified
                inj = (f"此前有未验证声明：{finding}——仅为待验证线索，"
                       f"不作已确认事实{stamp}")
            out.append({"node_id": nid, "verdict": verdict,
                        "finding": finding, "goal": ea.get("goal"),
                        "created": created,
                        "relevance": round(rel, 3), "inject": inj})
        return out
    except Exception:                                 # noqa: BLE001
        return []                                     # 检索失败不阻断提案


def merge_expected_from_recall(expected: dict, recalls: list,
                               *, origin: str = "haru") -> tuple:
    """把召回注入 expected（字段级可观察）。返回 (merged, changes)。

    changes=[{field, injected, source}]——每次注入可追溯对应经验。
    limits 承载全部历史句；approach 只在 success/partial 的 finding
    可作优先检查提示时补充；understanding 缺失时补目标理解提示。
    已含同源注入则不重复（防累积）。"""
    expected = dict(expected or {})
    changes = []
    if not recalls:
        return expected, changes
    for r in recalls[:2]:                             # 上限 2 条（可解释）
        inj = r["inject"]
        cur = str(expected.get("limits") or "")
        if any(r["node_id"] in cur or r["finding"] in cur
               for _ in [0] if r["finding"]):
            continue                                  # 同源已注入（防累积）
        sep = "；" if cur else ""
        expected["limits"] = (cur + sep + "历史协作经验：" + inj)[:400]
        changes.append({"field": "limits", "injected": inj,
                        "source": r["node_id"],
                        "verdict": r["verdict"]})
        if r["verdict"] in ("success", "partial") and r["finding"]:
            ap = str(expected.get("approach") or "")
            if "优先检查" not in ap and r["finding"] not in ap:
                expected["approach"] = (ap + ("；" if ap else "")
                                        + f"优先检查历史发现：{r['finding']}")[:300]
                changes.append({"field": "approach",
                                "injected": f"优先检查历史发现：{r['finding']}",
                                "source": r["node_id"],
                                "verdict": r["verdict"]})
        if not str(expected.get("understanding") or "") and r.get("goal"):
            expected["understanding"] = (
                f"本目标与历史工作「{str(r.get('goal'))[:60]}」相关——"
                "先确认历史结论是否仍然成立")[:200]
            changes.append({"field": "understanding",
                            "injected": expected["understanding"],
                            "source": r["node_id"],
                            "verdict": r["verdict"]})
    if expected.get("origin") is None:
        expected["origin"] = origin
    return expected, changes


# ══ M3：经验参与判断（Experience-Guided Reasoning）════════════════
# 判断载体 = expected["reasoning"]（结构化、可追溯）。规则化判断——
# 不是一般意义上的语义推理（任务书措辞纪律）。激活强度（图属性）与
# 事实可信度（verdict/epistemic）保持分离：activation 再高，unverified
# 经验也不进入 approach 依据。

_RELEVANT_FLOOR = 0.10


def _topic_key(ea: dict) -> frozenset:
    return frozenset(_bigrams(str(ea.get("goal") or "")))


def link_experience_update(kg, new_nid: str, *, min_relevance: float = 0.10):
    """新协作经验落图时，对**同主题旧经验**建立追加式演进关系：
    新经验 —[验证更新]→ 旧经验。旧经验保留（不覆盖），检索时识别
    该边后将旧 finding 降级为历史记录（不再当当前事实）。"""
    try:
        new = kg.nodes.get(new_nid)
        if new is None:
            return 0
        new_topic = _topic_key(new.extra_attrs or {}) & _bigrams(
            str((new.extra_attrs or {}).get("goal") or ""))
        n_linked = 0
        for n in kg.nodes.values():
            if n.id == new_nid or \
                    (n.extra_attrs or {}).get("type") != "collab_experience":
                continue
            rel = _jaccard(_bigrams(str((n.extra_attrs or {}).get("goal") or "")
                                    ), new_topic | set())
            if rel < min_relevance and not (
                    _topic_key(n.extra_attrs or {}) & new_topic):
                continue
            if kg.get_edge(new_nid, n.id, "验证更新") is None:
                kg.add_edge(Edge(src=new_nid, dst=n.id, relation="验证更新",
                                 weight=0.6))
                n.extra_attrs["updated_by"] = new_nid
                n_linked += 1
        return n_linked
    except Exception:                                 # noqa: BLE001
        return 0


def recall_collab_experience_full(kg, text: str, *, limit: int = 2,
                                  min_relevance: float = _RELEVANT_FLOOR):
    """M3 扩展版回忆：在 M2 结果之上区分 current / superseded——
    同主题多条经验时，最新一条为 current（判断依据），其余若被
    「验证更新」边指向则标 superseded（旧 finding 降级为历史记录）。"""
    try:
        now = float(time.time())
        target = _bigrams(text)
        if not target:
            return [], [], []
        cands = []
        feedbacks = []
        for n in kg.nodes.values():
            ea = n.extra_attrs or {}
            _type = ea.get("type")
            if _type not in ("collab_experience", "collab_reasoning_feedback",
                             "collab_action_outcome"):
                continue
            blob = " ".join(str(ea.get(k) or "") for k in
                            ("goal", "haru_understanding", "finding",
                             "haru_why", "prior_judgment", "feedback"))
            rel = _relevance(target, _bigrams(blob))
            if rel < min_relevance:
                continue
            if _type == "collab_action_outcome":
                # M3.3：行动效果 → 下一次行动指导的适应性调整
                _ge = str(ea.get("guidance_effect") or "unresolved")
                fb_kind = {"effective": "action_effective",
                           "ineffective": "action_ineffective",
                           "mixed": "action_mixed"}.get(_ge,
                                                        "action_unresolved")
                feedbacks.append({"node_id": n.id, "kind": fb_kind,
                                  "summary": str(ea.get("goal") or "") + " "
                                             + str(ea.get("feedback")
                                                   or "")[:100],
                                  "goal": str(ea.get("goal") or ""),
                                  "task_id": ea.get("task_id"),
                                  "relevance": round(rel, 3)})
                continue
            if _type == "collab_reasoning_feedback":
                # 反馈单独成列（supported/contradicted 语义不同，
                # 不与经验混入同一判断通道）——M3.1
                fb_kind = "supported" if ea.get("supported") else                     ("contradicted" if ea.get("contradicted")
                     else "unresolved")
                feedbacks.append({"node_id": n.id, "kind": fb_kind,
                                  "summary": str(ea.get("goal") or "") + " "
                                             + str(ea.get("feedback")
                                                   or "")[:100],
                                  "goal": str(ea.get("goal") or ""),
                                  "task_id": ea.get("task_id"),
                                  "relevance": round(rel, 3)})
                continue
            if _type == "collab_action_outcome":
                # M3.3：行动效果 → 下一次行动指导的适应性调整
                _ge = str(ea.get("guidance_effect") or "unresolved")
                fb_kind = {"effective": "action_effective",
                           "ineffective": "action_ineffective",
                           "mixed": "action_mixed"}.get(_ge,
                                                        "action_unresolved")
                feedbacks.append({"node_id": n.id, "kind": fb_kind,
                                  "summary": str(ea.get("goal") or "") + " "
                                             + str(ea.get("feedback")
                                                   or "")[:100],
                                  "goal": str(ea.get("goal") or ""),
                                  "task_id": ea.get("task_id"),
                                  "relevance": round(rel, 3)})
                continue
            cands.append((rel, _cts(ea.get("created_ts") or 0.0),
                          n.id, ea, str(ea.get("updated_by") or "")))
        cands.sort(key=lambda x: (-x[0], -x[1]))
        current, superseded = [], []
        for rel, _cts_v, nid, ea, updated_by in cands:
            rec = {"node_id": nid, "verdict": str(ea.get("verdict")
                                                   or "unverified"),
                   "finding": str(ea.get("finding") or "")[:120],
                   "goal": ea.get("goal"), "relevance": round(rel, 3),
                   "created_ts": _cts_v}
            if updated_by:
                # 更新关系由显式「验证更新」边表达（M3 追加式演进）——
                # 无边同主题经验是并行方案经历，共存参与判断（B 组实锤：
                # 语义淘汰误杀不同方案的成功/失败并存经验）
                superseded.append({**rec, "note": "已被后续经验更新"})
                continue
            current.append(rec)
            if len(current) >= limit:
                break
        return current, superseded, feedbacks
    except Exception:                                 # noqa: BLE001
        return [], [], []


def recall_resource_experience(kg, text: str, *,
                               min_relevance: float = _RELEVANT_FLOOR):
    """R-协作 M4.4：资源感知回忆——相似任务的历史资源消耗统计
    （纯规则、零 LLM、可解释）。

    数据来源：collab_experience 节点的资源字段（M4.4 落图：
    token_total/agent_tokens/outcome_kind/budget_stopped 等）。
    返回 {sample_n, confidence, stats, notes}：
      sample_n   相似样本数
      confidence "low"（n<2——低样本不生成强结论）/"medium"
      stats      {success_rate, budget_stop_rate, unobservable_rate,
                  token_avg, token_max, duration_avg}
      notes      参考建议列表（措辞保守——经验是参考不是规则；
                  预算上调建议封顶在历史 max×1.5，防无限加码）

    注意：budget_stopped 任务的 token 是截停值（≤cap），不是任务
    真实需求——统计时单独标注，不混入"通常消耗"。"""
    try:
        target = _bigrams(text)
        if not target:
            return {"sample_n": 0, "confidence": "low", "stats": {},
                    "notes": []}
        samples = []
        for n in kg.nodes.values():
            ea = n.extra_attrs or {}
            if ea.get("type") != "collab_experience":
                continue
            blob = " ".join(str(ea.get(k) or "") for k in
                            ("goal", "haru_understanding", "finding",
                             "haru_why"))
            rel = _relevance(target, _bigrams(blob))
            if rel < min_relevance:
                continue
            samples.append(ea)
        n = len(samples)
        if n == 0:
            return {"sample_n": 0, "confidence": "low", "stats": {},
                    "notes": []}
        tokens = [int(s.get("token_total") or s.get("agent_tokens") or 0)
                  for s in samples]
        tokens = [t for t in tokens if t > 0]
        stops = sum(1 for s in samples if s.get("outcome_kind")
                    == "budget_stopped")
        unobs = sum(1 for s in samples if not s.get("usage_observable",
                                                    True))
        wins = sum(1 for s in samples if s.get("outcome_kind")
                   in ("completed",) or s.get("verdict") == "success")
        durs = [float(s.get("execution_duration") or 0) for s in samples]
        durs = [d for d in durs if d > 0]
        stats = {"success_rate": round(wins / n, 2),
                 "budget_stop_rate": round(stops / n, 2),
                 "unobservable_rate": round(unobs / n, 2),
                 "token_avg": int(sum(tokens) / len(tokens)) if tokens
                 else None,
                 "token_max": max(tokens) if tokens else None,
                 "duration_avg_s": round(sum(durs) / len(durs), 1)
                 if durs else None}
        confidence = "medium" if n >= 2 else "low"
        notes = []
        if n < 2:
            notes.append(f"历史样本仅 {n} 条——低置信度，仅作参考，"
                         "不构成调整依据")
        if stops >= 1:
            _ref = int((max(tokens) if tokens else 0) * 1.5) or None
            notes.append(
                f"相似任务曾发生预算中断（{stops}/{n}）——"
                + (f"预估预算可上调至 ~{_ref} tokens（历史 max×1.5 封顶），"
                   f"或先拆分任务范围" if _ref else
                   "建议先拆分任务范围"))
        if unobs >= 2:
            notes.append(f"相似任务 usage 多次不可观测（{unobs}/{n}）——"
                         "应先解决观测问题（server_root/事件读取），"
                         "不要盲目重试")
        if wins >= 1 and tokens and stats.get("token_max") and \
                stats["token_max"] <= 160000 and n >= 2:
            notes.append(f"相似任务通常在 {stats['token_max']} tokens 内"
                         f"完成（{wins}/{n} 成功）——可采用较低预算")
        return {"sample_n": n, "confidence": confidence,
                "stats": stats, "notes": notes}
    except Exception:                                 # noqa: BLE001
        return {"sample_n": 0, "confidence": "low", "stats": {},
                "notes": []}


def build_reasoning(brief: str, current: list, superseded: list,
                    feedbacks: list = None) -> dict:
    """经验 → 判断载体（规则化；非一般语义推理——如实标注）。
    judgment 由 verdict 组合规则生成；无 current 经验 → judgment=None
    （经验不改变判断——3.3 允许不采用）。

    M3.1：feedbacks（历史 reasoning-outcome 反馈）参与判断组合——
    supported=同类判断曾获台账证据支持；contradicted=同类判断曾被
    推翻（优先重新确认当前状态，不沿用旧结论）。"""
    if not current and not (feedbacks or []):
        return {"prior_experiences": [], "judgment": None,
                "approach_adjustment": None,
                "superseded": list(superseded or []),
                "feedbacks": list(feedbacks or []),
                "basis": "无相关历史经验——按当前信息判断（规则化载体）"}
    if not current:
        # 仅反馈在场：判断由反馈驱动（无经验本体）
        fb_parts = []
        for fb in (feedbacks or []):
            if fb.get("kind") == "contradicted":
                fb_parts.append("此前同类判断曾被推翻——优先重新确认当前"
                                "状态，不沿用旧结论")
            elif fb.get("kind") == "supported":
                fb_parts.append("此前同类判断曾获证据支持——沿用其框架但"
                                "仍需当前观测确认")
        return {"prior_experiences": [], "judgment": "；".join(fb_parts) or None,
                "approach_adjustment": None,
                "superseded": list(superseded or []),
                "feedbacks": list(feedbacks or []),
                "basis": "历史反馈驱动的判断（规则化载体）"}
    verdicts = {r["verdict"] for r in current}
    findings = [r["finding"] for r in current if r["finding"]]
    parts = []
    approach_adj = None
    if "partial" in verdicts:
        parts.append("历史相关工作仅部分完成，缺口可能仍在——执行前需重新"
                     "确认历史发现的缺口当前是否仍然存在")
        approach_adj = "先重新检查历史发现的缺口现状，再决定执行范围"
    if "failed" in verdicts and "success" in verdicts:
        parts.append("历史上不同方案的结果不同——成功方案的经验可作参考，"
                     "失败方案不必然重演，需按方案区分对待")
        approach_adj = approach_adj or "优先沿用经核验的成功方案，规避历史失败方案"
    elif "failed" in verdicts:
        parts.append("历史同类任务曾失败——不必然重演，先确认同类风险"
                     "是否仍然存在")
        approach_adj = approach_adj or "先排查历史失败原因是否已消除"
    if "unverified" in verdicts:
        parts.append("历史声明未经核验——列为待验证线索，不作为判断依据")
    for fb in (feedbacks or []):
        if fb.get("kind") == "supported":
            parts.append("此前同类判断曾获台账证据支持——本次可沿用该判断"
                         "框架，但仍需当前观测确认")
        elif fb.get("kind") == "contradicted":
            parts.append("此前同类判断曾被证据推翻——优先重新确认当前"
                         "状态，不沿用旧结论")
    if superseded:
        _old_v = sorted({s.get("verdict") or "?" for s in superseded})
        parts.append(f"历史结论（{_old_v}）已被后续经验更新——不再作为"
                     "当前事实，按当前最新状态判断")
    elif "success" in verdicts:
        parts.append("历史类似工作已完成且经台账核验——确认其结论是否仍"
                     "适用于当前状态")
    if superseded:
        parts.append(f"{len(superseded)} 条历史结论已被后续证据更新，"
                     "不再作为当前事实")
    judgment = "；".join(parts) if parts else None
    return {"prior_experiences": [r["node_id"] for r in current],
            "judgment": judgment, "approach_adjustment": approach_adj,
            "superseded": list(superseded or []),
            "feedbacks": list((feedbacks or [])),
            "basis": "规则化判断——依据 TaskLoop 台账核验经验（非语义推理）"}


# ══ M3.1：Reasoning-Outcome Feedback（事前判断 vs 实际证据）════════
# 判定矩阵严格按任务书 §3.2：任务结果≠判断质量。结论层证据分两级——
# 台账观测（completed+claims_ok=行动级/观测级证据）与 Agent 声明
# （final_response=声明，永不直接当客观证据）。宽泛判断无法与台账
# 建立对应 → 如实 unresolved，不编造匹配。


class FBDuplicate(Exception):
    """同任务判断反馈已存在（K 场景查重哨兵，M3.1）。"""


def evaluate_reasoning_outcome(*, reasoning: dict = None,
                               expected: dict = None, report: dict = None,
                               task_eval: dict = None,
                               agent_response: str = "",
                               task_id: str = "") -> dict:
    """事前 reasoning 与实际证据的结构化对照（纯规则、零 LLM）。

    reasoning = 事前判断载体（M3：judgment/approach_adjustment/…）
    expected  = 原始预期（expected.expected 为可对照的预期结果条目）
    report    = TaskLoop.report() 形状（goals/met_by_observation/
                claims_vs_evidence/unmet/steps/status——客观观测）
    task_eval = evaluate_task_outcome 的结果（verdict 等，可选）
    返回 {prior_judgment, prior_approach, supported, contradicted,
          unresolved, evidence_refs, feedback, confidence_basis,
          epistemic_status, expected_ref}"""
    reasoning = reasoning or {}
    expected = expected or {}
    report = report or {}
    judgment = str(reasoning.get("judgment") or "")
    approach = str(reasoning.get("approach_adjustment") or "")
    status = str(report.get("status") or task_verdict_or(
        task_eval) or "unknown")
    claims_ok = bool(report.get("claims_vs_evidence"))
    met = int(report.get("met_by_observation") or 0)
    goals = int(report.get("goals") or 0)
    unmet = [str(x) for x in (report.get("unmet") or [])]
    resp = str(agent_response or "")
    resp_low = resp.lower()

    supported, contradicted, unresolved, unverifiable = [], [], [], []
    ev_refs = [f"taskloop_ledger:{task_id}" if task_id else "taskloop_ledger",
               f"claims_vs_evidence={claims_ok}",
               f"met_by_observation={met}/{goals}",
               f"agent_response_len={len(resp)}(声明级)"]

    # ── 行动层判断：judgment/approach 中的"确认/排查/先检查"类行动——
    #    行动是否被执行可由台账核验（completed/partial 且 met>0）
    action_words = ("重新确认", "排查", "先检查", "确认历史", "确认其结论")
    action_judged = any(w in judgment + approach for w in action_words)
    if action_judged:
        if status in ("completed", "partial") and met > 0:
            supported.append(
                f"事前的确认/排查行动判断已执行并被台账核验"
                f"（{met}/{goals} 目标观测达成）——注意：这是**行动完成**级"
                f"证据，行动所得结论的内容仍以 Agent 声明为准（声明级）")
        elif status in ("blocked", "error", "unknown"):
            unresolved.append(
                "确认行动因执行未完成而未发生——判断本身未被证据检验"
                "（不能因执行失败推断判断错误）")

    # ── 结论层：expected.expected 条目 vs 观测 ──
    for _ei, item in enumerate([str(x) for x in
                                (expected.get("expected") or [])]):
        if status == "completed" and claims_ok:
            # 行动级/观测级证据：目标谓词核验通过 → 该预期条目获得
            # **行动级支持**（J1 场景：验证任务的完成=确认动作被核验）。
            # 条目内容的语义真伪仍需人工——supported 文本自带此标注，
            # 不把行动级证据拔高为内容级事实。
            supported.append(
                f"预期结果「{item}」——台账 completed 且目标观测核验通过"
                "（行动级/观测级证据；条目内容的语义真伪仍需人工）")
        elif status == "partial":
            # 部分达成：台账 met 覆盖内条目为 supported（观测级），
            # 超出覆盖的条目如实 unresolved（不整体定性）
            if claims_ok and _ei < met:
                supported.append(
                    f"预期「{item}」在观测核验覆盖内（{met}/{goals}）")
            else:
                unresolved.append(
                    f"预期「{item}」——partial 状态下未在观测覆盖内"
                    f"（met={met}/{goals}）")
        elif "agent:responded" in unmet or status in ("blocked", "error"):
            contradicted.append(
                f"预期结果「{item}」未发生——观测：{status}，"
                f"unmet={unmet[:2]}（Agent 未产出回复，预期被当前证据推翻）")
        elif claims_ok is False and status == "completed":
            unresolved.append(
                f"预期「{item}」——任务声称完成但台账核验未全过，不采信")
        else:
            unresolved.append(f"预期「{item}」无对应观测证据")

    # ── Agent 声明专用：声称完成但无独立核验 → 结论层 unresolved ──
    claimed = any(w in resp or w in resp.lower() for w in
                  ("完成", "通过", "已修复", "done", "pass"))
    if claimed and claims_ok is False and status != "completed":
        unresolved.append(
            "Agent 声称完成但台账核验未通过——声明不采信，"
            "相关事前判断保持 unresolved")

    if not (supported or contradicted or unresolved):
        unresolved.append(
            "事前判断为宽泛表述，无法与台账证据建立可靠对应——不编造匹配")

    fb_parts = []
    if supported:
        fb_parts.append("得到支持：" + "；".join(supported[:3]))
    if contradicted:
        fb_parts.append("被推翻：" + "；".join(contradicted[:3]))
    if unresolved:
        fb_parts.append("无法确定：" + "；".join(unresolved[:3]))
    feedback = " || ".join(fb_parts) or "无可对照判断"

    epistemic = "mixed" if (supported and (contradicted or unresolved)) else \
        ("supported" if supported and not (contradicted or unresolved)
         else ("contradicted" if contradicted and not supported
               else "unresolved"))

    return {"prior_judgment": judgment[:300],
            "prior_approach": approach[:200],
            "supported": supported, "contradicted": contradicted,
            "unresolved": unresolved, "evidence_refs": ev_refs,
            "feedback": feedback[:600],
            "confidence_basis": (
                "台账观测级证据（claims_vs_evidence/met_by_observation）"
                "为行动级支持；Agent final_response 为声明级，不作为"
                "结论层客观证据"),
            "epistemic_status": epistemic,
            "expected_ref": dict(expected)}


def task_verdict_or(task_eval):
    try:
        return (task_eval or {}).get("verdict")
    except Exception:                                 # noqa: BLE001
        return None


# ══ M3.2：Feedback-Guided Action Adaptation ═══════════════════════
# 反馈 → 行动适应（agent 域的可执行差异点 = initial_message 内容 +
# verify_retry_cap）——三层区分：action_guidance（建议）/ planned_action
# （initial_message 进台账 steps_log）/ executed_action（final_response
# + 台账核验）。guidance 不等于执行；Agent 未采纳如实记录。


def adapt_collab_action(reasoning: dict = None, feedbacks: list = None,
                        *, brief: str = "", fresh_evidence: bool = False,
                        verify_retry_cap: int = None) -> dict:
    """历史反馈 → 行动适应（纯规则、零 LLM）。

    reasoning        事前判断载体（M3）
    feedbacks        recall_full 的第三返回值（M3.1 反馈）
    fresh_evidence   当前目标已附带可靠新观测（G 场景）——True 时跳过
                     重复验证要求（当前证据覆盖历史建议）
    返回 {action_guidance, verification_requirements, avoidance_guidance,
          evidence_requirements, adaptation_basis,
          initial_message_append, verify_retry_cap_override,
          adopted: None}——adopted 由终态评价回填（None=尚未执行）。
    全部字段可追溯（adaptation_basis 引用 fb 节点 id）。"""
    reasoning = reasoning or {}
    feedbacks = feedbacks or []
    out = {"action_guidance": [], "verification_requirements": [],
           "avoidance_guidance": [], "evidence_requirements": [],
           "adaptation_basis": [], "initial_message_append": "",
           "verify_retry_cap_override": None, "adopted": None}
    if not feedbacks and not (reasoning.get("judgment") or "").strip():
        return out                                    # 无反馈不强行适应（D）

    brief_grams = _bigrams(brief)
    for fb in feedbacks:
        kind = fb.get("kind")
        summary = str(fb.get("summary") or "")[:80]
        src = fb.get("node_id") or "fb"
        # 无关防线：反馈摘要与当前目标词面零交集 → 不注入（词面相同
        # 不等于语义相同，但零词面重叠必然无关——E 场景）。goal 优先
        # （M3.3 实锤：summary 与长 brief 词面交集被稀释）；goal 缺失
        # 回退 summary（M4.1 回归实锤：无 goal 的反馈绕过防线）
        _fb_goal = _bigrams(str(fb.get("goal") or ""))
        _fb_ref = _fb_goal or _bigrams(summary)
        if brief_grams and _fb_ref and not (_fb_ref & brief_grams):
            out["adaptation_basis"].append(
                {"from": src, "kind": kind, "effect": "主题无关——不注入"})
            continue
        # M3.3：行动效果 → 指导调整（此前有效优先沿用；此前未达预期
        # 需补充；此前被推翻不沿用）
        if kind == "action_effective":
            g_eff = ("此前同类行动指导曾有效——本次优先沿用该指导框架"
                     f"（{summary[:60]}），仍需当前观测确认")
            if g_eff not in out["action_guidance"]:
                out["action_guidance"].append(g_eff)
            out["adaptation_basis"].append(
                {"from": src, "kind": "action_effective",
                 "effect": "沿用曾有效的指导框架"})
            continue
        if kind == "action_ineffective":
            v_ine = ("此前同类行动指导未达预期——本次需补充缺失环节"
                     f"（{summary[:60]}），并保留不确定性")
            if v_ine not in out["verification_requirements"]:
                out["verification_requirements"].append(v_ine)
            out["adaptation_basis"].append(
                {"from": src, "kind": "action_ineffective",
                 "effect": "未达预期——补充验证要求"})
            continue
        if kind == "action_unresolved":
            out["evidence_requirements"].append(
                "此前同类行动效果无法确定——本次需提供独立可核验证据")
            out["adaptation_basis"].append(
                {"from": src, "kind": "action_unresolved",
                 "effect": "补充证据要求"})
            continue
        if kind == "supported":
            # 历史判断曾获支持 → 改变**检查策略**（不代表问题仍存在——
            # 只改变检查顺序，不代替当前观测）
            g = ("先重新确认此前发现的缺口现状（历史任务曾核验同类缺口："
                 f"{summary}），确认仍存在后再执行修改")
            if g not in out["action_guidance"]:
                out["action_guidance"].append(g)
            out["adaptation_basis"].append(
                {"from": src, "kind": "supported",
                 "effect": "检查优先级前移（不代替当前观测）"})
        elif kind == "contradicted":
            # 判断曾被推翻 → 避免沿用旧结论
            a = ("此前同类判断已被证据推翻——先确认当前状态，"
                 "不直接执行基于旧判断的修改")
            if a not in out["avoidance_guidance"]:
                out["avoidance_guidance"].append(a)
            out["adaptation_basis"].append(
                {"from": src, "kind": "contradicted",
                 "effect": "避免沿用旧结论，先重建判断"})
        elif kind == "unresolved":
            # 历史结果缺乏证据 → 优先补充独立验证
            v = ("上次同类结果未经核验——本次需提供可核验证据"
                 "（测试输出/文件清单/指标对比），保留不确定性")
            if v not in out["verification_requirements"]:
                out["verification_requirements"].append(v)
            out["evidence_requirements"].append(
                "Agent 回复需包含可核验证据；仅声明不采信")
            out["adaptation_basis"].append(
                {"from": src, "kind": "unresolved",
                 "effect": "增加独立验证要求"})
        elif kind == "unresolved_dup":
            continue

    # 冲突处理（supported 与 contradicted 并存）：不确定谁对 → 附加
    # 当前状态确认步骤（不偏向任何一方——F 场景）
    if out["action_guidance"] and out["avoidance_guidance"]:
        out["action_guidance"].append(
            "历史反馈存在支持与推翻并存——先执行一次当前状态确认，"
            "以其结果决定沿用或重建判断")

    # fresh evidence 覆盖：当前已可靠观测 → 不重复检查（G 场景）
    if fresh_evidence:
        out["verification_requirements"] = []
        out["action_guidance"] = [g for g in out["action_guidance"]
                                  if "重新确认" not in g]
        out["adaptation_basis"].append(
            {"from": "current", "kind": "fresh_evidence",
             "effect": "当前可靠观测覆盖历史验证建议——不重复检查"})

    # verify_retry_cap：unresolved 历史 → 提高验证重试耐心（可观察：
    # 台账 verify_misses 的重试行为变化）
    if any(fb.get("kind") == "unresolved" for fb in feedbacks) \
            and verify_retry_cap is not None:
        out["verify_retry_cap_override"] = max(2, int(verify_retry_cap))

    # initial_message 追加段（planned_action 的载体——进台账 args）
    app_lines = []
    for g in out["action_guidance"][:2]:
        app_lines.append("[经验指导] " + g)
    for v in out["verification_requirements"][:2]:
        app_lines.append("[验证要求] " + v)
    for a in out["avoidance_guidance"][:2]:
        app_lines.append("[避免] " + a)
    if app_lines:
        out["initial_message_append"] = "\n" + "\n".join(app_lines)

    out["adaptation_basis"].append(
        {"from": "rules", "kind": "note",
         "effect": "行动级适应仅改变提交给 Agent 的指令内容与验证耐心；"
                   "Agent 是否采纳由终态评价判定（adopted 字段）"})
    return out


def judge_adopted(guidance_append: str, agent_response: str) -> dict:
    """终态回填：Agent 是否采纳了行动指导（2-gram 对照——声明级，
    不伪装成执行事实）。完整短语匹配过死（2c 实锤："先重新确认此前
    发现"不出现在自然回复中），改为指导行内实词片段的词面命中率。"""
    resp = str(agent_response or "")
    resp_grams = _bigrams(resp)
    if not str(guidance_append or "").strip():
        return {"adopted": None, "why": "无行动指导"}
    lines = [ln for ln in str(guidance_append).splitlines()
             if ln.replace("[", "").replace("]", "").strip()]
    hit_lines = 0
    for ln in lines:
        grams = _bigrams(ln.replace("[经验指导] ", "").replace(
            "[验证要求] ", "").replace("[避免] ", ""))
        hit_ratio = (len(grams & resp_grams) / max(1, len(grams))
                     if grams else 0.0)
        if hit_ratio >= 0.2:
            hit_lines += 1
    if hit_lines >= max(1, len(lines) // 2):
        return {"adopted": True,
                "why": f"回复体现指导要求（{hit_lines}/{len(lines)} 行命中）"}
    return {"adopted": False,
            "why": "回复未体现指导要求（Agent 未采纳——如实记录，"
                   "不虚构行动适应成功）"}


# ══ M3.3：Action Outcome Learning ═════════════════════════════════
# 四维严格分离：adoption（Agent 声明级）/ execution（台账观测级）/
# outcome（结果观测级）/ attribution（关联性，不宣称因果）。
# 逐 guidance 行判定（不用总 verdict 掩盖差异）。


def evaluate_action_outcome(*, action_adaptation: dict = None,
                            report: dict = None, task_eval: dict = None,
                            agent_response: str = "", task_id: str = "",
                            evidence_list: list = None) -> dict:
    """行动指导的四维效果评价（纯规则、零 LLM）。

    action_adaptation = M3.2 登记的 {action_guidance/…/adopted: None}
    report            = TaskLoop.report()（客观观测）
    task_eval         = evaluate_task_outcome 结果（verdict/…）
    返回 {guidance_lines: [{line, adoption, execution, outcome, effect,
          epistemic}...], adoption_status, execution_status,
          outcome_status, attribution, guidance_effect, feedback,
          evidence_refs}
    认识论约束（绝不自动成立）：采纳≠执行≠有效≠因果。"""
    action_adaptation = action_adaptation or {}
    report = report or {}
    status = str(report.get("status") or "unknown")
    claims_ok = bool(report.get("claims_vs_evidence"))
    met = int(report.get("met_by_observation") or 0)
    goals = int(report.get("goals") or 0)
    steps = int(report.get("steps") or 0)
    resp = str(agent_response or "")

    guidance_lines = [ln.strip() for ln in
                      str(action_adaptation.get("guidance_append") or "")
                      .splitlines() if ln.strip()]
    adoption = judge_adopted(
        action_adaptation.get("guidance_append") or "", agent_response)

    # execution：TaskLoop 台账有执行记录 → observed；否则 unverified
    execution_status = "taskloop_observed" if steps > 0 else "unverified"

    # outcome：结果观测级
    if status == "completed" and claims_ok:
        outcome_status = "achieved_verified"
    elif status == "completed":
        outcome_status = "achieved_unverified"
    elif status == "partial":
        outcome_status = "partial"
    elif status in ("blocked", "error"):
        outcome_status = "failed"
    else:
        outcome_status = "unknown"

    # 逐 guidance 行判定
    line_results = []
    for ln in guidance_lines:
        is_check = any(w in ln for w in ("重新确认", "排查", "检查", "确认"))
        is_verify = any(w in ln for w in ("验证", "证据", "可核验", "测试"))
        is_avoid = "避免" in ln
        epistemic = "haru_judgment"
        if is_check:
            if outcome_status == "achieved_verified":
                effect, epistemic = "supported", "observed"
            elif outcome_status in ("failed",):
                effect, epistemic = "unresolved", "inferred"
            else:
                effect, epistemic = "unresolved", "inferred"
        elif is_verify:
            if outcome_status == "achieved_verified" and claims_ok:
                effect, epistemic = "unresolved", "agent_claimed"
                # 验证类要求由 Agent 执行——其声明不构成独立证据
            else:
                effect, epistemic = "unresolved", "inferred"
        elif is_avoid:
            effect = "supported" if outcome_status == "achieved_verified" \
                else "unresolved"
            epistemic = "inferred"
        else:
            effect, epistemic = "unresolved", "inferred"
        line_results.append({"line": ln[:100], "effect": effect,
                             "epistemic": epistemic,
                             "evidence_refs": [ev["evidence_id"]
                                               for ev in (evidence_list or [])
                                               if ev["source"] in
                                               ("host_observed",
                                                "externally_observed")]})

    eff_n = sum(1 for r in line_results if r["effect"] == "supported")
    if line_results and eff_n == len(line_results):
        guidance_effect = "effective"
    elif eff_n > 0:
        guidance_effect = "mixed"
    elif line_results and outcome_status in ("failed", "unknown"):
        guidance_effect = "unresolved"
    else:
        guidance_effect = "ineffective" if outcome_status in (
            "achieved_verified",) else "unresolved"

    # attribution：无对照实验 → 只能关联性（不宣称因果）
    attribution = ("correlational" if guidance_effect == "effective"
                   and outcome_status == "achieved_verified"
                   else "insufficient")

    parts = []
    if eff_n:
        parts.append(f"{eff_n}/{len(line_results)} 条指导获得行动级支持")
    failed_n = sum(1 for r in line_results if r["effect"] != "supported")
    if failed_n:
        parts.append(f"{failed_n} 条无法确定或未达预期")
    if not line_results:
        parts.append("无行动指导可评价")
    feedback = "；".join(parts) or "无评价"

    return {"guidance_lines": line_results,
            "adoption_status": {"level": "agent_claimed", **adoption},
            "execution_status": {"level": execution_status,
                                 "steps": steps,
                                 "note": "TaskLoop 台账观测级" if steps
                                         else "无独立执行记录"},
            "outcome_status": {"level": outcome_status,
                               "claims_vs_evidence": claims_ok,
                               "met": f"{met}/{goals}"},
            "attribution": attribution,
            "guidance_effect": guidance_effect,
            "feedback": feedback[:500],
            "epistemic_status": ("effective_observed"
                                 if guidance_effect == "effective"
                                 and execution_status == "taskloop_observed"
                                 else "mixed"),
            "evidence_refs": [f"taskloop_ledger:{task_id}",
                              f"steps={steps}",
                              f"claims_vs_evidence={claims_ok}"]}


def action_outcome_fields(ao: dict, task_id: str, goal: str = "") -> dict:
    """评价结果 → collab_action_outcome 节点 attrs。"""
    return {"type": "collab_action_outcome", "task_id": task_id,
            "goal": str(goal)[:200],
            "guidance_effect": ao.get("guidance_effect"),
            "attribution": ao.get("attribution"),
            "adoption_status": json.dumps(ao.get("adoption_status"),
                                          ensure_ascii=False)[:200],
            "execution_status": json.dumps(ao.get("execution_status"),
                                           ensure_ascii=False)[:120],
            "outcome_status": json.dumps(ao.get("outcome_status"),
                                         ensure_ascii=False)[:120],
            "guidance_lines": json.dumps(ao.get("guidance_lines"),
                                         ensure_ascii=False)[:600],
            "feedback": str(ao.get("feedback") or "")[:400],
            "epistemic_status": ao.get("epistemic_status"),
            "evidence_refs": ao.get("evidence_refs"),
            "source": "taskloop", "trust": "observed+judgment"}


# ══ M3.4：Execution Evidence & Guidance-Evidence Association ═════

def collect_execution_evidence(task_id, ledger_rec, full_brief,
                               agent_response, *, env_log=None):
    """从 TaskLoop 台账 + Agent 声明 + Agent 实际收到的指令采集证据。

    来源分级：
      host_observed      台账 steps_log（宿主直接观测的步骤核验）
      externally_observed Agent 实际收到的指令（Bridge 层可捕获）
      agent_claimed      final_response（Agent 自述）
    返回 evidence 列表（时间序、task_id 关联、source 标注）。"""
    evs = []
    ts_base = time.time()
    seq = 0
    # 1) Agent 实际收到的指令（externally_observed——Bridge 可捕获）
    if str(full_brief or "").strip():
        evs.append({"evidence_id": f"ev_{task_id}_{seq}", "task_id": task_id,
                    "source": "externally_observed",
                    "event_type": "agent_instruction",
                    "action": "receive_instruction",
                    "target": "Agent",
                    "result": str(full_brief)[:200], "exit_code": None,
                    "timestamp": ts_base, "guidance_refs": [],
                    "epistemic_status": "externally_observed",
                    "raw_ref": None})
        seq += 1
    # 2) TaskLoop 台账 steps_log（host_observed）
    for entry in (ledger_rec or {}).get("steps_log") or []:
        evs.append({
            "evidence_id": f"ev_{task_id}_{seq}", "task_id": task_id,
            "source": "host_observed",
            "event_type": "task_step",
            "action": str(entry.get("action") or ""),
            "target": json.dumps(entry.get("args") or {},
                                 ensure_ascii=False)[:120],
            "result": (f"verified={entry.get('verified')} "
                       f"env_ok={entry.get('env_ok')}"),
            "exit_code": None, "timestamp": entry.get("ts"),
            "guidance_refs": [], "epistemic_status": "host_observed",
            "raw_ref": json.dumps(entry, ensure_ascii=False)[:120]})
        seq += 1
    # 3) Agent final_response（agent_claimed）
    if str(agent_response or "").strip():
        evs.append({"evidence_id": f"ev_{task_id}_{seq}", "task_id": task_id,
                    "source": "agent_claimed", "event_type": "agent_claim",
                    "action": "report_result", "target": "FAS",
                    "result": str(agent_response)[:200], "exit_code": None,
                    "timestamp": ts_base, "guidance_refs": [],
                    "epistemic_status": "agent_claimed", "raw_ref": None})
        seq += 1
    # 4) env 审计留痕（env_log——AgentTaskEnv.log）
    for entry in (env_log or []):
        evs.append({"evidence_id": f"ev_{task_id}_{seq}", "task_id": task_id,
                    "source": "externally_observed",
                    "event_type": "task_state",
                    "action": str(entry.get("action") or ""),
                    "target": str(entry.get("conversation_id") or ""),
                    "result": str(entry.get("reason") or ""),
                    "exit_code": None, "timestamp": ts_base,
                    "guidance_refs": [], "epistemic_status": "host_observed",
                    "raw_ref": None})
        seq += 1
    return evs


def associate_guidance_evidence(guidance_lines, evidence_list):
    """逐 guidance 行关联执行证据（2-gram 词面 + 语义类型匹配）。

    返回 [{line, evidence_refs, execution_status}]——execution_status
    ∈ executed/partially_executed/not_observed/unverifiable/
    contradicted/not_applicable。无证据≠没有执行（如实标注）。"""
    out = []
    for ln in guidance_lines:
        text = str(ln.get("line") or ln.get("guidance") or "")
        grams = _bigrams(text)
        refs, matched = [], []
        for ev in evidence_list:
            ev_text = " ".join(str(ev.get(k) or "") for k in
                               ("action", "target", "result"))
            ev_grams = _bigrams(ev_text)
            inter = grams & ev_grams
            if inter and len(inter) >= max(1, len(grams) // 3):
                refs.append(ev["evidence_id"])
                matched.append(ev)
        if not refs:
            # 尝试 event_type 匹配（检查类→task_step；验证类→agent_claim）
            is_check = any(w in text for w in ("确认", "检查", "排查"))
            is_verify = any(w in text for w in ("验证", "证据", "测试"))
            for ev in evidence_list:
                if is_check and ev["event_type"] == "task_step":
                    refs.append(ev["evidence_id"])
                elif is_verify and ev["event_type"] == "agent_claim":
                    refs.append(ev["evidence_id"])
        if refs:
            has_host = any(ev["source"] == "host_observed"
                           for ev in evidence_list
                           if ev["evidence_id"] in refs)
            if has_host and len(refs) >= 2:
                status = "executed"
            elif has_host:
                status = "partially_executed"
            else:
                status = "unverifiable"
        else:
            status = "not_observed"
        out.append({**ln, "evidence_refs": refs,
                    "execution_status": status})
    return out


def judge_guidance_execution_status(line_status_list):
    """聚合逐行 execution_status → 总体判定。"""
    statuses = [x.get("execution_status") for x in line_status_list]
    if not statuses:
        return "not_applicable"
    if all(s == "executed" for s in statuses):
        return "executed"
    if all(s in ("not_observed", "unverifiable") for s in statuses):
        return "not_observed"
    if any(s == "executed" for s in statuses) and             any(s in ("not_observed", "unverifiable") for s in statuses):
        return "partially_executed"
    if any(s == "executed" for s in statuses):
        return "partially_executed"
    return "not_observed"
