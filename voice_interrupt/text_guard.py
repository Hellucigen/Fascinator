# -*- coding: utf-8 -*-
"""ASR 文本守卫——转录文本进对话管道前的三道滤网。

声学守卫（echo_guard）是主判据，这里做文本层的补充：
  ① 幻觉清单：faster-whisper 对短音/纯音/静音有固定幻觉倾向（把测试
     正弦音听成"In Chinese yalet"是实测案例）——短音频段命中文本
     特征即拦截；
  ② prompt 泄漏：ASR 若带上下文偏置，可能把提示词本身转写出来；
  ③ 自证重合：转录与"她刚说过的话"高度重合 → 标记 low_confidence
     供上游降权（不直接拦截——用户跟读是合法场景）。

三道都是"拦可疑、放正常"，误杀成本（用户重复一遍）远低于放进一句
幻觉对话的代价。
"""
from __future__ import annotations

import re

# faster-whisper 常见固定幻觉（多语；源自其训练字幕数据的片头尾模板）
_HALLUCINATION_PATTERNS = (
    "thank you", "thanks for watching", "subscribe", "please subscribe",
    "bye", "goodbye", "you're welcome", "see you",
    "in chinese", "in japanese", "in english", "yalet", "yalert",
    "字幕", "谢谢观看", "请订阅", "拜拜", "字幕组",
    "ご視聴", "チャンネル登録", "おしまい", "字幕by",
)
_MIN_SUSPECT_S = 1.6              # 只有短音频才值得怀疑是幻觉

_PROMPT_LEAK_PHRASES = (
    "mixed chinese and english", "preserve english technical terms",
    "do not transliterate", "key terms:",
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


class TextGuard:
    def __init__(self, *, min_suspect_s: float = _MIN_SUSPECT_S):
        self.min_suspect_s = float(min_suspect_s)

    def check(self, text: str, *, audio_s: float = 99.0,
              tts_recent_texts: tuple = ()) -> dict:
        """返回 {pass, reason, low_confidence}。
        pass=False → 上游丢弃该转录；low_confidence=True → 上游可降权
        （如不触发主动追问）。audio_s=该段音频时长；tts_recent_texts=
        她最近播报的原文（双轨 display 轨），供自证重合判断。"""
        t = _norm(text)
        if not t:
            return {"pass": False, "reason": "empty", "low_confidence": False}
        if any(p in t for p in _PROMPT_LEAK_PHRASES):
            return {"pass": False, "reason": "prompt_leak",
                    "low_confidence": True}
        if any(p in t for p in _HALLUCINATION_PATTERNS) \
                and float(audio_s) <= self.min_suspect_s:
            return {"pass": False, "reason": "hallucination_pattern",
                    "low_confidence": True}
        low = False
        for spoken in tts_recent_texts or ():
            s = _norm(spoken)
            if not s:
                continue
            if t == s or (len(t) >= 12 and t in s) \
                    or (len(s) >= 12 and s in t):
                low = True                     # 与她刚说的话高度重合
                break
            # 字符级重合率（她的话被转写跑偏时仍是近亲）
            if len(t) >= 8 and len(s) >= 8:
                common = len(set(t) & set(s)) / max(len(set(t)), 1)
                if common >= 0.85 and abs(len(t) - len(s)) <= max(len(t),
                                                                 len(s)) * 0.3:
                    low = True
                    break
        if low:
            return {"pass": True, "reason": "echo_text_overlap",
                    "low_confidence": True}
        return {"pass": True, "reason": "ok", "low_confidence": False}
