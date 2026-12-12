# -*- coding: utf-8 -*-
"""声学回声守卫——"麦克风里这段声音，能不能被她正在播的波形解释掉"。

判决思路（教科书级声学回声控制的工程化）：
  ① 说话节奏：语音的能量包络（谁在哪个 20ms 说话/停顿）是强特征——
     回声是参考波形走了一遍扬声器又折回来的，包络形状必然高度重合；
  ② 频带指纹：把每 20ms 帧投影到 12 个频带取对数能量，与参考窗做
     小范围延迟搜索的归一化相关——反射路径有频响畸变，逐带比对能
     容忍音色漂移；
  ③ 双信号都够高才判回声；参考能量太低/特征帧不够 → 显式"不确定"，
     一律放行。宁可漏拦一次自打断，不吞用户开口。

刻意不做文本比对（她念日语、ASR 听成中英乱码时文本永不可靠）——
文本层守卫在 text_guard 里只做"降置信"的旁证，不当主判据。
"""
from __future__ import annotations

import threading

import numpy as np

_SR = 16000
_FRAME = 320                      # 20ms
_HOP = 160                        # 半帧滑动（12 个判定点/窗）
# 10 个对数间隔中心带（100~7300Hz），带宽随中心 1.5× 递增——
# 低频细分辨（基频/音高），高频粗略包住共振峰区。
_BAND_CENTERS = tuple(int(100 * 1.5 ** i) for i in range(10))
_BANDS = tuple(
    (max(60, int(c / 1.25)), min(7900, int(c * 1.25)))
    for c in _BAND_CENTERS
)

# 判决阈值（偏保守：宁放行勿误拦）。经验起点，真机观察窗可调。
THRESH_ENVELOPE = 0.80            # 包络相关
THRESH_BAND = 0.62                # 频带指纹相关
MIN_REF_RMS = 0.004               # 参考太轻（静音尾/几乎放完）不判
MIN_FRAMES = 4                    # 特征帧下限（80ms）

self_check_lock = threading.Lock()


def _envelope(x: np.ndarray) -> np.ndarray:
    """每帧 RMS 包络，帧内去均值后归一化（消除增益/距离差异）。"""
    if x.size < _FRAME:
        return np.zeros(0, dtype=np.float32)
    n = 1 + (x.size - _FRAME) // _HOP
    if n < 1:
        return np.zeros(0, dtype=np.float32)
    idx = np.arange(_FRAME)
    starts = np.arange(n) * _HOP
    win = x[starts[:, None] + idx[None, :]]
    e = np.sqrt(np.mean(win.astype(np.float64) ** 2, axis=1))
    e = e.astype(np.float32)
    if e.size and e.max() > 1e-9:
        e = e / e.max()
    return e


def _corr_norm(a: np.ndarray, b: np.ndarray, margin: int = 8,
               return_offset: bool = False):
    """模板匹配式归一化互相关：短序列 a 在长序列 b 内**全范围**滑窗
    找最佳对齐（参考窗带 pad——候选在其中天然偏移 pad 对应的帧数，
    固定小 lag 窗搜不到，2026-11-18 测试实锤）。margin=两端额外余量。
    return_offset=True 时返回 (相关值, 最优对齐帧偏移)。"""
    a = np.asarray(a, dtype=np.float64).reshape(-1)
    b = np.asarray(b, dtype=np.float64).reshape(-1)
    if a.size < 3 or b.size < 3:
        return (0.0, 0) if return_offset else 0.0
    if a.size > b.size:
        a, b = b, a                     # 短者滑动
    a = a - a.mean()
    na = float(np.linalg.norm(a))
    if na <= 1e-9:
        return (0.0, 0) if return_offset else 0.0
    span = b.size - a.size              # 主对齐范围（含 pad 偏移），≥0
    best, best_off = 0.0, 0
    for s in range(-margin, span + margin + 1):
        e = s + a.size
        if s < 0 or e > b.size:
            continue
        seg = b[s:e] - b[s:e].mean()
        d = float(np.linalg.norm(seg))
        if d <= 1e-9:
            continue
        v = abs(float(a @ seg) / (na * d))
        if v > best:
            best, best_off = v, s
    return (best, best_off) if return_offset else best


def _band_matrix(x: np.ndarray) -> np.ndarray:
    """帧 × 频带 对数能量阵。"""
    if x.size < _FRAME:
        return np.zeros((0, len(_BANDS)), dtype=np.float32)
    n = 1 + (x.size - _FRAME) // _HOP
    freqs = np.fft.rfftfreq(_FRAME, d=1.0 / _SR)
    win = np.hanning(_FRAME).astype(np.float64)
    rows = []
    for i in range(n):
        seg = x[i * _HOP:i * _HOP + _FRAME].astype(np.float64) * win
        spec = np.abs(np.fft.rfft(seg)) ** 2
        row = np.zeros(len(_BANDS), dtype=np.float32)
        for bi, (lo, hi) in enumerate(_BANDS):
            m = (freqs >= lo) & (freqs < min(hi, _SR / 2))
            row[bi] = float(np.log1p(spec[m].mean()) if m.any() else 0.0)
        rows.append(row)
    return np.vstack(rows)


def _dominant_freq(x: np.ndarray) -> float:
    """主峰频率（rFFT 幅度峰，忽略 <80Hz 次声）。平稳段（持续元音/
    合成正弦）的可靠频谱特征——band 指纹在零方差段退化时的兜底。"""
    x = np.asarray(x, dtype=np.float32).reshape(-1)
    if x.size < _FRAME:
        return 0.0
    spec = np.abs(np.fft.rfft(x[:4096] * np.hanning(min(x.size, 4096))))
    freqs = np.fft.rfftfreq(min(x.size, 4096), d=1.0 / _SR)
    m = freqs >= 80
    if not m.any() or spec[m].max() <= 0:
        return 0.0
    return float(freqs[m][int(np.argmax(spec[m]))])


class EchoGuard:
    """无状态判决器（一个语音进程一个实例即可，全部方法线程安全）。"""

    def __init__(self, *, thresh_envelope: float = THRESH_ENVELOPE,
                 thresh_band: float = THRESH_BAND):
        self.th_env = float(thresh_envelope)
        self.th_band = float(thresh_band)

    @staticmethod
    def self_check() -> str:
        try:
            g = EchoGuard()
            ref = np.zeros(int(_SR * 0.2), dtype=np.float32)
            d = g.evaluate(np.zeros(int(_SR * 0.2), dtype=np.float32), ref)
            return "ready" if not d["drop"] else "degraded"
        except Exception as e:                # noqa: BLE001
            return f"degraded: {type(e).__name__}: {e}"

    def evaluate(self, candidate: np.ndarray, reference: np.ndarray,
                 residual_ratio: float = None) -> dict:
        """candidate=待判麦克风音频；reference=同时刻播放参考窗；
        residual_ratio=NLMS 残差/原始能量比（None=消波器不可用）。
        返回 {drop, reason, env_corr, band_corr}。drop=True 仅当双信号
        同时超标且参考能量足够；其余一律放行并如实给 reason。"""
        cand = np.asarray(candidate, dtype=np.float32).reshape(-1)
        ref = np.asarray(reference, dtype=np.float32).reshape(-1)

        out = {"drop": False, "reason": "pass",
               "env_corr": 0.0, "band_corr": 0.0}
        if cand.size < _FRAME * MIN_FRAMES or ref.size < _FRAME * MIN_FRAMES:
            out["reason"] = "too_short"
            return out
        if float(np.sqrt(np.mean(ref.astype(np.float64) ** 2))) < MIN_REF_RMS:
            out["reason"] = "ref_quiet"       # 她几乎没在放东西——无从解释
            return out

        env_c, env_off = _corr_norm(_envelope(cand), _envelope(ref),
                                    return_offset=True)
        out["env_corr"] = round(env_c, 4)
        out["_env_off"] = int(env_off) * _HOP   # 帧偏移→样本偏移（对齐点）
        # 包络不重合 = 节奏对不上 = 不是她这句话的回声，早退省 FFT。
        # 例外：包络本身无形状（长连续语音/持续元音段，归一化后近恒平
        # → 相关恒 0）——此时早退会把真回声放进来了，交给频带指纹兜底
        # （2026-11-18 测试实锤：全段无停顿的合成语音 env=0 误放行）。
        env_has_shape = float(np.std(_envelope(cand))) > 0.05
        # 平坦包络（长连续语音）时 env 阈值折半——包络信号本身退化，
        # 判据重心移到频带指纹（真实 TTS 长句实锤场景）。
        env_gate = self.th_env if env_has_shape else self.th_env * 0.5
        if env_c < self.th_env * 0.75 and env_has_shape:
            out["reason"] = "envelope_mismatch"
            return out

        # band 策略随包络形状切换：有形状 → 在包络最优对齐点截段比对
        # （统计纯净）；平坦（纯持续音/拖长元音）→ 全窗比对——平坦段
        # 的对齐点本身无意义，截段错位反把 band 拖崩（2026-11-18 实锤：
        # 纯音段全窗 0.466 → 截段 0.179 误打断）。
        bc = self._band_corr(cand, ref, env_off_samples=out["_env_off"]
                             if env_has_shape else 0)
        out.pop("_env_off", None)
        out["band_corr"] = round(bc, 4)
        acoustic_echo = env_c >= env_gate and bc >= self.th_band
        # env≥0.95 豁免路径必须**主频复核**——方形包络歧义实锤（短方
        # 包络在长包络序列里总找到完美匹配，2026-11-18 用户插话 env
        # 0.998 band 0.235 险些被判回声）：稳态长音段 band 退化时，比
        # 对候选与参考的 rFFT 主峰——不同频谱来源主峰差 >12% 不定罪。
        if not acoustic_echo and env_c >= 0.95 and bc < self.th_band:
            fc, fr = _dominant_freq(cand), _dominant_freq(ref)
            out["dom_freq"] = (round(fc, 1), round(fr, 1))
            if fr > 0 and abs(fc - fr) / max(fr, 1.0) <= 0.12:
                acoustic_echo = True
                out["reason"] = "echo_by_env_dominant_freq"

        # 消波器旁证：残差还剩多少能量。真回声经 NLMS 后残差应被压扁；
        # 近端说话残留多。旁证只在一侧信号稍欠时做"补刀"，不单独定罪。
        if acoustic_echo:
            out["reason"] = "echo_like"
            out["drop"] = True
        elif residual_ratio is not None and bc >= self.th_band * 0.9 \
                and float(residual_ratio) < 0.20:
            out["reason"] = "echo_by_residual"
            out["drop"] = True
        else:
            out["reason"] = "near_end_or_uncertain"
        return out

    def _band_corr(self, cand: np.ndarray, ref: np.ndarray,
                   env_off_samples: int = 0) -> float:
        # 先按包络最优对齐点截取 ref 的对应段——band 指纹只在"候选对应
        # 的那段参考"上比对。全窗 z 归一会把 cand 之外的语音内容稀释进
        # 统计，短候选（~128ms）相关被压低 0.05~0.3（2026-11-18 明细实锤：
        # env 0.984 完美对齐而 band 0.578 差线）。
        if env_off_samples:
            lo = max(0, int(env_off_samples))
            seg = ref[lo:lo + cand.size]
            if seg.size >= _FRAME * MIN_FRAMES:
                ref = seg
        mc, mr = _band_matrix(cand), _band_matrix(ref)
        if mc.shape[0] < MIN_FRAMES or mr.shape[0] < MIN_FRAMES:
            return 0.0
        # 逐带 z 归一后摊平成指纹向量再整体相关（对频响畸变稳健）
        def _z(m):
            mu = m.mean(axis=0, keepdims=True)
            sd = m.std(axis=0, keepdims=True)
            return ((m - mu) / np.maximum(sd, 1e-6)).reshape(-1)
        return _corr_norm(_z(mc), _z(mr), margin=4)
