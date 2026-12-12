# -*- coding: utf-8 -*-
"""dialogue_sediment — 对话陈述的认识论分类与信念沉淀桥（ABR-2）。

解决 ABR-1 发现的断链：对话回合的 extract_assertion_graph 产物只落
情景参与边，从不与既有事实边冲突检测，口语矛盾永远到不了修正管线。

设计原则（任务书 §四）：
  · 不把所有对话抽取交给 grow_from_text——先分类，只沉淀**该沉淀的**
  · 保守优先：语义识别不足时标记不确定，不强行修正
  · 修订全程走 belief_revision（版本化不覆盖，历史可追溯）
  · 每条分类与处置写事件日志（cat=auto）

认识论分类（规则保守版，§二）：
  current_state   当前状态陈述（已经/现在/不再/不…了/其实）→ 可修订旧判断
  correction      对旧信息的纠正（说错了/不是这样的/取消了）→ 同上
  historical      过去事实（以前/去年/过去）→ 只记录，不修订当前判断
  uncertain       不确定（好像/可能/大概/也许/说不定）→ 挂 uncertain 标记
  conditional     条件表达（如果/要是/假如 开头的从句）→ 不沉淀为事实
  opinion         主观意见（我觉得/我认为/感觉）→ 挂 subjective 标记
  plain           其余（默认按来源=user 的一般陈述处理）
"""
import json
import re
import time

from graph_model import Edge

from graph_model import Edge

# 当前状态/纠正意图标记
_CURRENT_MARKS = ("现在", "已经不", "不再", "再也不", "已经改", "其实",
                  "实际上", "说错了", "不是这样", "取消了", "换成了",
                  "不玩", "不搞", "不做", "不用了", "戒了",
                  "已经属于", "变成了", "成了", "已经属于了")
# 过去时标记
_HISTORICAL_MARKS = ("以前", "去年", "去年", "过去", "当时", "那时候",
                     "之前", "曾经")
# 不确定标记
_UNCERTAIN_MARKS = ("好像", "可能", "大概", "也许", "说不定", "似乎",
                    "我猜", "不确定", "记不清")
# 条件标记（从句级）
_CONDITIONAL_MARKS = ("如果", "要是", "假如", "万一", "只要")
# 主观意见标记
_OPINION_MARKS = ("我觉得", "我认为", "我感觉", "在我看来", "我觉得吧")
# 事实可沉淀关系（与 belief_revision._FACT_RELS 对齐 + 常用判断词）
FACT_RELS = ("类型", "属于", "定义", "是", "叫", "means")

_FACT_RELS_TUP = ("类型", "属于", "定义")


def classify_statement(text: str, edges: list, assertion_type: str) -> dict:
    """对一轮陈述做认识论分类。

    返回 {"kind": ..., "tense": ...|None, "certainty": ...,
          "negate_object": ...|None, "fact_edges": [...], "opinion": bool}
    规则保守：多标记并存时按 current_state > correction > conditional >
    uncertain > historical > opinion > plain 取优先级。
    """
    t = str(text or "")
    has_cur = any(m in t for m in _CURRENT_MARKS)
    has_neg_fix = any(m in t for m in ("说错了", "不是这样", "其实不是",
                                       "取消了", "搞错了"))
    has_hist = any(m in t for m in _HISTORICAL_MARKS)
    has_unc = any(m in t for m in _UNCERTAIN_MARKS)
    has_cond = any(m in t for m in _CONDITIONAL_MARKS)
    has_op = any(m in t for m in _OPINION_MARKS)

    if has_cond and not has_cur:
        kind = "conditional"
    elif has_cur and has_unc:
        kind = "uncertain_current"        # 「好像已经很久没玩了」
    elif has_cur and has_neg_fix:
        kind = "correction"
    elif has_cur:
        kind = "current_state"
    elif has_unc:
        kind = "uncertain"
    elif has_hist and not has_cur:
        kind = "historical"
    elif has_op:
        kind = "opinion"
    else:
        kind = "plain"
    # 时态指向
    tense = ("past" if has_hist else
             "present" if has_cur else
             None)
    certainty = ("uncertain" if has_unc else
                 "definite" if kind in ("current_state", "correction",
                                        "historical") else None)
    return {"kind": kind, "tense": tense, "certainty": certainty,
            "assertion_type": assertion_type}


def fact_capable_edges(edges: list) -> list:
    """从抽取草稿边里筛出可作事实沉淀的（事实关系词）。"""
    out = []
    for e in edges or []:
        rel = str(e.get("type", e.get("relation", ""))).strip()
        if rel in _FACT_RELS_TUP or rel in FACT_RELS:
            out.append(e)
    return out


def sediment_dialogue_beliefs(kg, text: str, memory_draft: dict,
                              exp_node_id: str, logger=None,
                              semantic_match=None) -> dict:
    """对话信念沉淀入口：分类 → 路由 → belief_revision / 标记。

    只处理**事实可沉淀**的边（类型/属于/定义）；参与/涉及/引发等
    情景边由既有管线负责（_auto_consolidate 已落图）。
    返回 {"kind": ..., "revisions": [...], "opinions": [...],
          "uncertain": [...], "skipped": [...]}
    """
    import belief_revision as BR

    if not memory_draft:
        return {}
    kind_info = classify_statement(
        text, memory_draft.get("edges") or [],
        memory_draft.get("assertion_type", "episodic"))
    kind = kind_info["kind"]
    out = {"kind": kind, "revisions": [], "opinions": [],
           "uncertain": [], "skipped": []}

    fact_edges = fact_capable_edges(memory_draft.get("edges") or [])
    # 记录时间（recorded_time）
    recorded = time.strftime("%Y/%m/%d %H:%M:%S")

    if kind in ("conditional",):
        for e in fact_edges:
            out["skipped"].append({"edge": e, "why": "条件表达不沉淀为事实"})
        if logger:
            logger.info("[DialogueSediment] 条件表达：不沉淀事实（%d 条候选跳过）",
                        len(out["skipped"]))
        return out

    if kind in ("uncertain", "uncertain_current"):
        # 不确定陈述：挂 uncertain 标记到相关概念节点（不生成事实边）
        for e in fact_edges:
            x = str(e.get("src", "")).strip()
            xn = kg.nodes.get(x) if x else None
            if xn is not None:
                xa = xn.extra_attrs if isinstance(xn.extra_attrs, dict) else {}
                ua = xa.setdefault("uncertain_statements", [])
                ua.append({"text": str(text)[:120], "recorded": recorded,
                           "exp": exp_node_id})
                xn.extra_attrs = xa
                out["uncertain"].append({"node": x, "text": str(text)[:80]})
        if logger:
            logger.info("[DialogueSediment] 不确定陈述：已挂标记（%d 条），"
                        "不生成确定事实", len(out["uncertain"]))
        return out

    if kind == "opinion" and not fact_edges:
        out["opinions"].append({"text": str(text)[:120], "source": "user",
                                "subjective": True})
        return out

    # current_state / correction / historical / plain：事实边走 belief_revision
    for e in fact_edges:
        x = str(e.get("src", "")).strip()
        y_new = str(e.get("dst", "")).strip()
        rel = str(e.get("type", e.get("relation", ""))).strip()
        if not x or not y_new:
            continue
        # 名称归并由调用方（consolidate）已完成；此处直接判
        if x not in kg.nodes:
            continue
        # current_state 的否定对象：新陈述是否定旧状态（y_new 描述新状态）
        # belief_revision 处理同对象不同判断；历史陈述只并入不修订——
        # 由其 30 天演化判据自然处理。
        r = BR.detect_and_revise(kg, x, rel, y_new, exp_node_id)
        verdict = r.get("verdict")
        detail = {"kind": kind, "triple": f"{x}|{rel}|{y_new}",
                  "verdict": verdict, "detail": r.get("detail", "")}
        # ABR-2-PROD：无论哪种 verdict，都把认识论分类写到**目标边**上——
        # 旧实现只在 fact_edge_created 路径写 kind，supersede/versioned
        # 路径由 detect_and_revise 改写 nea 后丢失 kind（专项检查 1 实锤）。
        _tgt_ea = kg.get_edge(x, y_new, rel)
        if _tgt_ea is not None:
            _tea = _tgt_ea.extra_attrs if isinstance(
                _tgt_ea.extra_attrs, dict) else {}
            _tea["kind"] = kind
            _tea["recorded"] = recorded
            _tea.setdefault("evidence", [])
            if exp_node_id not in _tea["evidence"]:
                _tea["evidence"] = sorted(set(_tea["evidence"]) | {exp_node_id})
            _tgt_ea.extra_attrs = _tea
        if verdict in ("none",):
            # 无既有判断 → 新建事实边（claim=user，来源=用户直接陈述）
            if kg.get_edge(x, y_new, rel) is None:
                ne = Edge(src=x, dst=y_new, relation=rel, weight=0.6)
                ne.extra_attrs = {"evidence": [exp_node_id], "source": "user",
                                  "claim": "user", "recorded": recorded,
                                  "kind": kind}
                kg.add_edge(ne)
                detail["action"] = "fact_edge_created"
        elif verdict == "support":
            detail["action"] = "merged"     # 佐证已并入旧边
        elif verdict in ("supersede", "versioned"):
            detail["action"] = "revised"    # 旧判断已转历史版本
        elif verdict == "kept_unresolved":
            detail["action"] = "conflict_kept"
        out["revisions"].append(detail)
        if logger:
            logger.info("[DialogueSediment] %s | %s | %s → %s (%s)",
                        kind, x, y_new, verdict, detail.get("action", ""))

    # 主观意见边（非事实关系但带 我觉得 等）：挂 opinion 标记到 dst 节点
    if kind == "opinion":
        for e in memory_draft.get("edges") or []:
            d = str(e.get("dst", "")).strip()
            dn = kg.nodes.get(d) if d else None
            if dn is not None:
                da = dn.extra_attrs if isinstance(dn.extra_attrs, dict) else {}
                oa = da.setdefault("user_opinions", [])
                oa.append({"text": str(text)[:120], "recorded": recorded,
                           "exp": exp_node_id})
                dn.extra_attrs = da
                out["opinions"].append({"node": d})
    return out
