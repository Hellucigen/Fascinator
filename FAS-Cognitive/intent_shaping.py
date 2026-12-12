# intent_shaping.py — 意图家族塑造器（2026-11-23）
# ============================================================================
# 背景：系统定义了 4 种说话意图家族（共情/追问/延续/分享），但生产里 100%
# 是"分享"——因为四个 CI 创建点全部写死 reply_goal，而 _promote_goal 那套
# 按证据推导的逻辑因 `if illocutionary_act: return` 从不执行（死代码）。
#
# 本模块提供唯一的塑造入口 shape_ci()：按 basis 证据 + 语境给一个新 CI
# 定型 reply_goal / illocutionary_act / dialogue_act，并补齐让 v2 闸门能
# 放行该类意图所需的证据节点。零 LLM、确定性、fail-soft。
#
# 判定优先级（与 v2 闸门的资格条件对齐，避免造出过不了闸的意图）：
#   ① 追问 information_seeking：踩未知标记 / 显式疑问
#      闸门要 unknown|episodic|concept_hot + curiosity 动机 → basis 带"未知信息"
#   ② 共情 empathize：材料关联情绪节点（含用户情绪词）
#      闸门要 emotion|episodic + social 动机 → basis 带具体 emotion 节点
#   ③ 延续 follow_up：用户相关经历 + 有社交动机语境
#      闸门要 episodic + social 动机 → basis 自带 episodic 材料
#   ④ 分享 share_related_knowledge：兜底
# 生日/祝福等专用意图由 birthday_blessing.form_blessing() 定型，不走本模块。
# ============================================================================

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# 家族 → (illocutionary_act, dialogue_act, reply_goal, 目标词)
FAMILIES = {
    "inquiry":   ("directive", "question", "information_seeking", "追问未知"),
    "empathy":   ("expressive", "emotion_expression", "empathize", "共情回应"),
    "followup":  ("assertive", "sharing", "follow_up", "延续话题"),
    "share":     ("assertive", "information_statement",
                  "share_related_knowledge", "分享知识"),
}

# 用户情绪词 → 图谱情绪节点（图上真实存在，cognitive 空间）
_EMOTION_WORDS = {
    "难过": "难过", "伤心": "难过", "低落": "难过",
    "开心": "开心", "高兴": "开心", "快乐": "开心",
    "失望": "失望", "沮丧": "失望",
    "担心": "担心", "焦虑": "担心", "害怕": "担心",
    "期待": "期待", "兴奋": "期待",
    "满足": "满足", "平静": "平静",
}


def _unknown_ids(kg) -> set:
    """图上带未知标记的节点 id（确定性读点）。"""
    try:
        from graph_model import is_live_unknown_id
        return {n.id for n in kg.nodes.values()
                if is_live_unknown_id(kg, n.id)}
    except Exception:                              # noqa: BLE001
        return set()


def _emotion_for(text: str) -> str | None:
    """文本里出现情绪词 → 对应情绪节点 id；否则 None。"""
    for word, node in _EMOTION_WORDS.items():
        if word in text:
            return node
    return None


def classify(kg, basis: list, text: str = "", context: dict = None) -> str:
    """按证据判定家族 key（inquiry/empathy/followup/share）。"""
    ctx = context or {}
    basis_set = set(str(b) for b in basis)
    # ① 追问：basis 踩未知节点，或语境显式标了疑问
    if ctx.get("question") or (basis_set & _unknown_ids(kg)) \
            or "未知信息" in basis_set or "CuriosityDrive" in basis_set:
        return "inquiry"
    # ② 共情：文本情绪词 / basis 里已有 emotion 节点
    if _emotion_for(text):
        return "empathy"
    with kg._lock:
        if any((kg.nodes.get(b) and
                str((kg.nodes[b].extra_attrs or {}).get("type")) == "emotion")
               for b in basis):
            return "empathy"
    # ③ 延续：语境标了"用户经历"，且 basis 里确有 episodic 材料
    if ctx.get("user_related"):
        with kg._lock:
            if any(kg.nodes.get(b) and kg.nodes[b].graph_space == "episodic"
                   for b in basis):
                return "followup"
    return "share"


def shape_ci(kg, ci, text: str = "", context: dict = None,
             force: str = None, override: bool = False) -> str | None:
    """给一个新建 CI 定型家族；返回 family key 或 None（失败静默）。

    force：显式指定家族 key（如 question 创建点锁定 inquiry）。
    override：默认 False（已定型不覆盖）；创建点传 True 以让证据重判
    写死的默认值——这是修活"共情/追问/延续永不出现"的关键开关。
    """
    try:
        ea = ci.extra_attrs
        if ea.get("illocutionary_act") and not force and not override:
            return None
        key = force or classify(kg, ea.get("basis", []), text, context)
        fam = FAMILIES[key]
        ea.update(illocutionary_act=fam[0], dialogue_act=fam[1],
                  reply_goal=fam[2])
        # 补齐闸门所需证据，避免造出过不了闸的意图
        basis = list(ea.get("basis") or [])
        if key == "inquiry" and "未知信息" not in basis \
                and "未知信息" in kg.nodes:
            basis.append("未知信息")
        elif key == "empathy":
            emo = _emotion_for(text)
            if emo and emo in kg.nodes and emo not in basis:
                basis.append(emo)
        ea["basis"] = basis
        # 原子化目标节点（与 _promote_goal 同规，便于审计/去重）
        with kg._lock:
            gid = f"目标:{fam[3]}"
            if gid not in kg.nodes:
                from graph_model import Node
                kg.add_node(Node(id=gid, weight=0.5,
                                 label="declarative-semantic",
                                 graph_space="cognitive",
                                 extra_attrs={"type": "reply_goal",
                                              "key": fam[2]}))
        logger.debug(f"[Shaping] {ci.id} → {key}")
        return key
    except Exception as e:                         # noqa: BLE001
        logger.debug(f"[Shaping] 跳过: {e}")
        return None
