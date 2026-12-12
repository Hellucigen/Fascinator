# -*- coding: utf-8 -*-
"""打断仲裁器——她说话期间，麦克风里来的每一块音频先过这里。

流程（对每块 32ms chunk）：
  1. 一律入环形缓冲（话头交接的料仓——打断时把触发点前 ~1.2s 一并
     交给分段器，用户那句话的前半不再丢）；
  2. 取同时刻播放参考 → NLMS 消波 → 残差能量门（她声音被消掉后
     还剩多少"人"的能量）；
  3. 残差过门 + VAD 触发 → 计入确认窗（累计 ~120ms，漏检按半衰衰减）；
  4. 确认窗满 → 声学回声守卫终审：判回声→整体丢弃、消波器继续吃
     证据；判近端→真打断 + 交接话头。

所有时间取注入时钟；VAD 概率由 voice_io 的现有 VadBackend 提供
（没有 Silero 时它自身已是能量门退化——这里无需重复探测）。
"""
from __future__ import annotations

import collections
import threading

import numpy as np

from voice_interrupt.echo_guard import EchoGuard
from voice_interrupt.suppressor import NLmsSuppressor

_SR = 16000
CHUNK = 512                      # 与 voice_io.CHUNK 一致（32ms）

QUIET = "quiet"                  # 残差没能量（纯回声/静音）
ACCUM = "accum"                  # 疑似人声，确认窗累积中
SUPPRESSED = "suppressed"        # 确认窗满但判为自回声——不打断
INTERRUPT = "interrupt"          # 真打断（附话头交接）

MIN_RESIDUAL_RMS = 0.02          # 残差能量门（消完她的声音还剩这么多才算"人"）
CONFIRM_MS = 120                 # 确认窗（连续疑似人声时长）
VAD_GATE = 0.5                   # 与 voice_io 现有判定同阈值
PREROLL_S = 1.2                  # 话头交接回看窗口
MAX_CONFIRM_S = 2.0              # 确认窗超长强判（防一直悬着）
EXTEND_ROUNDS = 2                # 证据不足时的延长判决轮数（见 feed）
EXTEND_ENV_GATE = 0.6            # 包络≥此值 → 疑似回声，值得再收证据
STRONG_ENV = 0.9                 # 首窗即拦的强证据档


class BargeArbiter:
    def __init__(self, echo_ref, vad_prob_fn=None, *, clock=float,
                 min_residual_rms: float = MIN_RESIDUAL_RMS,
                 confirm_ms: float = CONFIRM_MS):
        self.ref = echo_ref
        self._vad_prob = vad_prob_fn          # chunk512 -> prob；None=能量门
        self.clock = clock
        self.suppressor = NLmsSuppressor()
        self.guard = EchoGuard()
        self.min_rms = float(min_residual_rms)
        self.confirm_ms = float(confirm_ms)
        self._lock = threading.Lock()
        self._ring: collections.deque = collections.deque(  # 话头料仓
            maxlen=int(PREROLL_S * _SR / CHUNK) + 4)
        self._acc_ms = 0.0
        self._cand: list = []                 # 确认窗音频块
        self._cand_t0 = 0.0
        self._extend = 0                      # 已延长判决轮数
        self._last_settled = ("", -1e18)      # (verdict, 时钟) ——回声连续性
        self.stats = {"seen": 0, "suppressed": 0, "interrupts": 0}

    def reset(self) -> None:
        """退出播放期（播完/已打断）清空仲裁状态。"""
        with self._lock:
            self._acc_ms = 0.0
            self._cand = []
            self._extend = 0
            self._last_settled = ("", -1e18)   # 句界：连续性沿用作废
            self.suppressor.reset()

    def feed(self, chunk, *, tts_playing: bool, vad_prob: float = None) -> dict:
        """voice_io._audio_cb 播放期插桩点。chunk=本块 float32（512 样本）。
        tts_playing=False 时只清状态不仲裁（分段器走 voice_io 原路径）。"""
        x = np.asarray(chunk, dtype=np.float32).reshape(-1)
        now = self.clock()
        self.stats["seen"] += 1
        with self._lock:
            self._ring.append((now - x.size / _SR, x))      # (t0, audio)
        if not tts_playing:
            self.reset()
            return {"verdict": QUIET, "reason": "not_playing"}

        # 同时刻远端参考 → NLMS 残差
        far = self.ref.window(now - x.size / _SR, now, pad_s=0.0)
        resid = self.suppressor.process(x, far)
        rrms = float(np.sqrt(np.mean(resid.astype(np.float64) ** 2))) \
            if resid.size else 0.0
        orms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) or 1e-9
        ratio = rrms / orms

        prob = float(vad_prob) if vad_prob is not None else \
            (1.0 if rrms >= self.min_rms else 0.0)
        triggered = prob >= VAD_GATE and rrms >= self.min_rms

        with self._lock:
            # cand 非空期间**每一块原始音频都进 cand**（物理连续信号，
            # 缺块=包络有洞，守卫对齐崩坏——2026-11-18 明细实锤 env
            # 0.984 的完整回声因缺 2 块掉到 0.541）。触发只驱动 acc。
            if self._cand or triggered:
                if not self._cand:
                    self._cand_t0 = now - x.size / _SR
                self._cand.append(x)
            if not triggered:
                # 延长判决期（_extend>0）：安静不是"用户停了"，而是
                # 消波器把回声吃净的**回声证据**——保留 cand，等下一
                # 窗满用全量证据重判。
                if self._extend > 0 and self._cand:
                    self._acc_ms = 0.0
                    return {"verdict": ACCUM, "reason": "extend_hold",
                            "resid_rms": rrms}
                self._acc_ms *= 0.5                # 半衰：偶发漏检不清零
                if self._acc_ms < 10.0:
                    self._acc_ms = 0.0
                    self._cand = []
                return {"verdict": QUIET if self._acc_ms == 0.0 else ACCUM,
                        "reason": "below_gate", "resid_rms": rrms}

            self._acc_ms += x.size / _SR * 1000.0

            cand_ms = sum(c.size for c in self._cand) / _SR * 1000.0
            if self._acc_ms < self.confirm_ms and cand_ms < MAX_CONFIRM_S * 1000:
                return {"verdict": ACCUM, "acc_ms": self._acc_ms,
                        "resid_rms": rrms}

            cand = np.concatenate(self._cand)
            cand_ms = sum(c.size for c in self._cand) / _SR * 1000.0
            t0, t1 = self._cand_t0, now
            # 回声连续性（2026-11-18 碎片窗实锤）：同一句播放里紧邻
            # （<500ms）的后续窗大概率仍是同性质声音——沿用上次已定
            # 判决，不给退化信号（纯音平稳段双信号皆失效）第二次定罪
            # /赦免机会。断连保护：播放参考若已停止入账（>0.5s，新句
            # 未开始/已停播），连续性作废——真用户插话不受沿用途中误吞。
            last_v, last_t = self._last_settled
            if last_v == SUPPRESSED and now - last_t < 0.5 \
                    and now - getattr(self.ref, "last_push_t", -1e18) < 0.5:
                self._cand, self._acc_ms, self._extend = [], 0.0, 0
                self.stats["suppressed"] += 1
                return {"verdict": SUPPRESSED,
                        "reason": "continuity", "resid_rms": rrms}
            ref = self.ref.window(t0, t1, pad_s=0.45)
            g = self.guard.evaluate(cand, ref, residual_ratio=ratio)
            if g["drop"]:
                self._cand, self._acc_ms, self._extend = [], 0.0, 0
                self._last_settled = (SUPPRESSED, now)
                self.stats["suppressed"] += 1
                return {"verdict": SUPPRESSED, "guard": g, "resid_rms": rrms}
            # 两段式判决（2026-11-18 实锤驱动）：128ms 短候选的双信号都
            # 脆弱——包络可疑（≥EXTEND_ENV_GATE）但频带指纹没到硬门槛
            # 时，先延长确认窗再收证据重判，而不是立即打断。包络无法
            # 对齐（真用户）→ 不延长，快速放行打断。
            if g["env_corr"] >= EXTEND_ENV_GATE \
                    and self._extend < EXTEND_ROUNDS \
                    and cand_ms < MAX_CONFIRM_S * 1000:
                self._extend += 1
                self._acc_ms = 0.0                 # 重计窗，cand 继续累积
                return {"verdict": ACCUM, "reason": "extending",
                        "guard": g, "resid_rms": rrms}
            self._cand, self._acc_ms, self._extend = [], 0.0, 0
            self._last_settled = (INTERRUPT, now)
            self.stats["interrupts"] += 1
            return {"verdict": INTERRUPT, "guard": g, "resid_rms": rrms,
                    "preroll": self._handoff_locked(now)}

    # ── 话头交接：触发点前 PREROLL_S 的环形缓冲 ──
    # feed 在持锁状态下调 _handoff_locked（Lock 不可重入——公开
    # handoff() 独立持锁，feed 内走无锁版，2026-11-18 死锁实锤）。
    def _handoff_locked(self, now: float) -> np.ndarray:
        lo = now - PREROLL_S
        return np.concatenate(
            [x for (t0, x) in self._ring if t0 >= lo]) \
            if self._ring else np.zeros(0, dtype=np.float32)

    def handoff(self, now: float) -> np.ndarray:
        with self._lock:
            return self._handoff_locked(now)
