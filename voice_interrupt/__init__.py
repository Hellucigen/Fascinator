# -*- coding: utf-8 -*-
"""voice_interrupt — 播放期打断仲裁与自回声防护（2026-11-18）。

出身：Haru 语音闭环（voice_io）此前是裸半双工——外放 TTS 时她自己的
声音进麦克风，VAD 一过 0.5 就把自己打断；打断后的残句（仍是她自己的
声音尾巴）还会作为新轮次进 ASR，被当成"用户说的话"。本包把这条链路
补成完整的"回声感知打断"：

    echo_ref      播放参考历史（TTS 出声的 PCM 按时间戳存档）
    suppressor    NLMS 自适应回声消除（播放期麦克风先消回声再判）
    echo_guard    频带相关声学判决（候选音频能否被参考波形解释）
    barge         打断仲裁器（能量门+VAD+确认窗+回声守卫+话头交接）
    text_guard    ASR 文本守卫（幻觉清单/prompt 泄漏/自证重合降置信）

来源声明：回声消除、VAD、barge-in 均为公开教科书级语音工程概念
（NLMS 出自 Widrow 自适应滤波文献；频带相关判决是标准声学回声控制
思路）。本包实现为原创——不含任何第三方项目代码，许可随本仓库。

设计原则（与 voice_io 同族）：
  · 全部后端可降级：VAD 不在→能量门；参考历史为空→不抑制（宁可不拦
    也不误拦用户）； NLMS 不收敛→残差=原信号（判决退回纯声学相关）。
  · 确定性可测：所有时间取注入时钟，音频全合成，零硬件零网络。
  · 保守偏置：确认是回声才拦，拿不准一律放行（宁可多让 Haru 被打断
    一次，也不能把用户开口当回声吞掉）。
"""
from voice_interrupt.echo_ref import EchoReference      # noqa: F401
from voice_interrupt.echo_guard import EchoGuard        # noqa: F401
from voice_interrupt.suppressor import NLmsSuppressor   # noqa: F401
from voice_interrupt.barge import BargeArbiter          # noqa: F401
from voice_interrupt.text_guard import TextGuard        # noqa: F401


def capability(vad=None, clock=None) -> dict:
    """能力自检（status/前端如实标注用）。vad=voice_io.VadBackend 实例。"""
    import time as _t
    now = (clock or _t.time)()
    ref = EchoReference(now=now)
    return {
        "echo_ref": "ready",
        "suppressor": NLmsSuppressor.self_check(),
        "echo_guard": EchoGuard.self_check(),
        "vad": ("silero" if (vad is not None and vad.model is not None)
                else ("energy-fallback" if vad is not None else "unknown")),
    }
