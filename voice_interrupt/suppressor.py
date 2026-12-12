# -*- coding: utf-8 -*-
"""NLMS 自适应回声消除——播放期麦克风残差提取（原创实现）。

为什么不接 WebRTC AEC：上游绑定包带分发补丁且许可不利（AGPL 传染
风险），而打断判定只需要"消掉她声音之后还剩多少近端能量"这一路
旁证——教科书级 NLMS（归一化最小均方自适应滤波）在纯 numpy 下就够：
用播放参考（远端）自适应估计"扬声器→麦克风"的回声路径 FIR，从
麦克风信号里减掉预测回声，剩下的就是近端。

自适应律（Widrow-Hoff 归一化步长，信号功率大时步长自动收缩）：
    y(n)   = w(n)ᵀ x(n)            # 回声预测
    e(n)   = d(n) − y(n)           # 残差 = 麦克风 − 预测回声
    w(n+1) = w(n) + μ · e(n) · x(n) / (‖x(n)‖² + δ)

块级实现：每次 process 一个 chunk，跨 chunk 保持滤波器状态。路径
突变（换设备/开窗）靠能量比哨兵检测：残差持续远大于预测能力时
重置系数重新收敛，防旧路径污染判定。
"""
from __future__ import annotations

import threading

import numpy as np

_SR = 16000
TAPS = 256                        # 回声路径长度（16ms@16k——室内混响主瓣）
MU = 0.35                         # 归一化步长（0.1~1.0；大=收敛快抖动大）
DELTA = 1e-4                      # 正则地板（防零除）
RESET_RATIO = 0.98                # 残差/原值 连续超此比例→路径失配，重置
RESET_STREAK = 24                 # 连续失配块数（~0.77s@512/16k）


class NLmsSuppressor:
    def __init__(self, *, taps: int = TAPS, mu: float = MU):
        self._taps = int(taps)
        self._mu = float(mu)
        self._w = np.zeros(self._taps, dtype=np.float64)
        self._xbuf = np.zeros(self._taps, dtype=np.float64)   # 远端历史
        self._lock = threading.Lock()
        self._streak = 0
        self.enabled = True
        self.ever_converged = False

    @staticmethod
    def self_check() -> str:
        try:
            s = NLmsSuppressor()
            rng = np.random.default_rng(7)
            far = (0.3 * np.sin(2 * np.pi * 220 * np.arange(4096) / _SR)
                   ).astype(np.float32)
            echo = np.concatenate([np.zeros(64, np.float32), far[:-64]])
            mic = echo + 0.05 * rng.standard_normal(4096).astype(np.float32)
            out = np.empty_like(mic)
            for i in range(0, mic.size, 512):
                out[i:i + 512] = s.process(mic[i:i + 512], far[i:i + 512])
            e0 = float(np.sqrt(np.mean(mic[:2048] ** 2)))
            e1 = float(np.sqrt(np.mean(out[2048:] ** 2)))
            return "ready" if e1 < e0 * 0.6 else "degraded"
        except Exception as e:                # noqa: BLE001
            return f"degraded: {type(e).__name__}: {e}"

    def reset(self) -> None:
        with self._lock:
            self._w[:] = 0.0
            self._xbuf[:] = 0.0
            self._streak = 0
            self.ever_converged = False

    def process(self, mic: np.ndarray, far: np.ndarray) -> np.ndarray:
        """mic=原始麦克风块；far=同时刻播放参考（EchoReference.window）。
        返回残差。far 为空/全零 → 原样返回（没在放东西，无需消除）。"""
        d = np.asarray(mic, dtype=np.float32).reshape(-1)
        x_new = np.asarray(far, dtype=np.float32).reshape(-1)
        n = min(d.size, x_new.size)
        if n == 0:
            return d
        d, x_new = d[:n], x_new[:n]
        with self._lock:
            if float(np.abs(x_new).max()) < 1e-6 and not self._xbuf.any():
                return d.copy()               # 无远端：不消（无参考即无判据）
            e_out = np.empty(n, dtype=np.float32)
            # double-talk 冻结（教科书方案）：近端能量远超当前回声预测时，
            # 本样本只预测不更新权重——防止自适应把用户说话也学进"回声
            # 路径"里消掉（2026-11-18 测试 A2b 实锤近端被吃 37%）。
            freeze = False
            for i in range(n):
                self._xbuf[1:] = self._xbuf[:-1]
                self._xbuf[0] = x_new[i]
                y = float(self._w @ self._xbuf)
                e = float(d[i]) - y
                e_out[i] = e
                pw = float(self._xbuf @ self._xbuf) + DELTA
                # 近端检测：|d| 显著大于 |y|（回声解释不了麦克风）→ 冻结
                if abs(d[i]) > max(2.5 * abs(y), 0.08):
                    freeze = True
                elif abs(d[i]) < 1.5 * abs(y):
                    freeze = False            # 回声恢复主导 → 解冻
                if not freeze:
                    self._w += (self._mu * e / pw) * self._xbuf
            if not self.ever_converged and n >= 512:
                # 收敛粗判：近端静默时残差应远小于原始
                base = float(np.sqrt(np.mean(d.astype(np.float64) ** 2)))
                resid = float(np.sqrt(np.mean(e_out.astype(np.float64) ** 2)))
                if base > 1e-4 and resid < base * 0.6:
                    self.ever_converged = True
            # 路径失配哨兵：消不动且原值不小——连续多块即重置重来
            base = float(np.sqrt(np.mean(d.astype(np.float64) ** 2)))
            resid = float(np.sqrt(np.mean(e_out.astype(np.float64) ** 2)))
            ratio = resid / max(base, 1e-9)
            if base > 0.05 and ratio > RESET_RATIO:
                self._streak += 1
                if self._streak >= RESET_STREAK:
                    self._w[:] = 0.0
                    self._streak = 0
            else:
                self._streak = 0
            return e_out

    @property
    def taps(self) -> int:
        return self._taps
