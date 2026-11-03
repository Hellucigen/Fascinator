# speech_provenance — 「用户归属引语」的出处核验（纯 stdlib，零依赖）
#
# 背景（2026-10-29 编造取证）：Haru 会说/写"你说过X"，而 X 没有任何真实依据。
# 根因不在措辞，在数据流：①检索记忆不带出处；②测试/主动生成的内容落进
# chat_log 后又被当成 ta 的话。本模块提供两条通用能力，回答路径与主动表达
# 路径共用（不在两处各写一份正则）：
#   - strip_unsupported_user_quotes：出口闸。引号内 ≥6 字、且句式是
#     "你(说|讲|提|道)…"的归属引语，若在出处池文本里找不到字面依据 → 删掉
#     含该引语的那一句。除此之外一律不动（短句/自我陈述/正常转述不误杀）。
#   - build_user_evidence_pool：出处池=ta 真实说过的话（chat_log 非主动行 +
#     图谱 话语_ 节点原文）。绝不把 Haru 自己的回复放进池——否则上轮编造的
#     "你说过X"会被下轮当成 X 的出处（自我验证死循环）。

import re
from typing import Iterable, Optional

# 结构说明（2026-10-29 在线实锤修正）：归属动词必须落在**动词组**里。旧版把
# "说过/提到/讲过"塞进前面的副词槽，使"你提到“X”"在动词位无词可匹配而整条漏网
# （漏出一条假引语）。副词槽只留时间词，动词槽统一覆盖 说过/提到/讲到/说道/
# 说/讲/提/道。
# ② 你必须是**主语**（2026-10-29 chat_log 审计实锤）："刚给你说“X”"是她自己
#    说过的话（自我引用），不是"用户说过X"；拒绝 你 作间接宾语，避免误杀。
# ③ 间距 {0,14}（2026-10-30 在线实锤）："你卡在某个随机事件上，说“X”"——
#    间隔 11 字的形态整条漏网；出处池闸已保证"真说过必有据"，间距放宽
#    只会多剔编造，不会误杀真实引用。
_Q_RE = re.compile(
    r'(?<![给让叫为要帮])(?:你|您)(?:刚才|刚刚|之前|上次|那天|那次)?[^。”！？\n]{0,14}?'
    r'(?:说过|提到|讲到|说道|说|讲|提|道)[了过]?[:：]?\s*[“"「『]([^”"」』]{6,40})[”"」』]')


def _norm(s) -> str:
    return "".join(ch for ch in str(s) if ch.isalnum())


def strip_unsupported_user_quotes(answer: str, context_pool: str,
                                  branch: str = "", log=None) -> str:
    """无出处的"你说X"引语→整句剔除；其余文本逐字不动。"""
    if not answer:
        return answer
    pool_n = _norm(context_pool)
    bad = []
    for m in _Q_RE.finditer(answer):
        q = _norm(m.group(1))
        if len(q) >= 6 and q not in pool_n:
            bad.append(m.group(1))
    if not bad:
        return answer
    parts = re.split(r"(?<=[。！？!?\n])", answer)
    kept = [p for p in parts if not any(b in p for b in bad)]
    cleaned = "".join(kept).strip()
    if log is not None:
        log.info("[Provenance] 归属核验：剔除 %d 处无出处的'你说X'（branch=%s）: %s",
                 len(bad), branch, " | ".join(b[:20] for b in bad))
    return cleaned


def build_user_evidence_pool(chat_log=None, kg=None,
                             max_rows: int = 600) -> str:
    """ta 真实说过的话的合集（唯一的"用户原话"权威来源）。"""
    parts: list[str] = []
    if chat_log is not None:
        try:
            for e in (chat_log.all() or []):
                if not isinstance(e, dict) or e.get("proactive"):
                    continue
                ui = str(e.get("user_input") or "")
                if ui and not ui.startswith("("):
                    parts.append(ui)
        except Exception:                            # noqa: BLE001
            pass
    if kg is not None:
        try:
            with kg._lock:
                utt = [str((n.extra_attrs or {}).get("text") or "")
                       for nid, n in kg.nodes.items()
                       if str(nid).startswith("话语_")]
            parts.extend(t for t in utt if t)
        except Exception:                            # noqa: BLE001
            pass
    return "\n".join(parts[-max_rows:])
