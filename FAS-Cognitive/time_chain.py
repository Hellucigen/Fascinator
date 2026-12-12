# -*- coding: utf-8 -*-
"""情景时间链（任务书 2026-10-21；2026-11-12 粒度重构）。

旧行为：每个情景记忆锚一个独立时点节点（时点_<毫秒>）→ 4,297 个脚手架
节点（占全图 26%），一个桶基本只挂一件事，聚合意义为零——与人类时间
记忆的组织方式（层级：生命期→日→时段；脚本压缩；锚点插值）相反。

新行为：锚定粒度=**日×人类时段**（清晨/上午/中午/下午/傍晚/晚上/深夜/
凌晨，边界沿用 temporal_awareness 的语言常识标定）。同一（日×时段）内
的全部情景**共享一个锚**（时点_<YYYYMMDD>_<段>），时段桶不再每事一节点。
链（早于/晚于，权重随间隔）仍然有序回答"谁先谁后"，只是链上节点从
"每个情景一个"变成"每个时段一个"——4,297 → 数百，且随天数线性。

时点节点仍是**纯脚手架**：type=time_node 已注册进 is_content_scaffold 与
is_non_emitting——不进 basis/素材/气泡，不向外泵能量。

幂等：
  · 一个情景节点只锚一次（已有出向"发生于"边即跳过）——沿用；
  · consolidate_legacy_anchors 幂等（无旧式锚=无操作），可重复运行。

乱序插入：桶按 ts（时段起点）在链中切开原有 早于/晚于 对插入，链保持
有序；新旧粒度混存期间排序依据统一是 ts，不冲突。
"""
import re
import time

from graph_model import Node, Edge, now_str

_ANCHOR_PREFIX = "时点_"
# 旧式锚：时点_<13 位毫秒>（每情景一个的那批——迁移对象）
_LEGACY_ANCHOR_RE = re.compile(r"^时点_(\d{13})$")


def gap_weight(gap_s: float) -> float:
    """早于/晚于 边权：同日强连接，随间隔衰减，40h+ 落下限。
    1h≈0.90，6h≈0.88，24h≈0.84，40h→0.80……下限 0.6（跨多日仍是
    真实的先后事实，权只是弱，不是无）。上限 0.9：链边是结构而非
    语义论证，不该在扩散里压过内容边。"""
    g = max(0.0, float(gap_s))
    return round(max(0.6, min(0.9, 0.9 - (g / 86400.0) * 0.06)), 3)


def _segment(ts: float):
    """ts → (日串, 时段名, 时段起点 ts)。时段边界沿用 temporal_awareness
    的语言常识标定（清晨5-8/上午8-11/中午11-13/下午13-17/傍晚17-19/
    晚上19-23/深夜23-24/凌晨0-5）——惰性导入避免循环。"""
    import datetime as _dt
    try:
        from temporal_awareness import BUCKETS
    except Exception:                             # noqa: BLE001
        BUCKETS = [("清晨", 5, 8), ("上午", 8, 11), ("中午", 11, 13),
                   ("下午", 13, 17), ("傍晚", 17, 19), ("晚上", 19, 23),
                   ("深夜", 23, 24), ("凌晨", 0, 5)]
    d = _dt.datetime.fromtimestamp(ts)
    day = d.strftime("%Y%m%d")
    for name, a, b in BUCKETS:
        if a <= d.hour < b:
            start = d.replace(hour=a, minute=0, second=0, microsecond=0)
            return day, name, start.timestamp()
    return day, "深夜", d.replace(hour=23, minute=0, second=0,
                                  microsecond=0).timestamp()


def _anchors(kg):
    out = []
    with kg._lock:
        for n in kg.nodes.values():
            ea = n.extra_attrs or {}
            if str(ea.get("type") or "") == "time_node":
                out.append((n.id, float(ea.get("ts") or 0.0)))
    out.sort(key=lambda x: (x[1], x[0]))
    return out


def _link(kg, a, b, gap):
    """a 早于 b：建两条序边。"""
    w = gap_weight(gap)
    kg.add_edge(Edge(src=a, dst=b, relation="早于", weight=w))
    kg.add_edge(Edge(src=b, dst=a, relation="晚于", weight=w))


def _bucket_node(kg, ts: float):
    """（日×时段）锚：存在即复用，不存在则建+按 ts 接入链。
    返回 (锚id, 是否新建)。"""
    day, phase, seg_start = _segment(ts)
    aid = "%s%s_%s" % (_ANCHOR_PREFIX, day, phase)
    if kg.get_node(aid) is not None:
        return aid, False
    aids = _anchors(kg)
    with kg._lock:
        kg.add_node(Node(id=aid, weight=0.4, label="infrastructure",
                         graph_space="episodic", activation=0.0,
                         extra_attrs={"type": "time_node",
                                      "canon": "time_anchor",
                                      "ts": seg_start,
                                      "phase": phase, "day": day,
                                      "created": now_str()}))
    prev = [(i, t) for i, t in aids if t < seg_start]
    nxt = [(i, t) for i, t in aids if t > seg_start]
    p = prev[-1] if prev else None
    q = nxt[0] if nxt else None
    if p and q:
        # 切开旧序对，cur 插中间
        kg.remove_edge(p[0], q[0], "早于")
        kg.remove_edge(q[0], p[0], "晚于")
    if p:
        _link(kg, p[0], aid, seg_start - p[1])
    if q:
        _link(kg, aid, q[0], q[1] - seg_start)
    return aid, True


def anchor_episode(kg, episode_id, ts=None):
    """给情景记忆锚定（日×时段）桶。返回桶 id；None=跳过。

    同桶复用：同一（日×时段）内的第 N 个情景只加一条 发生于 边+桶计数，
    不再新建节点、不再动链——脚本压缩的时间面。
    首次调用触发一次旧式锚迁移（幂等，进程内仅一次）。"""
    n = kg.get_node(episode_id)
    if n is None:
        return None
    if ts is None:
        cre = str(getattr(n, "created", "") or
                  (n.extra_attrs or {}).get("created") or "")
        ts = _parse_ts(cre) or time.time()
    ts = float(ts)
    with kg._lock:
        if any(e.src == episode_id and str(e.relation) == "发生于"
               for e in kg.edges):
            return None
    _consolidate_once(kg)
    aid, _new = _bucket_node(kg, ts)
    kg.add_edge(Edge(src=episode_id, dst=aid, relation="发生于", weight=0.6))
    # 桶计数（观测/遗忘评分用：被越多情景共享的桶越"普通"）
    with kg._lock:
        bn = kg.get_node(aid)
        if bn is not None:
            ea = bn.extra_attrs if isinstance(bn.extra_attrs, dict) else {}
            ea["episodes"] = int(ea.get("episodes") or 0) + 1
            ea["last_episode_ts"] = ts
            bn.extra_attrs = ea
    _migrate_phase_edges(kg, episode_id, aid)
    return aid


def consolidate_legacy_anchors(kg):
    """旧式锚（时点_<毫秒>，每情景一个）→（日×时段）桶 的幂等迁移。

    ①旧锚的 发生于 边全部改指目标桶；②删旧锚（remove_node 自清邻接
    边，含链边）；③全链重排（清全部 time_node 间 早于/晚于，按 ts 重连
    ——顺手修复任何历史断链）。无旧式锚时为无操作（幂等，可重复跑）。
    返回 {"legacy_removed": N, "buckets": M}。"""
    legacy = [(nid, float((n.extra_attrs or {}).get("ts") or 0.0))
              for nid, n in kg.nodes.items()
              if _LEGACY_ANCHOR_RE.match(str(nid))
              and str((n.extra_attrs or {}).get("type") or "") == "time_node"]
    re_pointed = []
    _ep_count = {}                                # 目标桶 → 改挂经历数
    if legacy:
        with kg._lock:
            for e in list(kg.edges):
                if (str(e.relation) == "发生于"
                        and _LEGACY_ANCHOR_RE.match(str(e.dst or ""))):
                    re_pointed.append((str(e.src), str(e.dst)))
        for src, old_dst in re_pointed:
            old = kg.get_node(old_dst)
            ts0 = (float((old.extra_attrs or {}).get("ts") or 0.0)
                   if old else 0.0)
            aid, _ = _bucket_node(kg, ts0 or time.time())
            kg.remove_edge(src, old_dst, "发生于")
            _ep_count[aid] = _ep_count.get(aid, 0) + 1
            if kg.get_node(src) is not None:
                kg.add_edge(Edge(src=src, dst=aid, relation="发生于",
                                 weight=0.6))
        # 改挂数进桶计数（与 anchor_episode 的 episodes 口径一致）
        with kg._lock:
            for _aid, _c in _ep_count.items():
                bn = kg.get_node(_aid)
                if bn is not None:
                    ea = bn.extra_attrs if isinstance(bn.extra_attrs,
                                                      dict) else {}
                    ea["episodes"] = int(ea.get("episodes") or 0) + _c
                    bn.extra_attrs = ea
        removed = 0
        for nid, _t in legacy:
            if kg.remove_node(nid):
                removed += 1
    else:
        removed = 0
    # 链重排**始终执行**（幂等）：顺带修复任何历史断链/混粒度断链；
    # 无旧锚时是毫秒级无操作（几百个桶排序+重连）。
    _rebuild_chain(kg)
    return {"legacy_removed": removed,
            "buckets": sum(1 for _, n in kg.nodes.items()
                           if str((n.extra_attrs or {}).get("type")
                                  or "") == "time_node")}


def _rebuild_chain(kg):
    """链重排：清全部 time_node 之间的 早于/晚于（只动双端都是 time_node
    的——内容节点上的时序语义边不碰），按 ts 重连。"""
    tn = [(nid, float((n.extra_attrs or {}).get("ts") or 0.0))
          for nid, n in kg.nodes.items()
          if str((n.extra_attrs or {}).get("type") or "") == "time_node"]
    tn.sort(key=lambda x: (x[1], x[0]))
    with kg._lock:
        for e in list(kg.edges):
            if str(e.relation) in ("早于", "晚于"):
                s, d = str(e.src), str(e.dst)
                sn = kg.nodes.get(s)
                dn = kg.nodes.get(d)
                if (sn is not None and dn is not None
                        and str((sn.extra_attrs or {}).get("type") or "")
                        == "time_node"
                        and str((dn.extra_attrs or {}).get("type") or "")
                        == "time_node"):
                    kg.remove_edge(s, d, str(e.relation))
    for (a, ta), (b, tb) in zip(tn, tn[1:]):
        _link(kg, a, b, tb - ta)


_MIGRATED = [False]


def _consolidate_once(kg):
    """进程内一次性触发（首个锚定请求时跑；无旧锚=毫秒级无操作）。"""
    if _MIGRATED[0]:
        return
    _MIGRATED[0] = True
    try:
        consolidate_legacy_anchors(kg)
    except Exception:                             # noqa: BLE001
        pass                                      # 迁移失败不挡锚定主路


def _migrate_phase_edges(kg, episode_id, aid):
    """粗时段边随迁：episode—发生于时段→桶 ⇒ aid—发生于时段→桶。
    时间信息由链承担（任务书第 1 条的"替换"）；桶边保留语义，只是换挂点。"""
    with kg._lock:
        move = [(e.dst) for e in kg.edges
                if e.src == episode_id and str(e.relation) == "发生于时段"]
    for bucket in move:
        kg.add_edge(Edge(src=aid, dst=bucket, relation="发生于时段",
                         weight=0.6))
        kg.remove_edge(episode_id, bucket, "发生于时段")


def _parse_ts(s):
    import datetime as _dt
    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M:%S"):
        try:
            return _dt.datetime.strptime(
                str(s).replace("/", "-"), fmt).timestamp()
        except ValueError:
            continue
    return None


def head_anchor(kg):
    a = _anchors(kg)
    return a[-1] if a else None
