# -*- coding: utf-8 -*-
"""激素→情绪状态→表达链路 · 机械矩阵验收（2026-10-29）。
零 LLM、零网络：全部走真实装配（InternalState + ModulatorLab + CognitiveField
+ modulator_subgraph 投影），与 test_modulation_targets.py 同一装配先例。

覆盖（对应任务书 §1/§2 的机械层）：
  M1 每种激素：基线 / 低 / 高 / 倒U(受体非线性) / 虚拟时钟衰减 / 恢复一致性
  M2 参数矩阵：每种激素 × 14 个调制靶点 —— 方向正确、有界、**无串扰**
  M3 代码确认的组合：gaba×谷氨酸(拮抗) / 催产素×皮质醇(表达阈值对冲) /
     多巴胺×肾上腺素(探索速率拮抗)
  M4 化学背景进 prompt 的可达性（|level−0.5|>0.12 的渲染条件）
运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_hormone_chain_matrix.py
"""
import copy
import logging
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "FAS-Cognitive"))
logging.disable(logging.WARNING)

import config as C                                        # noqa: E402
from graph_model import KnowledgeGraph, Node              # noqa: E402
from internal_state import InternalState                  # noqa: E402
from cognitive_field import CognitiveField                # noqa: E402
from modulator_lab import ModulatorLab                    # noqa: E402
import modulator_subgraph as MS                           # noqa: E402

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    ok = bool(cond)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" +
          (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = []


def build():
    cfg = copy.deepcopy(C.DEFAULT_CONFIG)
    kg = KnowledgeGraph()
    kg.add_node(Node(id="Self", label="declarative-semantic",
                     graph_space="self"))
    d = tempfile.mkdtemp(prefix="fas_hormatrix_")
    TMP.append(d)
    st = InternalState(kg=kg, config=cfg, data_dir=d)
    st.sync_graph()
    MS.ensure_modulator_subgraph(kg, st, cfg)
    field = CognitiveField(config=cfg,
                           state_file=os.path.join(d, "cf_state.json"))
    MS.project_coefficients(kg, st, field.modulation, cfg)
    lab = ModulatorLab(kg, st, cfg)
    return cfg, kg, st, field, lab


def settled(layer, param, signals, tol=1e-12, cap=500):
    prev = None
    for _ in range(cap):
        layer.compute(signals)
        v = float(layer.get(param))
        if prev is not None and abs(v - prev) < tol:
            return v
        prev = v
    return prev


cfg, kg, st, field, lab = build()
HORMONES = list(st.modulator_names())
TARGETS = dict((cfg.get("modulator_system") or {}).get("targets") or {})
PARAMS = list(TARGETS.values())
EDGES = [(str(e[0]), str(e[2]), float(e[3]))
         for e in (cfg.get("modulator_system") or {}).get("edges") or []
         if str(e[2]).startswith("调制目标:")]

print(f"激素清单({len(HORMONES)}): {HORMONES}")
check("S1 激素清单=10 且含全部单胺/神经肽/氨基酸类",
      len(HORMONES) == 10 and
      {"dopamine", "norepinephrine", "acetylcholine", "cortisol", "adrenaline",
       "serotonin", "oxytocin", "endorphin", "gaba", "glutamate"} == set(HORMONES))

# ═══ M1 浓度→响应视图：基线/低/高/倒U/衰减/恢复 ═══
print("\n── M1 浓度→受体响应视图（每种激素）──")
base_snap = st.snapshot()
for h in HORMONES:
    b = float(st.modulator_baseline(h))
    lo_b = max(float(st.modulator_field(h, "min", 0.0)), b - 0.35)
    hi_b = min(float(st.modulator_field(h, "max", 1.0)), b + 0.45)
    over = float(st.modulator_field(h, "overload", 1.0))
    lv0 = st.modulator_level(h)
    # 全程曲线：低 → 中 → 过载点 → 顶格（顶格回压是设计内的倒U下行支）
    curve = {}
    for tag, tv in [("lo", lo_b), ("mid", b + 0.30), ("over", min(over, hi_b)),
                    ("max", float(st.modulator_field(h, "max", 1.0)))]:
        lab.dial(h, tv)
        curve[tag] = st.modulator_level(h)
    lv_lo, lv_mid = curve["lo"], curve["mid"]
    lv_over, lv_max = curve["over"], curve["max"]
    check(f"M1 {h}: 低浓度下行 / 峰区上行（顶格回压前）",
          lv_lo < lv0 - 0.02 and lv_mid > lv0 + 0.02,
          f"lo={lv_lo:.3f} base={lv0:.3f} mid={lv_mid:.3f}")
    if float(st.modulator_field(h, "max", 1.0)) > over + 1e-9:
        check(f"M1 {h}: 受体倒U（过载点后回落，'顶格非万能'）",
              lv_max <= lv_over + 1e-9,
              f"over={lv_over:.3f} max={lv_max:.3f}")
    # 虚拟时钟衰减（必须 open 会话；advance 不 open 是静默 no-op）
    lab.dial(h, hi_b)
    t0 = st.modulator_conc(h)
    with lab:
        r = lab.advance(60)
    t1 = st.modulator_conc(h)
    check(f"M1 {h}: 60min 虚拟衰减向基线回归（{t0:.2f}→{t1:.2f}）",
          r.get("ok") and t1 < t0 - 0.01, f"adv={r.get('error') or r.get('ok')}")
    st.restore(base_snap)
    check(f"M1 {h}: 恢复后浓度回到基线",
          abs(st.modulator_conc(h) - float((base_snap["modulators"][h] or {})
              .get("tonic", st.modulator_baseline(h)))) < 1e-6,
          f"{st.modulator_conc(h):.4f}")

# ═══ M2 参数矩阵：方向 / 有界 / 无串扰 ═══
print("\n── M2 每种激素 × 14 靶点（方向、有界、无串扰）──")
lay = field.modulation
dev_hi = 0.40          # 探针偏差（±），与受体无关的直接信号注入
issues = []
for h in HORMONES:
    wired = {}          # param → weight（该激素在 14 靶点上的接线）
    for (m, tgt, w) in EDGES:
        if m == h:
            wired[TARGETS[tgt.split(":", 1)[1]]] = w
    check(f"M2 {h}: 在参数靶点上有接线（≥1 条正权出边）", bool(wired), "")
    base_vals = {p: settled(lay, p, {}) for p in PARAMS}
    hi_vals = {p: settled(lay, p, {f"hormone.{h}": dev_hi}) for p in PARAMS}
    lo_vals = {p: settled(lay, p, {f"hormone.{h}": -dev_hi}) for p in PARAMS}
    for p, w in wired.items():
        d_hi = hi_vals[p] - base_vals[p]
        d_lo = lo_vals[p] - base_vals[p]
        want_hi = (d_hi > 1e-6) if w > 0 else (d_hi < -1e-6)
        want_lo = (d_lo < -1e-6) if w > 0 else (d_lo > 1e-6)
        if not (want_hi and want_lo):
            issues.append(f"{h}->{p} w={w} d_hi={d_hi:.4f} d_lo={d_lo:.4f}")
    # 无串扰：不在接线表里的参数必须原地不动
    cross = [p for p in PARAMS if p not in wired
             and abs(hi_vals[p] - base_vals[p]) > 1e-6]
    check(f"M2 {h}: 方向全部符合权重符号", not [i for i in issues
          if i.startswith(h + "->")], [i for i in issues if i.startswith(h)])
    check(f"M2 {h}: 无串扰（未接线靶点零位移）", not cross, cross)

# ═══ M3 代码确认的组合 ═══
print("\n── M3 组合：拮抗 / 对冲 / 叠加 ──")
P_GAIN = TARGETS["扩散增益"]
P_EXPR = TARGETS["表达阈值"]
P_EXPL = TARGETS["探索速率"]
b_gain = settled(lay, P_GAIN, {})
g_hi = settled(lay, P_GAIN, {"hormone.gaba": dev_hi})
gl_hi = settled(lay, P_GAIN, {"hormone.glutamate": dev_hi})
both = settled(lay, P_GAIN, {"hormone.gaba": dev_hi,
                             "hormone.glutamate": dev_hi})
check("M3 gaba×谷氨酸 在 扩散增益 上拮抗（等量反号→净≈0）",
      (g_hi - b_gain) < 0 < (gl_hi - b_gain)
      and abs(both - b_gain) < max(abs(g_hi - b_gain), abs(gl_hi - b_gain)) * 0.5,
      f"g={g_hi - b_gain:+.4f} gl={gl_hi - b_gain:+.4f} both={both - b_gain:+.4f}")
b_expr = settled(lay, P_EXPR, {})
oxy = settled(lay, P_EXPR, {"hormone.oxytocin": dev_hi})
cort = settled(lay, P_EXPR, {"hormone.cortisol": dev_hi})
mix = settled(lay, P_EXPR, {"hormone.oxytocin": dev_hi,
                            "hormone.cortisol": dev_hi})
check("M3 催产素×皮质醇 在 表达阈值 上对冲（−0.12 vs +0.10→净小）",
      (oxy - b_expr) < 0 < (cort - b_expr)
      and abs(mix - b_expr) < max(abs(oxy - b_expr), abs(cort - b_expr)),
      f"oxy={oxy - b_expr:+.4f} cort={cort - b_expr:+.4f} mix={mix - b_expr:+.4f}")
b_expl = settled(lay, P_EXPL, {})
da = settled(lay, P_EXPL, {"hormone.dopamine": dev_hi})
adr = settled(lay, P_EXPL, {"hormone.adrenaline": dev_hi})
check("M3 多巴胺×肾上腺素 在 探索速率 上拮抗（+0.2 vs −0.3）",
      (da - b_expl) > 0 > (adr - b_expl),
      f"da={da - b_expl:+.4f} adr={adr - b_expl:+.4f}")

# ═══ M4 化学背景进 prompt 的可达性 ═══
print("\n── M4 化学背景渲染可达性（|level−0.5|>0.12 才进 prompt）──")
for h in HORMONES:
    b = float(st.modulator_baseline(h))
    lo_b = max(float(st.modulator_field(h, "min", 0.0)), b - 0.35)
    over = float(st.modulator_field(h, "overload", 1.0))
    # 高位探针取"过载点"（受体响应峰值的设计点）。低基线激素（皮质醇/肾上腺
    # 素/内啡肽 baseline≤0.3）在 b+0.3 处 level 还没爬过 0.62 可见线——这
    # 是 level=受体(tonic−baseline) 的正确行为，不是断链。
    lab.dial(h, min(over, float(st.modulator_field(h, "max", 1.0))))
    vis_hi = abs(st.modulator_level(h) - 0.5) > 0.12
    lab.dial(h, lo_b)
    vis_lo = abs(st.modulator_level(h) - 0.5) > 0.12
    st.restore(base_snap)
    check(f"M4 {h}: 过载点/低浓度都在语言层可见",
          vis_hi and vis_lo, f"hi={vis_hi} lo={vis_lo}")

print("── 汇总 ──")
for d in TMP:
    try:
        import shutil
        shutil.rmtree(d, ignore_errors=True)
    except Exception:
        pass
if FAIL:
    print(f"失败 {len(FAIL)}/{N[0]}: {FAIL}")
    sys.exit(1)
print(f"通过 {N[0]} 条，全部通过")
