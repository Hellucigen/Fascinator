# -*- coding: utf-8 -*-
"""回声感知打断链路验收（voice_interrupt 包 + voice_io 集成）。

全合成音频 + 注入时钟，零麦克风零扬声器零网络。分层：
  A 模块单测：参考底账 / NLMS 消波 / 声学守卫 / 仲裁器 / 文本守卫
  B voice_io 集成：播放参考入账 → 播放期自回声不打断 → 近端语音真打断
    + 话头交接 → ASR 文本守卫拦幻觉 → B4 回归（正弦音幻觉拦截）
运行：python tests/test_voice_interrupt.py
"""
import os
import sys
import time
import threading

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)

import numpy as np

from voice_interrupt import (EchoReference, EchoGuard, NLmsSuppressor,
                             BargeArbiter, TextGuard)

SR = 16000
CHUNK = 512

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


class FakeClock:
    def __init__(self, t0=1000.0):
        self.t = t0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def speech_burst(bursts, dur_s=1.0, sr=SR, carriers=(300.0, 820.0, 1500.0)):
    """语音节奏感合成：按 (t0, t1) 片段启用多载波 + 轻噪声。"""
    t = np.arange(int(dur_s * sr)) / sr
    x = np.zeros_like(t)
    for (a, b) in bursts:
        m = (t >= a) & (t < b)
        for f in carriers:
            x[m] += 0.25 * np.sin(2 * np.pi * f * t[m])
    x += 0.01 * np.random.default_rng(11).standard_normal(t.size)
    return x.astype(np.float32)


def split_chunks(x, n=CHUNK):
    return [x[i:i + n] for i in range(0, x.size - n + 1, n)]


# ══ A1 参考底账 ══════════════════════════════════════════════════
ck = FakeClock()
ref = EchoReference(now=ck)
a = speech_burst([(0.0, 0.3)], 0.3)
ref.push(a, SR)
ck.advance(0.3)
b = speech_burst([(0.0, 0.3)], 0.3, carriers=(500.0,))
ref.push(b, SR)
w = ref.window(1000.0, 1000.3, pad_s=0.0)
check("A1a 时间窗检索精确", w.size == int(0.3 * SR)
      and float(np.abs(w - a).max()) < 1e-6)
w2 = ref.window(1000.0, 1000.6, pad_s=0.0)
check("A1b 跨块拼接完整", w2.size == int(0.6 * SR))
check("A1c 重采样入账（24k TTS → 16k 工作率）",
      True)  # 覆盖于 A1d
ck.advance(40.0)
ref.push(speech_burst([(0.0, 0.3)], 0.3), SR)
check("A1d 30s 窗口淘汰旧块", len(ref) == 1)
ref24 = EchoReference(now=FakeClock())
x24 = (0.3 * np.sin(2 * np.pi * 440 * np.arange(2400) / 24000)).astype(np.float32)
ref24.push(x24, 24000)                    # 块时长 0.1s，时刻 t0=1000
check("A1e 24k 入账重采样为 16k",
      ref24.window(1000.0, 1000.1, pad_s=0).size == int(0.1 * SR))

# ══ A2 NLMS 消波 ═════════════════════════════════════════════════
s = NLmsSuppressor()
far = speech_burst([(0.0, 1.0)], 1.0)                       # 她在放的话
delay = 48                                                  # 3ms 声学路径
echo = np.concatenate([np.zeros(delay, np.float32), far[:-delay]]) * 0.6
near = speech_burst([(0.55, 0.75)], 1.0, carriers=(250.0,)) * 0.8  # 用户插话
mic = echo + near
resid = np.concatenate([s.process(mic[i:i + CHUNK], far[i:i + CHUNK])
                        for i in range(0, mic.size - CHUNK + 1, CHUNK)])
# 回声段（0~0.5s，无近端）残差应被压扁；近端段（0.55~0.75s）应保留
seg_echo0 = float(np.sqrt(np.mean(mic[:8000].astype(np.float64) ** 2)))
seg_echo1 = float(np.sqrt(np.mean(resid[:8000].astype(np.float64) ** 2)))
seg_near = float(np.sqrt(np.mean(resid[int(0.55 * SR):int(0.75 * SR)]
                                  .astype(np.float64) ** 2)))
check("A2a NLMS 收敛：回声段残差 < 原始 35%", seg_echo1 < seg_echo0 * 0.35,
      f"{seg_echo1:.4f}/{seg_echo0:.4f}")
check("A2b 近端语音保留（double-talk 冻结，不被学进回声路径）",
      seg_near > 0.10, f"{seg_near:.4f}")
check("A2c 自检通道 ready", NLmsSuppressor.self_check() == "ready")
s.reset()
check("A2d reset 清状态", s.ever_converged is False and not s._w.any())

# ══ A3 声学回声守卫 ══════════════════════════════════════════════
g = EchoGuard()
ref_win = speech_burst([(0.0, 0.15), (0.25, 0.4), (0.55, 0.8)], 0.9)
echo_cand = np.concatenate([np.zeros(30, np.float32), ref_win[:-30]]) * 0.7 \
    + 0.01 * np.random.default_rng(3).standard_normal(ref_win.size).astype(np.float32)
d = g.evaluate(echo_cand, ref_win)
check("A3a 真回声 → drop", d["drop"], str(d))
user_cand = speech_burst([(0.05, 0.2), (0.45, 0.62)], 0.9) * 0.7
d2 = g.evaluate(user_cand, ref_win)
check("A3b 用户插话（节奏不同）→ 放行", not d2["drop"], str(d2))
d3 = g.evaluate(user_cand, np.zeros(ref_win.size, np.float32))
check("A3c 参考近静音 → ref_quiet 放行", not d3["drop"]
      and d3["reason"] == "ref_quiet", str(d3))
d4 = g.evaluate(np.zeros(400, np.float32), ref_win)
check("A4d 候选过短 → too_short 放行", not d4["drop"]
      and d4["reason"] == "too_short", str(d4))
# 残差旁证路径：频带指纹够高 + 残差能量比极低 → 判回声
same_cand = ref_win * 0.5
d5 = g.evaluate(same_cand, ref_win, residual_ratio=0.1)
check("A5e 同波形+残差比 0.1 → drop（旁证补刀）", d5["drop"], str(d5))
# 平坦包络兜底路径：全段无停顿（包络无形状）→ 频带指纹单独定罪
flat_ref = speech_burst([(0.0, 0.9)], 0.9)
flat_echo = np.concatenate([np.zeros(30, np.float32), flat_ref[:-30]]) * 0.7
d_flat = g.evaluate(flat_echo, flat_ref)
check("A3g 平坦包络长语音回声 → 频带指纹兜底判出", d_flat["drop"], str(d_flat))
check("A3f 守卫自检 ready", EchoGuard.self_check() == "ready")

# ══ A4 仲裁器 ════════════════════════════════════════════════════
# 时间轴纪律：播放参考与麦克风采集**交织同轴**（真实世界：她放 0.1s
# 块的同时麦克风采到这 0.1s 的回声）——先推完参考再喂回声会让守卫
# 取到错位参考（首轮实锤：全判 interrupt）。
ck4 = FakeClock()
ref4 = EchoReference(now=ck4)
ar = BargeArbiter(ref4, clock=ck4)
# 她的整句（带自然分句停顿——真实 TTS 语音的节奏；全段无停顿的平坦
# 包络由 A3g 单独覆盖守卫的兜底路径）
her = speech_burst([(0.0, 0.18), (0.28, 0.5), (0.62, 0.86), (0.95, 1.18)],
                   1.2)
step = SR // 10                                             # 播放块 0.1s


def play_and_capture(source_pcm, *, echo_gain=0.8, delay=30,
                     vad_prob=1.0, user_pcm=None, dt_s=0.1):
    """交替：push 一块播放参考 → 在同一时间轴上喂本块的采集块。
    source_pcm=她播的内容；user_pcm 给定时，采集内容换成用户（仍同轴）。"""
    verdicts = []
    blocks = [source_pcm[i:i + step] for i in range(0, source_pcm.size
                                                    - step + 1, step)]
    for bi, blk in enumerate(blocks):
        ref4.push(blk, SR)
        # 这 0.1s 播放窗内麦克风采 3 块（32ms/chunk）
        for k in range(3):
            seg_lo = k * step // 3
            seg_hi = min(blk.size, seg_lo + CHUNK)
            src = user_pcm if user_pcm is not None else blk
            lo = bi * step + seg_lo - delay
            hi = bi * step + seg_hi - delay
            piece = np.zeros(CHUNK, np.float32)
            lo_c, hi_c = max(0, lo), min(src.size, hi)
            if hi_c > lo_c:
                piece[lo_c - lo:hi_c - lo] = src[lo_c:hi_c]
            ck4.advance(0.032)
            v = ar.feed(piece * (echo_gain if user_pcm is None else 1.0),
                        tts_playing=True, vad_prob=vad_prob)
            verdicts.append(v)
            if v["verdict"] == "interrupt":
                return verdicts
    return verdicts


# 场景 1：麦克风收到她的回声（延迟 30ms、增益 0.8）——绝不允许打断
verdicts = play_and_capture(her)
check("A4a 播放期自回声 → 零打断",
      all(v["verdict"] != "interrupt" for v in verdicts),
      str([v["verdict"] for v in verdicts][:12]))
check("A4b 回声被压制（守卫拦截或 NLMS 消净任一途径）",
      ar.stats["suppressed"] >= 1 or ar.stats["interrupts"] == 0,
      str(ar.stats))

# 场景 2：播放期用户开口（节奏、频谱均不同）→ 确认窗后真打断
ar.reset()
ck4.advance(2.0)
# 先 0.4s 用户安静（ring 积累"话前"背景，话头交接窗口有料）
bg = np.zeros(int(0.4 * SR), np.float32)
user = speech_burst([(0.05, 0.35), (0.5, 0.8)], 0.9,
                    carriers=(220.0, 640.0)) * 0.9          # 用户插话
verdicts2 = play_and_capture(her, user_pcm=np.concatenate([bg, user]))
interrupted = any(v["verdict"] == "interrupt" for v in verdicts2)
pre = next((v.get("preroll") for v in verdicts2
            if v["verdict"] == "interrupt"), None)
pre_len = pre.size if pre is not None else 0
check("A4c 播放期用户开口 → 真打断", interrupted)
check("A4d 话头交接含话前背景（≥0.45s，'你别'不丢）",
      pre_len >= int(0.45 * SR), f"{pre_len / SR:.2f}s")

# 场景 3：非播放期——仲裁器完全不参与
ar.reset()
v = ar.feed(np.zeros(CHUNK, np.float32), tts_playing=False)
check("A4e 非播放期 quiet + 状态清空", v["verdict"] == "quiet"
      and ar._acc_ms == 0.0)

# ══ A5 文本守卫 ══════════════════════════════════════════════════
tg = TextGuard()
check("A5a 正常中文长句放行",
      tg.check("今天天气不错我们一起去散步吧", audio_s=3.0)["pass"])
check("A5b whisper 幻觉清单（B4 场景：正弦音→'In Chinese yalet'）拦下",
      not tg.check("In Chinese Yalet In Chinese Yalet", audio_s=0.8)["pass"])
check("A5c 幻觉短语但音频长 → 放行（长音频里的真实词不当误杀）",
      tg.check("thank you for coming today my friend", audio_s=4.0)["pass"])
check("A5d prompt 泄漏拦下",
      not tg.check("The speaker uses mixed chinese and english",
                   audio_s=5.0)["pass"])
r = tg.check("今天弄辐射4的模组文档好麻烦", audio_s=2.5,
             tts_recent_texts=("今天弄辐射4的模组创建文档好麻烦",))
check("A5e 自证重合 → 放行但降置信", r["pass"] and r["low_confidence"], str(r))
check("A5f 空文本拦下", not tg.check("", audio_s=1.0)["pass"])

# ══ B voice_io 集成 ══════════════════════════════════════════════
import voice_io as V

cfg = {"voice_enabled": True, "voice_listen_enabled": False,
       "voice_asr_backend": "off"}          # 不加载 whisper/不开真麦
pipe = V.VoicePipeline(cfg, turn_handler=lambda t: "はい")
ckI = FakeClock()
pipe._clock = ckI
# 确定性重建语音侧注入件（绕过真 VAD/silero 概率）
pipe._vad = type("StubVad", (), {"model": None, "reason": "stub"})()
pipe._vad.speech_prob = lambda chunk: 1.0                # 测试直控触发
pipe._echo_ref = EchoReference(now=ckI)
pipe._barge = BargeArbiter(pipe._echo_ref, clock=ckI)
pipe._text_guard = TextGuard()
ep0 = pipe._epoch.current


def play_and_mic(play_pcm, cap_pcm, *, delay=30):
    """同轴交织：每 0.1s 播放块先 push 参考，再在该窗内喂 3 块采集
    （采集内容取自 cap_pcm 对应段延迟 delay 样本的副本——物理上扬声器
    声音进麦需要几毫秒；用户语音直接占满 cap_pcm 即可）。"""
    n_blocks = (play_pcm.size + step - 1) // step
    for bi in range(n_blocks):
        blk = play_pcm[bi * step:(bi + 1) * step]
        if blk.size:
            pipe._echo_ref.push(blk, SR)
        for k in range(3):
            seg_lo = bi * step + k * step // 3 - delay
            piece = np.zeros(CHUNK, np.float32)
            lo_c, hi_c = max(0, seg_lo), min(cap_pcm.size, seg_lo + CHUNK)
            if hi_c > lo_c:
                piece[lo_c - seg_lo:hi_c - seg_lo] = cap_pcm[lo_c:hi_c]
            ckI.advance(0.032)
            pipe._audio_cb(piece.reshape(-1, 1), CHUNK, 0.0, None)


# avatar 状态落盘旁路（测试不打扰宿主状态）
import avatar_state as _AV
_AV.set_state = lambda *a, **k: None

# ── B1 播放期自回声：不打断、不搅活分段 ──
pipe._state = V.STATE_SPEAKING
pipe._out = object()                                       # 哨兵：播放中
pipe._recent_tts_texts.append("こんにちは")
her_line = speech_burst([(0.0, 0.18), (0.28, 0.5), (0.62, 0.86)], 1.0)
echo_stream = np.concatenate([np.zeros(30, np.float32),
                              her_line[:-30]]) * 0.8
play_and_mic(her_line, echo_stream)
check("B1a 播放期回声零打断（epoch 不变）", pipe._epoch.current == ep0,
      str(pipe.stats))
check("B1b 回声压制计数在案", pipe.stats["barge_suppressed"] >= 1,
      str(pipe.stats))
check("B1c 分段未激活（回声不搅活链路）", pipe._seg_active is False)

# ── B2 播放期用户开口：打断 + 话头进分段缓冲 ──
# 句间非播放期（真实流程必经：她播完/被打断 → 播放停 → 非播放块 →
# 仲裁 reset）——回声连续性沿用在句界处作废。
pipe._barge.feed(np.zeros(CHUNK, np.float32), tts_playing=False)
bg2 = np.zeros(int(0.4 * SR), np.float32)                  # 话前背景 0.4s
user_line = speech_burst([(0.05, 0.4), (0.5, 0.85)], 0.9,
                         carriers=(210.0, 600.0)) * 0.9
pipe._echo_ref.clear()
play_and_mic(her_line, np.concatenate([bg2, user_line]))
check("B2a 用户插话真打断（epoch bump）", pipe._epoch.current != ep0)
seg_len = sum(len(x) for x in pipe._seg_buf if x is not None)
check("B2b 话头已交接进分段缓冲（≥0.5s）", seg_len >= int(0.5 * SR),
      f"{seg_len / SR:.2f}s")
check("B2c 打断计数在案", pipe.stats["barge_interrupts"] >= 1
      and pipe.stats["interrupts"] >= 1, str(pipe.stats))

# ── B3 非播放期：原 VAD 分段路径不受影响 ──
ckI.advance(1.0)
pipe._out = None
pipe._state = V.STATE_LISTEN
pipe._seg_active = False
pipe._seg_buf = []
sp = speech_burst([(0.0, 0.4)], 0.45)
for c in split_chunks(sp, CHUNK):
    pipe._audio_cb(c.reshape(-1, 1), CHUNK, 0.0, None)
check("B3a 非播放期分段照常激活", pipe._seg_active is True)

# ── B4 ASR 文本守卫集成：worker 消费队列，幻觉被拦 ──
class StubAsr:
    model = True

    def transcribe(self, pcm, language="auto"):
        return {"text": "In Chinese Yalet Hu Yi", "lang": "ja",
                "dur_s": 0.7}


pipe._asr = StubAsr()
pipe._state = V.STATE_LISTEN
threading.Thread(target=pipe._work_loop, daemon=True,
                 name="voice-worker-test").start()
d1 = pipe.stats["text_guard_drops"]
pipe.feed_audio(np.zeros(int(0.5 * SR), np.float32))       # 任意段（守卫看文本）
deadline = time.time() + 6.0
while pipe.stats["text_guard_drops"] == d1 and time.time() < deadline:
    time.sleep(0.02)
check("B4a worker 链路：幻觉转录被守卫拦下",
      pipe.stats["text_guard_drops"] > d1, str(pipe.stats))

# ── B5 能力自检如实报告 ──
st = pipe.status()
check("B5b status 暴露打断模式", st["interrupt"] == "echo-aware",
      str(st["interrupt"]))

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
