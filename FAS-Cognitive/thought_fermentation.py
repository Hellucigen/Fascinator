# -*- coding: utf-8 -*-
"""thought_fermentation —— 思想发酵与认知增量（2026-11-12 认知发展系统）。

定位（任务书红线）：**纯认知层，绝不绑定表达许可**。思想可以产生、发展、
保留、修正、消失，而不必成为一句话。表达体系（v2 评估/审计/冷却）原样
独立；本模块只做三件事：

  1. Cognitive Delta：对一条念头，度量它的**知识邻域**自上次快照以来
     是否真的变了（新关联/权重强化/知识固化/事实沉淀/置信回落）——
     严格对照快照判增量，同状态重复检查=零增量（伪增量天然不可能）；
     同一材料在邻域真实演化时可多次产生不同增量。
  2. 思想发酵状态机：新产生→正在发展→(等待更多信息|已形成观点)→
     已分享→(继续发展|已被修正)；失去价值=等待超时→faded（由衰减
     体系执行实际出局，本模块只做估值）。
  3. 认知保护：真发展（delta≥阈值）为念头**续命**（hold_until=now+
     HOLD_T）——长期意图在无表达机会时持续存在；价值消失后 hold 过期，
     自然衰减出局（不买永生，只买时间）。

快照只取知识面（度数/置信/邻边权和/事实边数），**不含 activation**——
激活涨落是注意力不是认知，计分会把衰减当发展（伪增量的另一种形态）。

集成点（cc 三处小钩，见 continuous_cognition._decay_intentions/_stamp_shared）：
  · stale 窗口 ×hold_multiplier（发展中的念头不该 30 分钟就 stale 出局）
  · 衰减 damp 下限（发展中的念头半衰期 ×2 以上）
  · discard floor（hold 期内不衰减出局，托底悬挂）
  · _stamp_shared 时 mark_shared（已分享——已分享的思想仍可继续发展）

兴趣接线：delta≥阈值时对主 basis 发 note_interest("signal")——兴趣从
认知活动自然积累（多次访问/新关联/冲突），不是固定分数。事件在 cc 的
锁外统一发射（note_interest 内部取 kg._lock，锁内调用会死锁）。
"""
import time

# 发酵状态
S_NEW = "new"                 # 新产生
S_DEV = "developing"          # 正在发展
S_WAIT = "waiting"            # 等待更多信息
S_FORMED = "formed"           # 已形成观点
S_SHARED = "shared"           # 已分享
S_REVISED = "revised"         # 已被修正
S_FADED = "faded"             # 已失去价值

ACTIVE_HOLD = {S_NEW, S_DEV, S_WAIT, S_FORMED, S_REVISED}   # 值得续命的状态
# S_NEW 加入（2026-11-20 婴儿期死亡修复）：新产生的念头正处于最脆弱的
# 窗口——ensure 的 hold_until=0 使出生后首轮 decay 即出局（11-19 观察实
# 锤 12/12 digestion CI 全 discarded）。S_NEW 在 hold 有效期内同样享受
# 托底悬挂；hold 是有限期（HOLD_T）不买永生，且 stale 判定走 ea 层
# hold_until 有自己的独立时限——出生保护不构成无限滞留。
HOLD_T = 7200.0        # 一次真发展=续命 2h（不买永生）
WAIT_T = 3600.0        # developing 无增量 1h → 等待更多信息
FADE_T = 8 * 3600.0    # waiting 无增量 8h → faded（估值出局）
FORMED_T = 2.5         # 累计认知增量分 ≥2.5 → 已形成观点
DELTA_T = 0.4          # 单次有效增量门槛
# 增量种类权重（按认知意义）
W_NEW_EDGE = 0.5       # 新关联
W_WEIGHT = 0.4         # 邻边权重强化（Hebbian 巩固）
W_CONF_GAIN = 0.5      # 知识固化（置信上升）
W_CONF_DROP = 0.8      # 旧观点被推翻（最强认知事件）
W_NEW_FACT = 0.6       # 新事实沉淀（sediment 产出）
W_REL_VERIFIED = 0.6   # 跨经历关系成熟（候选→已验证棘轮，P3）
_FACT_RELS = ("类型", "属于", "定义")


def ensure(ea, now=None):
    """惰性初始化发酵账（新产生）。now 由调用方传（虚拟时钟可测）。"""
    ferm = ea.get("ferm")
    if isinstance(ferm, dict) and ferm.get("state"):
        return ferm
    now = float(now or time.time())
    ferm = {"state": S_NEW, "since": now, "score": 0.0, "deltas": 0,
            "last_delta_ts": now, "hold_until": 0.0,
            "kinds": [], "snap": {}}
    ea["ferm"] = ferm
    return ferm


def _snapshot(kg, basis):
    """知识面快照：basis 邻域的 度数/置信/邻边权和/事实边数/关系成熟度。
    只读。"""
    deg, conf, wsum, facts = {}, {}, 0.0, 0
    brv = 0.0
    vcand = 0
    for nid in basis[:8]:
        n = kg.nodes.get(nid)
        if n is None:
            continue
        outs = kg.get_out_edges(nid)
        ins = kg.get_in_edges(nid)
        deg[nid] = len(outs) + len(ins)
        conf[nid] = round(float(n.confidence or 0.0), 3)
        for e in outs + ins:
            wsum += float(e.weight or 0.0)
            if str(e.relation) in _FACT_RELS:
                facts += 1
            ea = e.extra_attrs if isinstance(e.extra_attrs, dict) else {}
            if (str(e.relation) == "候选关联"
                    and ea.get("rel_status") == "verified"):
                vcand += 1                  # P3 关系成熟信号（候选→已验证）
            brt = float(ea.get("belief_revised_ts") or 0.0)
            if brt > brv:
                brv = brt
    return {"deg": deg, "conf": conf, "w": round(wsum, 2), "facts": facts,
            "brv": round(brv, 1), "vcand": vcand,
            "at": round(time.time(), 1)}


def compute_delta(kg, ci, snap_old):
    """对照快照计算认知增量。返回 {"score","kinds","snap","top"}。
    零变化 → score=0（伪增量天然不可能：不对照旧快照就无增量可言）。"""
    ea = ci.extra_attrs or {}
    basis = [str(b) for b in (ea.get("basis") or [])][:8]
    snap = _snapshot(kg, basis)
    kinds, score, top = [], 0.0, ""
    if not snap_old:
        return {"score": 0.0, "kinds": kinds, "snap": snap, "top": ""}
    old_deg = snap_old.get("deg") or {}
    old_conf = snap_old.get("conf") or {}
    dw = round(snap["w"] - float(snap_old.get("w") or 0.0), 2)
    df = snap["facts"] - int(snap_old.get("facts") or 0)
    # ① 新关联：任一 basis 度数上升
    for nid, d0 in old_deg.items():
        if snap["deg"].get(nid, 0) > d0:
            kinds.append("new_edge")
            score += W_NEW_EDGE
            top = top or nid
            break
    # ② 邻边强化（Hebbian 巩固）
    if dw >= 0.1:
        kinds.append("weight_gain")
        score += min(0.8, abs(dw))
    # ③/④ 知识固化 / 旧观点被推翻
    for nid, c0 in old_conf.items():
        c1 = snap["conf"].get(nid, c0)
        if c1 - c0 >= 0.03:
            kinds.append("conf_gain")
            score += W_CONF_GAIN
        elif c0 - c1 >= 0.05:
            kinds.append("conf_drop")
            score += W_CONF_DROP
            top = top or nid
    # ⑤ 新事实沉淀
    if df > 0:
        kinds.append("new_fact")
        score += W_NEW_FACT * df
    # ⑥ 观点修订信号（2026-11-12 belief_revision）：basis 邻接边出现
    # 晚于上快照的修订时间戳 → 真实观点修订事件（不伪造：无修订则
    # brv 不变）。conf_drop 之外的第二个 revised 触发源。
    if snap_old and float(snap.get("brv") or 0.0) > float(
            snap_old.get("brv") or 0.0) + 1.0:
        kinds.append("belief_revised")
        score += W_CONF_DROP
        top = top or "belief_revised"
    # ⑦ 关系成熟信号（2026-11-13 P3 桥）：候选关联边升 verified（独立
    # 来源≥2 确认）→ 关系性知识成熟的认知事件。单向棘轮（verified 不
    # 降回 candidate）→ 计数只增不减 → 伪增量不可能。
    if snap_old and int(snap.get("vcand") or 0) > int(
            snap_old.get("vcand") or 0):
        kinds.append("rel_verified")
        score += W_REL_VERIFIED
        top = top or "rel_verified"
    return {"score": round(score, 3), "kinds": kinds, "snap": snap,
            "top": top}


def tick(kg, n, ea, now=None):
    """单次发酵推进（cc 衰减循环内、kg 锁内调用；只读 kg+写自身 ea）。
    返回 {"delta_score", "kinds", "interest_basis"}——interest 事件由
    调用方在**锁外**发射（note_interest 内部取锁）。"""
    now = float(now or time.time())
    ferm = ensure(ea, now)
    st = str(ferm.get("state") or S_NEW)
    d = compute_delta(kg, n, ferm.get("snap") or {})
    ferm["snap"] = d["snap"]                     # 快照每次推进都刷新
    score, kinds = d["score"], list(d["kinds"])
    meaningful = score >= DELTA_T
    if meaningful:
        ferm["deltas"] = int(ferm.get("deltas") or 0) + 1
        ferm["score"] = round(float(ferm.get("score") or 0.0) + score, 3)
        ferm["last_delta_ts"] = now
        ferm["hold_until"] = now + HOLD_T        # 真发展=续命
        for k in kinds:
            if k not in ferm["kinds"][-6:]:
                ferm["kinds"] = (ferm["kinds"][-5:] + [k])
    # ── 状态机 ────────────────────────────────────────────────
    if ("conf_drop" in kinds or "belief_revised" in kinds)             and st in (S_NEW, S_DEV, S_WAIT, S_FORMED, S_SHARED):
        # 旧观点被推翻：从任何活跃态进入"已被修正"（发展中被推翻同样
        # 是修正——不该等成形才承认）
        ferm["state"], ferm["since"] = S_REVISED, now
    elif st == S_NEW and meaningful:
        ferm["state"], ferm["since"] = S_DEV, now
    elif st in (S_DEV, S_SHARED, S_REVISED) and meaningful:
        # 被修正的思想继续吸收新证据=回到发展中（修正不是终点）；已分享
        # 的思想仍可继续发展
        ferm["state"], ferm["since"] = S_DEV, now
    if (ferm["state"] in (S_NEW, S_DEV)
            and float(ferm.get("score") or 0.0) >= FORMED_T):
        # 累计认知增量达标 → 已形成观点（FORMED_T 之前定义未使用）
        ferm["state"], ferm["since"] = S_FORMED, now
    elif st in (S_NEW, S_DEV) and not meaningful:
        if now - float(ferm.get("since") or now) >= WAIT_T \
                and now - float(ferm.get("last_delta_ts") or now) >= WAIT_T:
            ferm["state"], ferm["since"] = S_WAIT, now   # 等待更多信息
    # formed 不降级（已形成的观点靠 revised/新证据演进，不靠沉默）
    # 等待超时 → 失去价值（估值；实际出局仍由衰减体系执行）
    if ferm["state"] == S_WAIT:
        if now - float(ferm.get("since") or now) >= FADE_T:
            ferm["state"], ferm["since"] = S_FADED, now
    # ── P1 桥：已送达思想的重入候选（2026-11-12 表达闭环）────────
    # 活跃发酵态 + 真发展 + 节点还停在 EXPRESSED（送达后终点）→
    # **reopen**：status 回 READY（重入候选池）+ viewpoint_ts=now——
    # 复用 11-11 表达重构的豁免机制：观点_ts 晚于全部材料分享戳 →
    # P1/_is_duplicate_recent 判为"同材料上的新结论"，不是复读。
    # 防"无限重表达"：reopen 只在真发展（meaningful）时发生；重表达
    # 后材料分享戳=表达时刻 > viewpoint_ts → 豁免自动失效，需要下一
    # 次真发展才能再次 reopen。faded/DISCARDED 不 reopen（§三-5）。
    if (ferm["state"] in (S_DEV, S_FORMED, S_REVISED)
            and meaningful
            and str(ea.get("status") or "") == "expressed"):
        ea["status"] = "ready"                   # 与 ST_READY 同值
        ea["viewpoint_ts"] = now
        ea["reopen_ts"] = now
        ferm["reopen_count"] = int(ferm.get("reopen_count") or 0) + 1
    # faded 不改 status、不删知识——v2 候选过滤跳过 faded（§三-5），
    # 衰减体系随后自然收尾
    return {"delta_score": score, "kinds": kinds,
            "interest_basis": (d["top"] or
                               ((ea.get("basis") or [""])[0]))
                              if meaningful else ""}


def hold_multiplier(ea):
    """stale 窗口倍率：发展/等待/成形/被修正的念头 ×4（3h→2h 级等待
    不该 30 分钟就 stale 出局——长期意图）；新产生/已分享/失去价值 ×1。"""
    ferm = ea.get("ferm") if isinstance(ea.get("ferm"), dict) else {}
    return 4.0 if str(ferm.get("state") or "") in ACTIVE_HOLD else 1.0


def damp_floor(ea):
    """衰减 damp 下限：发展中/成形/被修正 ≥0.7（半衰期 ×2+），等待
    ≥0.5；新产生/已分享/失去价值不干预（0.0=无下限）。"""
    ferm = ea.get("ferm") if isinstance(ea.get("ferm"), dict) else {}
    st = str(ferm.get("state") or "")
    if st in (S_DEV, S_FORMED, S_REVISED):
        return 0.7
    if st == S_WAIT:
        return 0.5
    return 0.0


def discard_hold(ea, now=None):
    """hold 期内不衰减出局（托底悬挂）：只在**真发展后 2h 内**有效——
    买时间不买永生，价值消失后照常衰减。"""
    ferm = ea.get("ferm") if isinstance(ea.get("ferm"), dict) else {}
    now = float(now or time.time())
    return (str(ferm.get("state") or "") in ACTIVE_HOLD
            and now < float(ferm.get("hold_until") or 0.0))


def mark_shared(ea, now=None):
    """送达回执同步：已分享（_stamp_shared 调用点）。"""
    ferm = ensure(ea)
    ferm["state"] = S_SHARED
    ferm["since"] = float(now or time.time())


def is_valuable(ea):
    """估值：发展/等待/成形/被修正=仍有认知价值（兴趣/探索倾向的依据）。"""
    ferm = ea.get("ferm") if isinstance(ea.get("ferm"), dict) else {}
    return str(ferm.get("state") or "") in ACTIVE_HOLD
