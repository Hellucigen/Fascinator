# -*- coding: utf-8 -*-
"""播放参考历史——"她此刻在说什么"的声学底账。

播放循环每写一块 PCM 就 push 进来（带单调时间戳）；打断仲裁与回声
守卫从里头按时间窗取参考波形，回答"麦克风里这段声音，是不是她刚才
在放的那句"。与 voice_io 的 _clock 同域（可注入，测试可虚拟推进）。

线程模型：push 来自播放线程（voice worker），window() 来自 sounddevice
采集回调线程——deque + 一次浅拷贝，无长持锁。
"""
from __future__ import annotations

import collections
import threading

import numpy as np

_SR = 16000


class EchoReference:
    """TTS 播放参考底账：时间窗→波形检索。"""

    def __init__(self, *, window_s: float = 30.0, now=float):
        self._window_s = float(window_s)
        self._now = now                        # 注入时钟（同 voice_io._clock）
        self._blocks: collections.deque = collections.deque()
        self._lock = threading.Lock()
        self.pushed_s = 0.0                    # 观测面：累计入账秒数
        self.last_push_t = -1e18               # 最近一次入账时刻（连续性）

    # ── 播放线程：每写一块播报音频就记一笔 ──
    def push(self, pcm_f32, sr: int = _SR) -> None:
        x = np.asarray(pcm_f32, dtype=np.float32).reshape(-1)
        if x.size == 0:
            return
        if sr != _SR:
            # 简单线性重采样到工作率（TTS 24k → 16k；barge-in 全链路同率）
            n_new = int(round(x.size * _SR / sr))
            if n_new > 1:
                x = np.interp(
                    np.linspace(0.0, x.size - 1, n_new),
                    np.arange(x.size), x).astype(np.float32)
        t0 = self._now()
        t1 = t0 + x.size / float(_SR)
        self.last_push_t = t1
        with self._lock:
            self._blocks.append((t0, t1, x))
            self.pushed_s += x.size / float(_SR)
            cutoff = t1 - self._window_s
            while self._blocks and self._blocks[0][1] < cutoff:
                self._blocks.popleft()

    # ── 采集线程：按时间窗取参考（不够 3 帧特征量返回空——守卫会放行）──
    def window(self, t0: float, t1: float, *, pad_s: float = 0.45) -> np.ndarray:
        lo, hi = float(t0) - max(0.0, pad_s), float(t1) + max(0.0, pad_s)
        if hi <= lo:
            return np.zeros(0, dtype=np.float32)
        pieces = []
        with self._lock:
            for b0, b1, x in self._blocks:
                if b1 < lo or b0 > hi:
                    continue
                # round 而非 int 截断——(1000.3-1000.0)*16000 = 4799.999…
                # 截断丢尾样本（2026-11-18 测试实锤 513/4799 边界）
                s = max(0, int(round((max(lo, b0) - b0) * _SR)))
                e = min(x.size, int(round((min(hi, b1) - b0) * _SR)))
                if e > s:
                    pieces.append(x[s:e])
        if not pieces:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(pieces).astype(np.float32, copy=False)

    def recent(self, seconds: float) -> np.ndarray:
        """最近 N 秒参考（自证文本比对外的声学快查）。"""
        now = self._now()
        return self.window(now - seconds, now, pad_s=0.0)

    def clear(self) -> None:
        with self._lock:
            self._blocks.clear()
        self.last_push_t = -1e18

    def __len__(self) -> int:
        with self._lock:
            return len(self._blocks)
