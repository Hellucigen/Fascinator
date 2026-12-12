# blessing.py — 祝福：通用社交意图（场合驱动，2026-11-23）
# ============================================================================
# 祝福是一个广泛的概念：生日只是它的默认场合之一。任何值得庆贺的场合都能
# 借本模块造出同一个 reply_goal=celebrate 的 communication_intention。
#
# 触发方式两种：
#   1. 日期场合：beat() 扫配置场合表（生日 + blessing_occasions），命中即造。
#   2. 事件场合：对话层检测到喜讯时直接调 form_blessing(occasion="喜讯")。
#
# 纪律：不硬编码台词（措辞交给 LLM）；走既有表达闸门；按 (场合, 年份) 幂等；
# fail-soft；总闸可回滚（blessing_enabled=false 或旧键 birthday_blessing_enabled）。
# 文件名沿用 birthday_blessing.py 仅为兼容既有接线；语义已泛化为"祝福"。
# ============================================================================

from __future__ import annotations

import logging
from datetime import datetime

from graph_model import Node, Edge

logger = logging.getLogger(__name__)

BIRTHDAY_NODE_ID = "用户生日"          # 兼容既有图数据与测试
OCCASION_NODE_PREFIX = "祝福场合_"
FACT_TYPE = "blessing_occasion"
CI_ID_PREFIX = "CI_blessing_"          # 通用前缀（旧 CI 仍照常识别）


def _normalize_mmdd(raw) -> str:
    """归一成 MM-DD；非法/空 → ''（关闭该场合）。"""
    s = str(raw or "").strip()
    for sep in ("/", ".", "年", "-", "月"):
        s = s.replace(sep, "-")
    s = s.replace("日", "")
    parts = [p.strip() for p in s.split("-") if p.strip()]
    if len(parts) < 2:
        return ""
    try:
        m, d = int(parts[-2]), int(parts[-1])
    except ValueError:
        return ""
    return f"{m:02d}-{d:02d}" if (1 <= m <= 12 and 1 <= d <= 31) else ""


def _occasion_node_id(occasion: str) -> str:
    """生日沿用老节点 id，其余场合用 祝福场合_<名>。"""
    return BIRTHDAY_NODE_ID if occasion == "生日" \
        else OCCASION_NODE_PREFIX + str(occasion).strip()


def _occasions(config: dict) -> list:
    """返回 [(MM-DD, 场合名)]：生日优先，其余来自 blessing_occasions。"""
    out = []
    bday = _normalize_mmdd(config.get("user_birthday"))
    if bday:
        out.append((bday, "生日"))
    extra = config.get("blessing_occasions") or {}
    if isinstance(extra, dict):
        for date, name in extra.items():
            mmdd = _normalize_mmdd(date)
            name = str(name or "").strip()
            if mmdd and name:
                out.append((mmdd, name))
    return out


def _enabled(config) -> bool:
    """新总闸优先，旧键兼容（回滚任一处即可关）。"""
    if not isinstance(config, dict):
        return False
    if "blessing_enabled" in config:
        return bool(config.get("blessing_enabled"))
    return bool(config.get("birthday_blessing_enabled", True))


def ensure_nodes(kg, config: dict) -> bool:
    """幂等播种所有配置场合的事实节点；返回是否新建了节点。"""
    if kg is None or not _enabled(config):
        return False
    created = False
    try:
        with kg._lock:
            for _mmdd, occ in _occasions(config):
                nid = _occasion_node_id(occ)
                node = kg.nodes.get(nid)
                # 日期必须写进节点属性（2026-11-30 实锤：配置有 12-10，
                # 节点却只有 occasion/source，回答侧看不到日期→答"不知道"）。
                # 这是用户的客观事实，归属标在 subject=user，不是 Haru 的经历。
                _fact_attrs = {
                    "type": FACT_TYPE, "occasion": occ,
                    "source": "user_config",
                    "cognitive_visible": True,
                    "date": _mmdd,                       # MM-DD，回答侧据此渲染
                    "date_text": _mmdd.replace("-", "月", 1) + "日"
                    if _mmdd else "",
                    "blessed_years": [],
                    "last_blessed_year": "",
                }
                if node is None:
                    kg.add_node(Node(
                        id=nid, weight=0.5, label="declarative-semantic",
                        graph_space="semantic",
                        extra_attrs=_fact_attrs))
                    if "用户" in kg.nodes:
                        kg.add_edge(Edge(src="用户", dst=nid,
                                         relation="具有", weight=0.6,
                                         relation_category="semantic_relation"))
                    created = True
                else:
                    ea = dict(node.extra_attrs or {})
                    for _k, _v in _fact_attrs.items():
                        if _k in ("blessed_years", "last_blessed_year"):
                            ea.setdefault(_k, _v)        # 祝福历史不覆盖
                        else:
                            ea[_k] = _v                  # 日期随配置更新（12-20→12-10）
                    node.extra_attrs = ea
        return created
    except Exception as e:                          # noqa: BLE001
        logger.debug(f"[Blessing] 节点播种跳过: {e}")
        return False


def form_blessing(kg, engine, config: dict, occasion: str,
                  now: datetime = None, basis_extra: list = None) -> str | None:
    """通用入口：任一场合造一个 celebrate 社交意图。返回 CI id 或 None。

    日期场合由 beat() 调用；事件场合（喜讯/成就）由对话层直接调用本函数。
    """
    try:
        with kg._lock:
            nid = _occasion_node_id(occasion)
            if nid not in kg.nodes:
                return None
            for n in kg.nodes.values():                      # 活跃去重
                ea0 = n.extra_attrs or {}
                if str(n.id).startswith(CI_ID_PREFIX) and \
                        ea0.get("occasion") == occasion and \
                        ea0.get("status") in ("forming", "ready"):
                    return None
            bn = kg.nodes[nid]
            bn.activation = max(float(bn.activation or 0.0), 1.2)
            bn.touch()
            basis = [nid, "用户"] if "用户" in kg.nodes else [nid]
            for b in (basis_extra or []):
                if b in kg.nodes and b not in basis:
                    basis.append(b)

            now = now or datetime.now()
            ci_id = f"{CI_ID_PREFIX}{occasion}_{now.strftime('%Y%m%d')}"
            if ci_id in kg.nodes:
                ci_id += "_" + str(int(now.timestamp()) % 100000)
            kg.add_node(Node(
                id=ci_id, weight=0.5, label="intention", graph_space="self",
                extra_attrs={
                    "type": "communication_intention",
                    "kind": "communication",
                    "status": "ready",
                    "activation": float(config.get(
                        "blessing_activation",
                        config.get("birthday_blessing_activation", 1.0))),
                    "reply_goal": "celebrate",
                    "illocutionary_act": "expressive",
                    "dialogue_act": "celebrate",
                    "occasion": occasion,
                    "basis": basis,
                    "affinity": 1.0,
                    "explain": {"source": "blessing",
                                "note": f"想为{occasion}送一句祝福"},
                    "created": now.strftime("%Y/%m/%d %H:%M:%S"),
                    "born_ts": now.timestamp(),
                    "last_change_ts": now.timestamp(),
                }))
            kg.add_edge(Edge(src=ci_id, dst=nid, relation="基于",
                             weight=0.5,
                             relation_category="cognitive_relation"))
        if engine is not None:
            try:
                engine.mark_active([nid, ci_id])
            except Exception:                        # noqa: BLE001
                pass
        logger.info(f"[Blessing] 祝福意图形成: {ci_id} 场合={occasion} basis={basis}")
        return ci_id
    except Exception as e:                          # noqa: BLE001
        logger.debug(f"[Blessing] 意图形成跳过: {e}")
        return None


def _clock_date(kg) -> str:
    """读时钟节点 date；无则系统时间（fail-soft）。"""
    try:
        sn = kg.get_node("当前作息感知") if kg is not None else None
        if sn is not None:
            d = str((sn.extra_attrs or {}).get("date") or "")
            if d:
                return d
    except Exception:                                # noqa: BLE001
        pass
    return datetime.now().strftime("%Y/%m/%d")


def beat(kg, engine, config: dict, now: datetime = None) -> str | None:
    """时钟每拍：今天命中任一配置场合且本年未祝 → 造祝福意图。

    now 注入语义：生产不传 → 读时钟节点 date；测试/重放传入 → 用注入值。
    """
    if not _enabled(config) or kg is None:
        return None
    occasions = _occasions(config)
    if not occasions:
        return None
    date_str = now.strftime("%Y/%m/%d") if now is not None else _clock_date(kg)
    parts = date_str.replace("-", "/").split("/")
    if len(parts) < 3:
        return None
    try:
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        today = f"{m:02d}-{d:02d}"
        year = str(y)
        now = now or datetime(y, m, d)               # CI id/时间戳用时钟日期
    except ValueError:
        return None
    for mmdd, occ in occasions:
        if today != mmdd:
            continue
        try:
            with kg._lock:
                node = kg.nodes.get(_occasion_node_id(occ))
                if node is None:
                    continue
                ea = dict(node.extra_attrs or {})
                if year in (ea.get("blessed_years") or []) or \
                        str(ea.get("last_blessed_year") or "") == year:
                    continue
            ci_id = form_blessing(kg, engine, config, occ, now)
            if ci_id:
                with kg._lock:
                    n = kg.nodes.get(_occasion_node_id(occ))
                    if n is not None:
                        ne = dict(n.extra_attrs or {})
                        ys = list(ne.get("blessed_years") or [])
                        if year not in ys:
                            ys.append(year)
                        ne["blessed_years"] = ys
                        ne["last_blessed_year"] = year   # 兼容旧字段
                        n.extra_attrs = ne
            return ci_id
        except Exception as e:                      # noqa: BLE001
            logger.debug(f"[Blessing] {occ} 跳过: {e}")
            continue
    return None
