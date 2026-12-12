# -*- coding: utf-8 -*-
"""belief_revision —— 证据加权的观点修订（2026-11-12 认知发展 P2）。

职责：当 sediment 沉淀的新事实与既有事实边在**同一对象同一关系**上
给出不同判断时，识别冲突 → 证据加权评估 → 三种处置（佐证合并/版本
演化/修订或保留），全程**版本化不覆盖**：

  旧边 superseded_by=新边键（weight 减半降权，不删除——历史观点可追溯）
  新边 revises=旧边键 + evidence=[新体验] + revision_reason
  概念节点 belief_revised_ts=now（修订信号——发酵 Delta 第六类识别源）

证据加权（复用 confidence 账本语义，不另造置信体系）：
  · 独立来源：证据以体验节点计，同体验重复=1；来源类型粗分权重
    （user 直接陈述 > browse/self_search 观察证据）
  · 旧观点强度 = Σ证据权重（封顶 2.0）
  · 新证据强度 = 单证据 × 来源权重
  · 新证据强度 > 旧观点强度 × 1.2 → 修订成立；否则冲突保留为未解决

防误判三闸（任务书 §四）：
  · 同对象：Y 旧新其一包含其一 → 佐证合并，不算冲突
  · 时间变化：新旧证据相隔 > 30 天 → 版本演化（historical），不算矛盾
  · 条件不同/判不了：保留双方 + unresolved 标记（不强行合并结论）
"""
import re
import time

from graph_model import Edge

_REVISE_TIME_GAP_S = 30 * 86400.0     # 证据相隔 30 天 = 版本演化非矛盾
_SRC_WEIGHT = {"user": 1.0, "browse": 0.6, "self_search": 0.6}
_DEFAULT_SRC_W = 0.5
_STRENGTH_RATIO = 1.2
_FACT_RELS = ("类型", "属于", "定义")                 # 新证据需超旧观点强度 20% 才修订


def _src_weight(src: str) -> float:
    s = str(src or "")
    for k, w in _SRC_WEIGHT.items():
        if s.startswith(k):
            return w
    return _DEFAULT_SRC_W


def _key(x, rel, y):
    return "%s|%s|%s" % (x, rel, y)


def _contains(a: str, b: str) -> bool:
    """同对象判定：短串被长串包含（"储能"⊂"电网储能"）或近似一致。"""
    a, b = str(a).strip(), str(b).strip()
    return (a in b or b in a) and min(len(a), len(b)) >= 2


def detect_and_revise(kg, x, rel, y_new, exp_id, now=None):
    """sediment 新事实边落成后调用：识别同对象同关系的既有判断 →
    证据加权 → 佐证合并 / 版本演化 / 修订 / 保留冲突。
    返回 {"verdict": "support|supersede|versioned|kept_unresolved|none",
          "old_edge": 键 or None, "detail": str}。"""
    now = float(now or time.time())
    x, rel, y_new = str(x), str(rel), str(y_new)
    olds = []
    # 同对象判断域（2026-11-12 修正）：收集 X 的**全部事实关系边**——
    # 同一对象的判断可能以不同关系词表达（"是"→类型 / "属于"→属于），
    # 限定同 rel 会漏掉跨关系词的佐证/冲突配对（①佐证合并实测漏配）。
    # 版本键仍带 rel（不同关系的判断是不同维度的观点，不互斥）。
    # ABR-2 幂等修复（2026-11-29）：同目标 (x,rel,y_new) 的边若已存在
    # 且**就是当前版本**（它 superseded 了旧判断）→ 本次是同陈述重观察/
    # 多路沉淀，按佐证合并处理，不得反向给它打 superseded_by（否则新旧
    # 边互相指向，账本自相矛盾——ABR-2 场景实测）。
    _reobserving = None
    for e in kg.get_out_edges(x):
        if (str(e.relation) == rel and str(e.dst) == y_new
                and (e.extra_attrs or {}).get("revises")):
            _reobserving = e
            break
    for e in kg.get_out_edges(x):
        if (str(e.relation) in _FACT_RELS and str(e.dst) != y_new
                and not (e.extra_attrs or {}).get("superseded_by")):
            olds.append(e)
    if not olds:
        if _reobserving is not None:
            ea = _reobserving.extra_attrs if isinstance(
                _reobserving.extra_attrs, dict) else {}
            ea["evidence"] = sorted(set(
                str(v) for v in (ea.get("evidence") or [])) | {str(exp_id)})
            _reobserving.extra_attrs = ea
            return {"verdict": "support", "old_edge": None,
                    "detail": "当前版本重观察：证据并入（幂等）"}
        return {"verdict": "none", "old_edge": None, "detail": ""}
    # 多条旧边时取证据最多的为主判断对象（其余照常走通用逻辑）
    olds.sort(key=lambda e: -len((e.extra_attrs or {}).get("evidence") or []))
    old = olds[0]
    y_old = str(old.dst)
    old_ea = old.extra_attrs if isinstance(old.extra_attrs, dict) else {}
    old_ev = [str(v) for v in (old_ea.get("evidence") or [])]

    # ① 同对象：包含关系 → 佐证合并（旧边收编新证据，新边移除）
    if _contains(y_old, y_new) or _contains(y_new, y_old):
        ev = set(old_ea.get("evidence") or []) | {exp_id}
        old_ea["evidence"] = sorted(ev)
        old.extra_attrs = old_ea
        _drop_edge(kg, x, rel, y_new)
        return {"verdict": "support", "old_edge": _key(x, rel, y_old),
                "detail": "同对象佐证，证据并入"}

    # ② 证据时间：新旧相隔 > 30 天 → 版本演化（情况变了，不是矛盾）
    # 2026-11-12 P2 加固：演化判据改用**最近证据时间**（max）——旧观点
    # 若在近期仍有证据补充，说明观察连续，距新证据近 → 不算演化（此前
    # 用最早证据会把"持续被补充的旧观点"整体卷入演化，错误覆盖其最新
    # 形态）。旧观点历史有效性完整保留。
    new_ts = _exp_time(kg, exp_id) or now
    old_ts_max = max((_exp_time(kg, v) or 0.0) for v in old_ev) \
        if old_ev else 0.0
    if (new_ts - old_ts_max) > _REVISE_TIME_GAP_S:
        _mark_superseded(old, _key(x, rel, y_new),
                         reason="时间演化（证据相隔>30天）")
        old.weight = round(float(old.weight or 0.5) * 0.5, 3)
        _xn = kg.nodes.get(x)
        if _xn is not None:
            _xa = _xn.extra_attrs if isinstance(_xn.extra_attrs, dict) else {}
            _xa["belief_revised_ts"] = now      # 修订信号（发酵 Delta 源）
            _xn.extra_attrs = _xa
        # 版本演化同样沿链继承全历史证据（追溯完整性，P2 加固）
        nea = _edge_ea(kg, x, rel, y_new)
        if nea:
            _inh = set(str(v) for v in (old_ea.get("evidence") or []))
            _inh.update(str(v)
                        for v in (old_ea.get("supersedes_evidence") or []))
            nea["supersedes_evidence"] = sorted(_inh)
            e_new = kg.get_edge(x, rel, y_new)
            if e_new is not None and isinstance(e_new.extra_attrs, dict):
                e_new.extra_attrs = nea
        return {"verdict": "versioned", "old_edge": _key(x, rel, y_old),
                "detail": "时间演化：旧判断转入历史版本"}

    # ③ 证据加权：独立来源计数
    old_strength = 0.0
    seen_src = set()
    for v in old_ev:
        en = kg.get_node(v)
        src = str((en.extra_attrs or {}).get("source") or "") if en else ""
        w = _src_weight(src)
        if src and src not in seen_src:
            old_strength += w
            seen_src.add(src)
        elif not src:
            old_strength += _DEFAULT_SRC_W
    old_strength = min(2.0, old_strength)
    en = kg.get_node(exp_id)
    new_src = str((en.extra_attrs or {}).get("source") or "") if en else ""
    new_strength = _src_weight(new_src)

    if new_strength > old_strength * _STRENGTH_RATIO:
        # ④ 修订成立：旧观点转历史，新观点带修订溯源
        _mark_superseded(old, _key(x, rel, y_new),
                         reason="更强独立证据（%.2f>%.2f×%.1f）"
                                % (new_strength, old_strength,
                                   _STRENGTH_RATIO))
        old.weight = round(float(old.weight or 0.5) * 0.5, 3)
        nea = _edge_ea(kg, x, rel, y_new)
        nea["revises"] = _key(x, rel, y_old)
        nea["revision_reason"] = "更强独立证据"
        # 继承证据沿链收集（2026-11-12 P2 加固）：A→B→C 多轮修订时
        # C 的 supersedes_evidence 必须含 A 的历史证据——否则链中段证据
        # 从追溯视图消失。集合去重（同体验不重复计数）。
        _inh = set(str(v) for v in (old_ea.get("evidence") or []))
        _inh.update(str(v) for v in (old_ea.get("supersedes_evidence") or []))
        nea["supersedes_evidence"] = sorted(_inh)
        _xn = kg.nodes.get(x)
        if _xn is not None:
            _xa = _xn.extra_attrs if isinstance(_xn.extra_attrs, dict) else {}
            _xa["belief_revised_ts"] = now
            _xn.extra_attrs = _xa
        return {"verdict": "supersede", "old_edge": _key(x, rel, y_old),
                "detail": "新证据更强，观点修订（旧观点转历史）"}

    # ⑤ 证据不足/判不了：保留原观点，新边标记让位 + 未解决冲突留档
    nea = _edge_ea(kg, x, rel, y_new)
    nea["superseded_by"] = _key(x, rel, y_old)
    nea["unresolved_conflict"] = {
        "with": _key(x, rel, y_old),
        "old_strength": round(old_strength, 2),
        "new_strength": round(new_strength, 2),
        "status": "unresolved", "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    nea["weight"] = round(float(nea.get("weight") or 0.5) * 0.5, 3)
    return {"verdict": "kept_unresolved",
            "old_edge": _key(x, rel, y_old),
            "detail": "新旧证据均不足压倒对方 → 保留原观点，冲突留档"}


def _edge_ea(kg, x, rel, y):
    e = kg.get_edge(x, y, rel)
    if e is None:
        return {}
    ea = e.extra_attrs if isinstance(e.extra_attrs, dict) else {}
    return ea


def _mark_superseded(edge, new_key, reason):
    ea = edge.extra_attrs if isinstance(edge.extra_attrs, dict) else {}
    ea["superseded_by"] = new_key
    ea["superseded_reason"] = reason
    ea["superseded_ts"] = time.strftime("%Y-%m-%d %H:%M:%S")
    edge.extra_attrs = ea


def _drop_edge(kg, x, rel, y):
    e = kg.get_edge(x, y, rel)
    if e is None:
        return
    ea = e.extra_attrs if isinstance(e.extra_attrs, dict) else {}
    ea["merged_into"] = _key(x, rel, y)
    kg.remove_edge(x, y, rel)


def _exp_time(kg, exp_id):
    import datetime as _dt
    n = kg.get_node(exp_id)
    if n is None:
        return None
    raw = str(getattr(n, "created", "") or
              (n.extra_attrs or {}).get("created") or "")
    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M:%S"):
        try:
            return _dt.datetime.strptime(
                raw.replace("/", "-"), fmt).timestamp()
        except ValueError:
            continue
    return None
