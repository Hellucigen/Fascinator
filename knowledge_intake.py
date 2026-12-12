# -*- coding: utf-8 -*-
"""knowledge_intake：新知识的抽取治理管线（2026-11-11，论文 2.7/3.5 的
Haru 工程版）。

解决的问题（14:32 质量审查实锤）：她"逛到了但没学会"——体验流水 83%
能挂上已有概念，17%（第一次见的新东西） rot 成死文本，下次遇到还是不
认识。本管线把 episodic 体验转化为 semantic 概念，纪律四条：

  1. 先认亲再入册：新实体先做**语义查重**（embedding sim，不是字面相等
     ——"Claude Fable" 与 "Claude Fable 5.2" 是同一物的两个说法）；
  2. 撞中=合并：只加边、抬激活、记来源，绝不建重复节点；
  3. 未撞中=新建：出生证必写出处，且**强制挂钩**——出处边（确定性）+
     最近邻初建联想边（保底生存线，weight 0.3）——孤概念=死知识，不允许；
  4. 来源投票：≥2 个独立体验提到同一概念 → conf 上调（单源经验只是
     "见过"，多源才算"知道"）。

在线不做重活：治理由低频活动（每日一次）批处理，对齐"睡眠固化"节奏。
fail-open 贯穿：LLM 抽取失败/嵌入器未就绪 → 跳过该条，绝不写半成品。
"""
import json
import logging
import re
import time

from graph_model import Node

logger = logging.getLogger("knowledge_intake")

_SIM_SAME = 0.92          # 语义查重：≥此值视为同一物的另一说法
_CONF_BASE = 0.5
_CONF_STEP = 0.15
_CONF_MAX = 0.85


def normalize(text: str) -> str:
    """实体归一：NFKC + casefold + 去首尾标点空白。轻量，不引依赖。"""
    import unicodedata
    t = unicodedata.normalize("NFKC", str(text or "")).strip().casefold()
    return re.sub(r"^[\s\-—·・.。,，、!！?？:：'\"（）()【】\[\]]+|"
                  r"[\s\-—·・.。,，、!！?？:：'\"（）()【】\[\]]+$", "", t)


def extract_entities(llm, text: str, max_n: int = 4) -> list:
    """LLM 抽取体验文本中的新实体（fail-open：失败→空表，跳过治理）。
    prompt 明确只要"具体命名物"，不要抽象情绪词（那归情感层管）。"""
    if llm is None or not (text or "").strip():
        return []
    try:
        from langchain_core.prompts import ChatPromptTemplate
        prompt = ChatPromptTemplate.from_messages([
            ("system",
             "从这段经历描述里抽取**具体命名物**（人名/作品名/产品名/"
             "游戏名/地名/专有技术名词）。只列名字本身，不要解释，不要"
             "抽象概念（情绪、感受、日常物品不算）。最多 %d 个，JSON："
             '{"entities": ["名字", ...]}。没有就给空数组。' % max_n),
            ("human", "{{x}}")], template_format="mustache")
        resp = (prompt | llm).invoke(
            {"x": str(text)[:300]})
        txt = str(getattr(resp, "content", None) or "")
        m = re.search(r"\{.*\}", txt, re.S)
        if not m:
            return []
        d = json.loads(m.group(0))
        out = []
        for e in (d.get("entities") or [])[:max_n]:
            e = normalize(e)
            if 2 <= len(e) <= 30 and e not in out:
                out.append(e)
        return out
    except Exception:                             # noqa: BLE001
        return []


def _semantic_dedup(emb_fn, name: str, kg) -> str:
    """语义查重：返回已存在的概念节点 id（同一物）或 None。
    用生产嵌入器对候选名做检索；sim≥_SIM_SAME 视为同一物。
    已有同名节点直接命中（字面先行，省嵌入）。"""
    if kg.get_node(name) is not None:
        return name
    if emb_fn is None:
        return None
    try:
        em = emb_fn()
        if em is None or not em.ready():
            return None
        for hit_id, sim in (em.search(name, top_k=3,
                                      min_similarity=_SIM_SAME) or []):
            n = kg.nodes.get(str(hit_id))
            if n is not None and n.graph_space == "semantic":
                return str(hit_id)                # 同一物：合并而非新建
    except Exception:                             # noqa: BLE001
        return None
    return None


def _add_edge(kg, src, dst, relation, weight):
    from graph_model import Edge
    if src == dst:
        return
    for e in kg.get_out_edges(src):
        if e.dst == dst and e.relation == relation:
            return                                # 幂等：已有同类边
    kg.add_edge(Edge(src=src, dst=dst, relation=relation, weight=weight))


def govern_one(kg, emb_fn, exp_node, entities) -> dict:
    """对单条体验的实体清单做治理（合并/新建/挂钩/投票）。
    返回统计 {"merged": n, "created": n}。调用方保证已持锁边界安全：
    本函数内部在 kg._lock 外做嵌入调用（不持锁做耗时操作），锁内只做
    图写。"""
    exp_id = str(exp_node.id)
    merged = created = 0
    for name in entities:
        try:
            existing = _semantic_dedup(emb_fn, name, kg)
        except Exception:                         # noqa: BLE001
            existing = None
        with kg._lock:
            if existing:
                # 合并：体验→已有概念 记"提及"边；来源投票
                _add_edge(kg, exp_id, existing, "涉及", 0.5)
                cn = kg.nodes.get(existing)
                ea = cn.extra_attrs = cn.extra_attrs or {}
                srcs = ea.setdefault("sources", [])
                if exp_id not in srcs:
                    srcs.append(exp_id)
                # 置信统一（2026-11-12）：写权威字段 node.confidence，
                # 语义数值原样（基线 0.5 + 每独立来源 0.15，封顶 0.85）
                # ——不再维护 extra_attrs["conf"] 第二账本
                cn.confidence = min(_CONF_MAX,
                                    _CONF_BASE + _CONF_STEP * len(srcs))
                cn.activation = min(3.0, float(cn.activation or 0) + 0.3)
                cn.touch()
                merged += 1
            else:
                # 新建：出生证（出处+低置信）+ 强制挂钩
                cn = Node(id=name, graph_space="semantic",
                          activation=0.8, confidence=_CONF_BASE,
                          extra_attrs={"sources": [exp_id],
                                       "first_seen": time.time()})
                if not kg.add_node(cn):
                    continue
                _add_edge(kg, exp_id, name, "涉及", 0.8)
                # 最近邻初建联想（保底生存线）：嵌入器可用时接 top2
                try:
                    em = emb_fn() if emb_fn else None
                    if em is not None and em.ready():
                        for nb_id, sim in (em.search(name, top_k=2,
                                                     min_similarity=0.55)
                                           or []):
                            nb = kg.nodes.get(str(nb_id))
                            if (nb is not None and nb.graph_space == "semantic"
                                    and str(nb_id) != name):
                                _add_edge(kg, name, str(nb_id),
                                          "相关", 0.3)
                except Exception:                 # noqa: BLE001
                    pass
                created += 1
        # 投票写在锁外（extra_attrs 引用同 dict，副作用已生效）
    exp_node.extra_attrs = exp_node.extra_attrs or {}
    exp_node.extra_attrs["governed_ts"] = time.time()
    return {"merged": merged, "created": created}


def find_ungoverned(kg, limit: int = 8) -> list:
    """找待治理体验：episodic 的 Activity_/话语_ 节点，无 governed 戳
    且无"来自/提及"语义出边（已经挂上的不重复治理）。"""
    out = []
    with kg._lock:
        for nid, n in kg.nodes.items():
            if not str(nid).startswith(("Activity_", "话语_")):
                continue
            if n.graph_space != "episodic":
                continue
            ea = n.extra_attrs or {}
            if ea.get("governed_ts"):
                continue
            if any(e.relation in ("涉及", "相关")
                   for e in kg.get_out_edges(str(nid))):
                continue
            if not str(ea.get("text") or "").strip():
                continue
            out.append(n)
            if len(out) >= limit:
                break
    return out


# ── 活动封装（注册进 ACTIVITIES；每日一批，"睡眠固化"节奏）────────
def intake_available(ctx):
    if not ctx["config"].get("activity_intake", True):
        return False, "治理开关关"
    n = len(find_ungoverned(ctx["kg"], 1))
    return (n > 0, "" if n else "无待治理体验")


def _intake_appeal(ctx, state):
    import datetime
    st = state.get("intake") or {}
    if st.get("day") == datetime.date.today().isoformat() \
            and int(st.get("batches_today", 0)) >= 2:
        return 0.0
    return 0.35


def intake_beat(ctx, state):
    import activities as _A
    import datetime
    today = datetime.date.today().isoformat()
    st = state.setdefault("intake", {})
    if st.get("day") != today:
        st["day"], st["batches_today"] = today, 0
    # 置信统一迁移（幂等）：先清旧双账本再治理（生产图实测 0 存量，
    # 此处为备份/旧快照恢复场景兜底）
    migrate_conf_ledger(ctx["kg"])
    todo = find_ungoverned(ctx["kg"], 16)
    if not todo:
        return {"done": False, "why": "nothing_to_govern"}
    llm = getattr(ctx.get("nlp"), "chat_llm", None)
    emb_fn = ctx.get("emb_fn")
    merged = created = 0
    _grew = {"facts": 0, "events": 0}
    for exp in todo:
        txt = str((exp.extra_attrs or {}).get("text") or "")
        # 知识生长接管（2026-11-21 M0 审计修复）：旧路径只抽实体建
        # 涉及/相关边——任职/辞职/发布类关系与事件全部漏掉（黄仁勋案例
        # 实锤）。grow_from_text 涵盖实体治理（别名归并+类型+查重复用）
        # 并补事实/事件层；failed 抽取时退回旧 govern_one 保底。
        # 话语_ 是用户原话：主张等级降为用户转述（不冒充外部事实）。
        claim = "user_report" if str(exp.id).startswith("话语_") \
            else "source_claim"
        try:
            import knowledge_grow as _KG
            r = _KG.grow_from_text(
                ctx["kg"], ctx.get("engine"), str(exp.id), txt,
                claim=claim,
                fuzzy_match=ctx.get("fuzzy_match"),
                semantic_match=ctx.get("semantic_match"),
                llm=llm, emb_fn=emb_fn)
            created += r.get("entities_created", 0)
            merged += r.get("entities_merged", 0)
            _grew["facts"] += r.get("facts", 0)
            _grew["events"] += r.get("events", 0)
        except Exception:                         # noqa: BLE001
            r = None
        if not r or not (r.get("entities_created") or r.get("entities_merged")
                         or r.get("facts") or r.get("events")):
            # grow 零产出：退回旧实体治理（govern_one 幂等：涉及边去重）
            ents = extract_entities(llm, txt)
            if not ents:
                exp.extra_attrs = exp.extra_attrs or {}
                exp.extra_attrs["governed_ts"] = time.time()  # 判不了也盖章
                continue
            rr = govern_one(ctx["kg"], emb_fn, exp, ents)
            merged += rr["merged"]
            created += rr["created"]
        # grow 有产出也补 governed 戳（find_ungoverned 跳过已治理的）
        exp.extra_attrs = exp.extra_attrs or {}
        exp.extra_attrs.setdefault("governed_ts", time.time())
    st["batches_today"] = int(st.get("batches_today", 0)) + 1
    st["last_ts"] = time.time()
    if merged or created or _grew["facts"] or _grew["events"]:
        _A._note_experience(
            ctx, ("整理了这阵子的经历：认出 %d 个已经知道的东西"
                  "（挂回了它们的概念上），新学了 %d 个，理清了 %d 条关系"
                  "和 %d 件事。"
                  % (merged, created, _grew["facts"],
                     _grew["events"]))[:200],
            "activity_intake", value="low")
    return {"done": True, "merged": merged, "created": created,
            "facts": _grew["facts"], "events": _grew["events"]}


ACTIVITY_SPEC = ("intake", intake_available, _intake_appeal, intake_beat)


def migrate_conf_ledger(kg):
    """双账本迁移（2026-11-12 置信统一，幂等）：旧版 govern_one 曾在
    extra_attrs["conf"] 维护第二账本——现存生产图实测 0 节点（夜间批
    修复前未跑过带账数据），本函数兜底处理备份/旧快照恢复场景。
    规则：conf 存在 → 权威字段缺省或更高写入路径语义冲突时**保守取
    低值**（不随意选高），原值移入 conf_migrated_from 追溯，删除活跃
    第二账本键。无 conf 键的节点零操作。返回迁移统计。"""
    moved = conflicts = 0
    with kg._lock:
        for n in kg.nodes.values():
            ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
            if "conf" not in ea:
                continue
            try:
                old = float(ea.pop("conf"))
            except (TypeError, ValueError):
                continue
            cur = float(n.confidence or 0.0)
            if cur <= 0.001:
                n.confidence = round(old, 3)          # 权威缺省 → 接管
            elif abs(cur - old) > 1e-6:
                n.confidence = round(min(cur, old), 3)  # 冲突 → 保守取低
                conflicts += 1
            ea["conf_migrated_from"] = old            # 追溯记录
            moved += 1
    return {"moved": moved, "conflicts": conflicts}
