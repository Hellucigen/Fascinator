# episode_graph.py — 情景记忆的"索引锚点 + 属性→值 + 地点 + 序列"图化
# ============================================================================
# 设计对齐（用户理念，2026-12-16）：
#   情景记忆节点 = 一个索引锚点 + 若干 (属性→值) 边 + when(时间链) +
#                  where(地点) + next(经历内先后序列)。
#   ——对应脑的 CA3 联合码(索引) + MEC/LEC 汇聚 + theta 压缩序列。
#
# 红线（沿用项目一贯纪律）：
#   · 纯增量：只加节点/边，不删不改既有节点、不碰任何激活/闸/阈值/模型。
#   · 不虚构：只从"已观察字段"与"文本显式模式"抽取，抽不到就不建。
#   · 可降级：任何异常都吞掉、返回空，绝不影响 _note_experience 主流程。
#   · 关系名即属性名（"天气"），目标值为陈述性语义节点（"晴"）——
#     这正是用户说的"天气→晴"：情景通过属性边指向陈述性记忆。
# ============================================================================

import logging
import re
from urllib.parse import urlparse

from graph_model import Node, Edge

logger = logging.getLogger(__name__)

# 显式"属性:值 / 属性是值 / 属性为值"模式。保守：
#   · 属性/值都不含标点与连接词，避免"在图书馆读到一段：天气是晴"被
#     整条吞成一个属性（旧正则会跨冒号贪婪匹配，实测失败）。
#   · 属性值里禁止再出现 是/为/:/：，确保"天气是晴"只切出 天气→晴。
# 关键：先按标点/连接词切成短片段，只在"单个短片段"里认 属性→值。
# 绝不跨冒号/句号匹配——之前 [一-龥]{2,8} 会把
# "在图书馆读到一段：天气是晴"整条吞成一个属性（实测失败）。
# 逐片段匹配：X是Y 且 X 不含动词性前缀（在/读到/看到/来源等）。
_PROP_SPLIT = re.compile(r"[\s，。、；：:]+")
_PROP_RE = re.compile(
    r"^([\u4e00-\u9fffA-Za-z]{2,6})[:：是为]([\u4e00-\u9fffA-Za-z0-9]{1,12})$"
)
_ATTR_PREFIX_BAD = ("在", "读到", "看到", "来源", "来源见", "提起", "说到", "关于")
# 地点显式模式：在X / 位于X / 去了X / 到了X。X 后跟动词/助词/标点即止，
# 不要求紧跟标点（"在图书馆读到"里"图书馆"就是地点）。
_PLACE_RE = re.compile(r"(?:在|位于|去了|到了)([\u4e00-\u9fff]{2,8}?)(?=[读到看走停留玩逛，。、；\s]|$)")

# 噪声值：这些只是句子成分，不是可复用属性
_PROP_STOP = {
    "http", "https", "www", "com", "cn", "org", "net",
    "用户", "自己", "这个", "那个", "什么", "怎么",
}


def _ensure_semantic(kg, nid, text, attr_type):
    """取或建一个陈述性语义值节点。返回节点 id；失败返回 None。"""
    n = kg.get_node(nid)
    if n is None:
        kg.add_node(Node(
            id=nid, weight=0.4, label="declarative-semantic",
            graph_space="semantic",
            extra_attrs={"type": attr_type, "text": str(text)[:80],
                         "source": "episode_graph"}))
    return nid


def mark_episode_index(kg, nid, *, kind, value):
    """把经历节点标成显式"索引锚点"，并补 显著度 值节点边。

    经历节点本体（Activity_*）就是 CA3 式的索引：它不替代表达内容，
    只指向构成这次经历的属性/时空/概念。这里只补一个可检索的标记 +
    一个显著度值节点，让索引身份在图里可见、可被语义召回。
    """
    changed = []
    try:
        with kg._lock:
            nd = kg.nodes.get(nid)
            if nd is None:
                return changed
            ea = nd.extra_attrs or {}
            if ea.get("episode_role") != "index":
                ea["episode_role"] = "index"
                nd.extra_attrs = ea
                nd.touch()
                changed.append("role")
            # 显著度 → 陈述性值节点（材料显著度，非表达许可）
            lvl = f"显著度:{value}"
            _ensure_semantic(kg, lvl, value, "salience_level")
            if kg.get_edge(nid, lvl, "具有显著度") is None:
                kg.add_edge(Edge(src=nid, dst=lvl, relation="具有显著度",
                                 weight=0.4,
                                 relation_category="episodic_relation"))
                changed.append("salience")
    except Exception as e:                        # noqa: BLE001
        logger.debug("[episode_graph] mark_episode_index 跳过: %r", e)
    return changed


def extract_attribute_values(kg, nid, text):
    """从正文抽取显式"属性→值"，每个建成陈述性节点并从索引连出属性边。

    只认文本里明写的 X是Y / X:Y / X为Y；抽不到就不建（不虚构）。
    """
    added = []
    try:
        seen = set()
        for chunk in _PROP_SPLIT.split(str(text or "")):
            m = _PROP_RE.match(chunk.strip())
            if not m:
                continue
            attr, val = m.group(1).strip(), m.group(2).strip()
            if (attr, val) in seen or val.lower() in _PROP_STOP:
                continue
            if attr.startswith(_ATTR_PREFIX_BAD):   # 动词性短语不是属性
                continue
            seen.add((attr, val))
            vid = f"属性值:{attr}:{val}"
            _ensure_semantic(kg, vid, val, "attribute_value")
            with kg._lock:
                if kg.get_edge(nid, vid, attr) is None:
                    kg.add_edge(Edge(src=nid, dst=vid, relation=attr,
                                     weight=0.45,
                                     relation_category="episodic_relation"))
                    added.append(vid)
            if len(added) >= 8:                    # 上限，防噪声爆炸
                break
    except Exception as e:                        # noqa: BLE001
        logger.debug("[episode_graph] extract_attribute_values 跳过: %r", e)
    return added


def link_place(kg, nid, text, source_refs=()):
    """抽取地点并建"位于"边。来源只取两类可靠信号：
      ① URL 域名（浏览来源站点，稳定的"在哪"）  ② 文本显式"在X/位于X"。
    """
    added = []
    places = []
    try:
        for u in (source_refs or ()):
            try:
                host = urlparse(str(u)).netloc.split("@")[-1].split(":")[0]
                if host and 3 <= len(host) <= 60:
                    places.append(("站点", host))
            except Exception:
                pass
        for m in _PLACE_RE.finditer(str(text or "")):
            places.append(("地点", m.group(1)))
        seen = set()
        for ptype, pval in places:
            key = (ptype, pval)
            if key in seen:
                continue
            seen.add(key)
            pid = f"{ptype}:{pval}"
            _ensure_semantic(kg, pid, pval, ptype)
            with kg._lock:
                if kg.get_edge(nid, pid, "位于") is None:
                    kg.add_edge(Edge(src=nid, dst=pid, relation="位于",
                                     weight=0.5,
                                     relation_category="episodic_relation"))
                    added.append(pid)
            if len(added) >= 4:
                break
    except Exception as e:                        # noqa: BLE001
        logger.debug("[episode_graph] link_place 跳过: %r", e)
    return added


def link_episode_sequence(kg, nid, kind, *, window_s=900):
    """把本次经历与最近一次同类经历用"接着"串成可回放序列(temporal_relation)。

    近似 theta 压缩序列的图版本：同一活动流里"上一拍→这一拍"的先后关系，
    让收敛后的焦点子图沿序列可回放。只在时间窗内连，避免把陈年旧账串进来。
    """
    try:
        stamp = _stamp(nid)
        if stamp is None:
            return None
        prev_id, prev_stamp = None, None
        with kg._lock:
            for other in kg.nodes.values():
                if other.id == nid:
                    continue
                ea = other.extra_attrs or {}
                if ea.get("type") != "activity_experience" or ea.get("kind") != kind:
                    continue
                os_ = _stamp(other.id)
                if os_ is None or os_ >= stamp:
                    continue
                if stamp - os_ > window_s:
                    continue
                if prev_stamp is None or os_ > prev_stamp:
                    prev_id, prev_stamp = other.id, os_
            if prev_id is None:
                return None
            if kg.get_edge(prev_id, nid, "接着") is None:
                kg.add_edge(Edge(src=prev_id, dst=nid, relation="接着",
                                 weight=0.6,
                                 relation_category="temporal_relation"))
                return prev_id
    except Exception as e:                        # noqa: BLE001
        logger.debug("[episode_graph] link_episode_sequence 跳过: %r", e)
    return None


def _stamp(node_id):
    """从 Activity_*_<ms> 的 id 尾部取毫秒时间戳（秒）。"""
    m = re.search(r"_(\d{10,16})$", str(node_id))
    if not m:
        return None
    v = int(m.group(1))
    return v / 1000.0 if v > 1e11 else v


def decorate_experience(kg, nid, *, kind, text, value="low", source_refs=()):
    """一次性入口：_note_experience 在主流程末尾调用（外层已 try 包裹）。"""
    out = {"index": mark_episode_index(kg, nid, kind=kind, value=value),
           "attrs": extract_attribute_values(kg, nid, text),
           "places": link_place(kg, nid, text, source_refs),
           "seq": link_episode_sequence(kg, nid, kind)}
    return out
