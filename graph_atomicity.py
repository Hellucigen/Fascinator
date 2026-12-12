# -*- coding: utf-8 -*-
"""graph_atomicity：语义空间非原子节点审计与安全拆分（2026-11-11）。

三类处置（审计输出 plan，执行器落盘）：
  keep_compound  合法复合名（官方作品名冒号/系统内部命名惯例）——登记
                 理由并打 atomic_review 标记，防未来审计误报；
  rename         前缀污染（"概念:愤怒"→"愤怒"）——走 rename_node 安全
                 序列（nodes 键迁移+out/in 索引重挂，自环边依赖其固定
                 两步——沿用不改），alias 记原名；
  split          真复合/事件式/超长标题——拆原子概念+关系边，原节点
                 降级为记录（atomic_alias+split_from 标记），涉及/相关
                 类入边重挂到主原子，证据（evidence 字段）随迁。

幂等：任何处置过的节点带 split_from 或 atomic_review 标记，二跑零变更。
fail-safe：信息不足（事件无主体、超长名无可识别核心实体）→ 保留原状
并标 insufficient，不强行制造错误原子。
"""
import json
import logging
import re

logger = logging.getLogger("graph_atomicity")

EVENT_VERBS = ("发布", "更新", "公布", "上线", "发售", "推出", "公开")
SYSTEM_PREFIXES = ("变化:", "操作:", "obs:")     # 程序性/认知系统命名惯例

# 人工裁定白名单（2026-11-11 审计）：冒号是作品名/专有名命名惯例，
# 拆分反而是语义错误。key 为节点 id 原文。
KEEP_COMPOUND = {
    "明日方舟：终末地", "《夜幕之下》活动版本PV：幸福无罪论", "黑神话：钟馗",
    "牧场物语：特拉迪亚的回响", "恶魔城：贝尔蒙特的诅咒", "使命召唤23：现代战争4",
    "战役1：狂乱", "战役2：寒冬", "使命召唤：现代战争 4", "塞尔达传说：时之笛重制版",
    "Starcraft: Ashfall", "使命召唤：黑色行动", "魔兽世界：无限", "洛克王国：世界",
    "战术小队：破晓攻势", "塞尔达传说：王国之泪",
}


# 泛词黑名单：事件式主体是通用名词（发布会/音效/节奏）= 无具体主体，
# 拆出来是语义噪音。2026-11-11 apply 前自检实锤 3 例。
GENERIC_SUBJECTS = {"发布会", "音效", "节奏", "视频", "版本", "更新"}


def _is_split(n):
    ea = n.extra_attrs or {}
    return bool(ea.get("split_from") or ea.get("atomic_review"))


def audit_semantic_nodes(kg):
    """审计语义空间非原子节点 → 处置方案列表。
    每项 {"id", "kind": keep_compound|rename|split|insufficient, "detail",
    "plan": {...}}。幂等：已处置节点跳过。"""
    plans = []
    with kg._lock:
        for nid, n in list(kg.nodes.items()):
            if n.graph_space != "semantic":
                continue
            if nid.startswith(("PTCG", "时点_")):
                continue
            if _is_split(n):
                continue
            if (nid in KEEP_COMPOUND or nid.startswith(SYSTEM_PREFIXES)
                    or any(k in nid for k in KEEP_COMPOUND)):
                plans.append({"id": nid, "kind": "keep_compound",
                              "detail": "官方作品名/系统命名惯例，拆分=语义错误",
                              "plan": None})
                continue
            if re.match(r"^概念[:：]", nid):
                core = re.split(r"^概念[:：]", nid, 1)[1].strip()
                if 1 <= len(core) <= 24:
                    plans.append({"id": nid, "kind": "rename",
                                  "detail": f"前缀污染 → '{core}'",
                                  "plan": {"rename_to": core}})
                continue
            # 事件式：动词在名字里
            if any(v in nid for v in EVENT_VERBS) and len(nid) >= 4:
                ent = _extract_core_entity(kg, nid)
                if ent and ent in GENERIC_SUBJECTS:
                    ent = None                       # 泛词主体=无主体
                if ent:
                    verb = next(v for v in EVENT_VERBS if v in nid)
                    rest = nid.replace(verb, " ", 1).strip()
                    rest = rest.replace(ent, " ", 1).strip(" 　的与和并")
                    plans.append({"id": nid, "kind": "split",
                                  "detail": f"事件式：主体='{ent}' 动词='{verb}'",
                                  "plan": {"entity": ent, "verb": verb,
                                           "object": rest[:20]}})
                else:
                    plans.append({"id": nid, "kind": "insufficient",
                                  "detail": "事件式但无主体可拆，保留原状",
                                  "plan": None})
                continue
            if len(nid) > 24:
                ent = _extract_core_entity(kg, nid)
                if ent:
                    plans.append({"id": nid, "kind": "split",
                                  "detail": f"超长名核心实体='{ent}'",
                                  "plan": {"entity": ent}})
                else:
                    plans.append({"id": nid, "kind": "insufficient",
                                  "detail": "超长名无可识别核心实体，保留",
                                  "plan": None})
                continue
            # 冒号复合（非作品名白名单、非系统前缀）：A：B → A、B
            if "：" in nid or ":" in nid:
                parts = [p.strip() for p in re.split(r"[：:]", nid, 1)
                         if p.strip()]
                if len(parts) == 2 and all(1 <= len(p) <= 20 for p in parts):
                    plans.append({"id": nid, "kind": "split",
                                  "detail": f"复合名 → {parts}",
                                  "plan": {"atoms": parts}})
                continue
    return plans


def _extract_core_entity(kg, text):
    """超长名/事件名中找出图中**已存在**的实体名（最长匹配）。
    找不到 → None（fail-safe 保留原状，不造新词）。"""
    best = None
    with kg._lock:
        for known in kg.nodes:
            if known == text:
                continue                     # 排除自身：否则任何节点都"匹配自己"
            if (len(known) >= 2 and known in text
                    and kg.nodes[known].graph_space == "semantic"
                    and (best is None or len(known) > len(best))):
                best = known
    return best


def apply_plan(kg, p):
    """执行单个处置。返回描述串；全程幂等（再跑直接 skip）。"""
    nid, kind, plan = p["id"], p["kind"], p["plan"]
    n = kg.nodes.get(nid)
    if n is None or _is_split(n):
        return f"skip {nid}（已处置/不存在）"
    ea = n.extra_attrs = n.extra_attrs or {}
    evidence = ea.get("evidence")

    if kind == "keep_compound":
        ea["atomic_review"] = "keep_compound"
        ea["atomic_reason"] = p["detail"]
        return f"keep_compound {nid}"

    if kind == "rename":
        new = plan["rename_to"]
        if kg.get_node(new) is not None and new != nid:
            # 目标名已存在 → 不改名，合并：入边由调用方按"涉及"重挂过吗？
            # 保守：标记不处理，报告里说明
            ea["atomic_review"] = "rename_conflict"
            return f"rename_conflict {nid} → {new} 已存在，保留原状"
        ok = kg.rename_node(nid, new)
        if not ok:
            return f"rename_failed {nid}"
        m = kg.nodes[new]
        mea = m.extra_attrs = m.extra_attrs or {}
        mea["split_from"] = nid          # 幂等标记（原名）
        mea["atomic_review"] = "renamed"
        mea.setdefault("alias", []).append(nid)
        if evidence:
            mea["evidence"] = evidence   # 证据随迁
        return f"renamed {nid} → {new}"

    if kind == "split":
        # 原节点降级为记录：标 split_from（自身），必要时挪出 semantic
        ea["split_from"] = nid
        ea["atomic_review"] = "split"
        created = []
        if plan.get("atoms"):
            atoms = plan["atoms"]
            ea["atomic_alias"] = atoms
            for a in atoms:
                if kg.get_node(a) is None:
                    kg.add_node(_mk_semantic(a, nid, evidence))
                created.append(a)
            # 可达性：复合记录 → 原子（涉及）
            for a in atoms:
                _ensure_edge(kg, nid, a, "涉及", 0.6)
            # 入边重挂：指向复合的 涉及/相关 类边改指主原子（atoms[0]）
            main = atoms[0]
            for e in list(kg.get_in_edges(nid)):
                if e.relation in ("涉及", "相关") and e.src != main:
                    w = e.weight
                    src = e.src
                    kg.remove_edge(src, e.dst, e.relation)
                    _ensure_edge(kg, src, main, "涉及", w if w else 0.5)
            for a in atoms:
                if evidence:
                    an = kg.nodes.get(a)
                    anea = an.extra_attrs = an.extra_attrs or {}
                    anea.setdefault("evidence", evidence)
        elif plan.get("entity"):
            ent = plan["entity"]
            if kg.get_node(ent) is None:
                kg.add_node(_mk_semantic(ent, nid, evidence))
            created.append(ent)
            ea["atomic_alias"] = [ent]
            _ensure_edge(kg, ent, nid, "涉及", 0.6)     # 实体→事件记录
            verb = plan.get("verb")
            obj = plan.get("object")
            if verb and obj and kg.get_node(obj) is None:
                kg.add_node(_mk_semantic(obj, nid, evidence))
                _ensure_edge(kg, ent, obj, verb, 0.7)
                created.append(obj)
            if evidence:
                en = kg.nodes.get(ent)
                enea = en.extra_attrs = en.extra_attrs or {}
                enea.setdefault("evidence", evidence)
        return f"split {nid} → {created}"
    if kind == "insufficient":
        # fail-safe 保留原状：登记复核标记（非错误，是审计的明确建议）
        ea["atomic_review"] = "insufficient"
        return f"keep insufficient {nid}（信息不足，保留原状）"
    return f"unknown kind {kind}"


def _mk_semantic(name, split_from, evidence):
    from graph_model import Node
    ea = {"split_from": split_from, "atomic_review": "created"}
    if evidence:
        ea["evidence"] = evidence
    return Node(id=name, graph_space="semantic", activation=0.5,
                extra_attrs=ea)


def _ensure_edge(kg, src, dst, relation, weight):
    from graph_model import Edge
    if src == dst:
        return
    for e in kg.get_out_edges(src):
        if e.dst == dst and e.relation == relation:
            return
    kg.add_edge(Edge(src=src, dst=dst, relation=relation, weight=weight))
