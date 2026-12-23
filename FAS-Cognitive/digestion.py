# -*- coding: utf-8 -*-
"""digestion.py — 经历消化：材料 → 认知增量 → 新念头（2026-11-12 发酵器）。

定位（审计 P0）：她独处时安静的结构性根因是"经历入图"与"经历变成想
说的话"之间缺一环——517 个新节点/天，0 个转化为观点念头。本模块补的
就是这一环：扫描未消化的真实经历（digest/深读/体验，**带正文与出处
的**），对每条做确定性认知增量分类，把真正有增量的生成 digestion CI
（READY，进现有 v2 全链），无增量的保持安静。

纪律：
  · 零 LLM：增量分类是确定性规则；观点的"成文"交给表达生成层（她
    表达时按材料组织语言），审计层保证推论不冒充事实（epistemic 标注
    注入审查上下文，推论句无据会被判 factual 而逼成 inner 观点）。
  · 与 thought_fermentation 衔接：本模块只负责"出生"（新念头+发酵账
    初始化 TF.ensure），出生后的**发展/保护/衰减**全部归 TF 状态机。
  · 与去重体系衔接：同材料只消化一次（digested_ts 标记随图持久）；
    产物走 v2 全链（duplicate_recent/P1/审计原样）——同主题新发现由
    "材料更新或新料入 basis"天然形成新 CI（审计场景 2 已验证）。
  · 只吃有正文的经历（text 非空 + value∈{high,medium}）；标题/摘要
    级材料不冒充已消化。
  · 每拍限量（默认 2 条），单条失败不拦整体；节点零冗余（CI 唯一
    由 source_act+digestion_type 决定，重复跑不重造）。
"""
import logging
import re
import time

logger = logging.getLogger("digestion")

# 增量类型 → CI 语义
DIGESTION_TYPES = ("question", "link", "observe")
_SWEEP_INTERVAL_S = 600          # 兜底扫描间隔（cc 侧节流）
_MAX_PER_BEAT = 2                # 每拍最多生成的消化念头数
_FRESH_WINDOW_S = 24 * 3600      # 只消化 24h 内的经历

# 命中实体的排除前缀（脚手架/枢纽/库转储不作为"新概念"）
_NOISE_PREFIX = ("PTCG", "时点_", "话语_", "回答记录", "搜索记录_",
                 "文件操作记录", "Activity_", "user_expression",
                 "能力_", "反思_", "情境:", "状态:", "思考_", "eye_")


def _alias_of(kg, nid: str):
    """实体别名判同（2026-11-17 "卡内基梅隆/Carnegie Mellon" 重复实修）：
    同名不同语变体在图里是两个节点，材料身份判重对不上号——防伪全链
    被换皮绕过。用现成 embedding（bge-base 本地，非 LLM）在概念层找
    语义≥0.88 的既有节点；命中且其一含 ASCII 其一纯中文 → 视为变体，
    归到**已被认识的那个**（优先有分享戳/更早创建的）。embedding
    不可用→原样返回（宁漏不误伤）。"""
    try:
        from embedding_manager import get_embedding_manager
        em = get_embedding_manager()
        n = kg.nodes.get(nid)
        if n is None:
            return nid
        hits = em.search(str(nid), top_n=3)
        for h in hits or []:
            oid = str(h.get("id") or h.get("node") or "")
            if not oid or oid == nid:
                continue
            on = kg.nodes.get(oid)
            if on is None or on.graph_space != "semantic":
                continue
            if float(h.get("sim") or h.get("score") or 0.0) < 0.88:
                continue
            a1, a2 = str(nid), oid
            # 变体形态：一含 ASCII 字母一为纯中文（互译名典型特征）
            def _shape(x):
                import re as _r
                has_ascii = bool(_r.search(r"[A-Za-z]{3,}", x))
                has_cjk = bool(_r.search(r"[一-鿿]", x))
                return has_ascii, has_cjk
            s1, s2 = _shape(a1), _shape(a2)
            cross = (s1[0] and not s1[1]) and (s2[1] and not s2[0]) or                     (s2[0] and not s2[1]) and (s1[1] and not s1[0])
            if not cross:
                continue
            # 归到"被认识更久"的那个（有分享戳优先，其次创建早）
            def _known(x):
                ex = (kg.nodes.get(x).extra_attrs or {})                     if kg.nodes.get(x) else {}
                return (float(ex.get("last_shared_ts") or 0.0),
                        str(x))
            return max(a1, a2, key=_known) if a1 > a2 else max(a1, a2, key=_known)
        return nid
    except Exception:                          # noqa: BLE001
        return nid


def _entities_in(kg, text: str):
    """材料正文命中的真实语义概念（排除脚手架/枢纽；≥2 字）。"""
    ents = []
    try:
        with kg._lock:
            for nid, n in kg.nodes.items():
                i = str(nid)
                if (n.graph_space != "semantic" or len(i) < 2
                        or i.startswith(_NOISE_PREFIX) or ":" in i):
                    continue
                if i in text:
                    ents.append(i)
    except Exception:                          # noqa: BLE001
        pass
    return ents[:6]


def classify_increment(kg, act_node):
    """对一条已消化经历判定认知增量（确定性，零 LLM）。

    返回 dict：{"kind": question|link|observe|none,
                "concepts": [命中的语义概念],
                "note": 判定依据}
    · question：材料踩在图谱的"未知标记"上（真问题，值得说出）
    · link     ：材料同时连接了两个此前无关联的语义概念（联系发现）
    · observe  ：仅单概念命中（观察沉淀——不生成念头，只喂兴趣）
    """
    ea = act_node.extra_attrs or {}
    text = str(ea.get("text") or "")
    if len(text) < 12:
        return {"kind": "none", "concepts": [], "note": "正文过短"}
    ents = _entities_in(kg, text)
    if not ents:
        return {"kind": "none", "concepts": [],
                "note": "正文无已知概念（新事物——待学习，不冒充观点）"}
    # 疑问：概念挂着未知标记（她真的不知道的东西）
    try:
        from graph_model import is_live_unknown_id
        unk = [c for c in ents if is_live_unknown_id(kg, c)]
        if unk:
            return {"kind": "question", "concepts": unk,
                    "note": "踩在未解标记上"}
    except Exception:                          # noqa: BLE001
        pass
    # 联系发现：两个概念此前无直接边，而这段经历把它们放到了一起
    if len(ents) >= 2:
        a, b = ents[0], ents[1]
        linked = False
        try:
            with kg._lock:
                for e in kg.get_out_edges(a) + kg.get_in_edges(a):
                    if str(getattr(e, "src") or "") == b or \
                            str(getattr(e, "dst") or "") == b:
                        linked = True
                        break
        except Exception:                      # noqa: BLE001
            linked = False
        # 别名归一（变体名不算两个概念）
        na, nb = _alias_of(kg, a), _alias_of(kg, b)
        if na == nb:
            return {"kind": "observe", "concepts": [na],
                    "note": "两名为同一实体的语变体（别名归一），非新联系"}
        if not linked:
            return {"kind": "link", "concepts": [na, nb],
                    "note": "两个此前无关联的概念被这段经历连接"}
    return {"kind": "observe", "concepts": ents[:1],
            "note": "单概念观察（沉淀，不成话）"}


def _make_digestion_ci(kg, act_node, inc, now):
    """把一条认知增量做成 digestion CI（READY，进现有 v2 全链）。"""
    from graph_model import Node
    ea_src = act_node.extra_attrs or {}
    kind = inc["kind"]
    concepts = inc["concepts"]
    act_id = str(act_node.id)
    # 幂等：同材料同类型不重造
    dup_guard = f"Activity_digestion_{hashlib8(act_id + kind)}"
    if kg.get_node(dup_guard) is not None:
        return None
    if kind == "question":
        text = (f"刚消化一条关于「{concepts[0]}」的经历，里面有个问题"
                f"我还没想明白——想搞清楚它到底是什么情况。")
        goal = "information_seeking"
        illoc = "assertive"
        dact = "question"
    else:  # link
        text = (f"刚把「{concepts[0]}」和「{concepts[1]}」放在一起想了想"
                f"——它们在我读的东西里碰到了一起，这层联系我之前没有。")
        goal = "share_related_knowledge"
        illoc = "assertive"
        dact = "information_statement"
    basis = [act_id] + concepts[:3]
    ci = Node(id=dup_guard, weight=0.5, label="intention",
              graph_space="self",
              extra_attrs={
                  "type": "communication_intention", "kind": "communication",
                  "status": "ready", "activation": 1.0, "score": 1.0,
                  "rehearsal_base": 1.0, "basis": basis, "goal": None,
                  "illocutionary_act": illoc, "dialogue_act": dact,
                  "reply_goal": goal, "explain": {"concentration": 0.5},
                  "created": time.strftime("%Y/%m/%d %H:%M:%S"),
                  "born_ts": now, "last_change_ts": now, "born_pulse": 0,
                  # 发酵溯源链（审计可查：观点从哪段经历来）
                  "digestion_type": kind, "source_act": act_id,
                  "source_urls": list(ea_src.get("urls") or [])[:2],
                  "epistemic": "inference",     # 推论——不冒充原文事实
                  "increment_note": inc["note"],
              })
    if not kg.add_node(ci):
        return None
    # 意图家族塑造（2026-11-23）：按证据/情绪/未知标记定型 reply_goal，
    # 修掉"创建点写死分享→共情/追问/延续永不出现"的问题。已填字段时
    # shape_ci 会跳过，故 question 分支的 inquiry 保持；link 分支则可能被
    # 升级为共情（材料带情绪）或延续（用户相关经历）。fail-soft。
    try:
        import intent_shaping as _IS
        _IS.shape_ci(kg, ci, text=text, override=True,
                     force="inquiry" if kind == "question" else None,
                     context={"user_related": bool(
                         "用户" in str(ea_src.get("text") or ""))})
    except Exception:                          # noqa: BLE001
        pass
    # 发酵账初始化（TF 状态机接管后续发展）+ 出生存活窗 + 兴趣接线
    # （2026-11-20 婴儿期死亡修复）：ensure 初始化 hold_until=0.0，而
    # TF 的真续命只发生在 delta 达标的 tick——新生 CI 在首次有效轮转前
    # 已被 decay/stale 出局（11-19 观察实锤 12/12 discarded）。出生即给
    # 一个有限期 hold（复用 TF.HOLD_T=2h 常量，不造新参数）：窗口内
    # decay 托底悬挂、stale 不出局；hold 过期后原有衰减/淘汰照常——
    # 买时间不买永生。不覆盖任何既有 hold（新 CI 无既有 hold）。
    try:
        import thought_fermentation as _TF
        _ferm = _TF.ensure(ci.extra_attrs, now)
        _ferm["hold_until"] = float(now) + _TF.HOLD_T
        ci.extra_attrs["hold_until"] = _ferm["hold_until"]   # v2/stale 判定读 ea 层
    except Exception:                          # noqa: BLE001
        pass
    for c in concepts[:2]:
        try:
            from graph_model import Edge
            kg.add_edge(Edge(src=act_id, dst=c, relation="涉及", weight=0.5,
                             extra_attrs={"digestion_leg": True}))
        except Exception:                      # noqa: BLE001
            pass
    logger.info("[Digestion] %s 增量念头: %s (%s)", act_id[:40], kind,
                "、".join(concepts[:2]))
    return ci


def hashlib8(s: str) -> str:
    import hashlib
    return hashlib.md5(s.encode("utf-8")).hexdigest()[:10]


def _steam_companion(kg, state, now):
    """Steam 陪伴念头（③供给侧）：今天他开了什么游戏——关于共同生活的
    观察，她最自然的话题源。每天最多 1 条；确定性零 LLM。
    返回生成的 CI 或 None。"""
    st = state.setdefault("steam_companion", {})
    today = time.strftime("%Y-%m-%d")
    if st.get("last_day") == today:
        return None
    starts = []
    try:
        with kg._lock:
            for nid, n in kg.nodes.items():
                if not str(nid).startswith("Steam_game_started"):
                    continue
                ca = getattr(n, "created", None)
                ct = 0.0
                if ca:
                    import datetime as _dt
                    try:
                        ct = _dt.datetime.strptime(str(ca)[:19],
                                                   "%Y/%m/%d %H:%M:%S")\
                            .timestamp()
                    except ValueError:
                        ct = 0.0
                if now - ct <= 24 * 3600:
                    # 游戏名的唯一真实持有处是节点的 extra_attrs.game：
                    # 写入侧（app.py）构造 id 为 Steam_{kind}_{ts}，从不含名字。
                    # 在持有节点时一并取出，之后绝不从 id 字符串反推。
                    ea = getattr(n, "extra_attrs", None) or {}
                    game = str(ea.get("game") or "").strip()
                    starts.append((ct, str(nid), game))
    except Exception:                          # noqa: BLE001
        return None
    if not starts:
        return None
    starts.sort(reverse=True)
    latest = starts[0]
    latest_nid = latest[1]
    # 根治：直取节点属性，不再从 id 剥——id 里只有 kind + 时间戳。
    # 缺 game 时降级为泛称「游戏」，绝不把时间戳当名字念出。
    game = latest[2] or "游戏"
    text = (f"他今天打开了 {len(starts)} 次游戏，最新一次是「{game[:24]}」"
            f"。也不知道这一局他打得顺不顺。")
    from graph_model import Node
    anchor = kg.nodes.get(latest_nid)
    cid = f"Activity_digestion_steam陪伴_{int(now * 1000)}"
    ci = Node(id=cid, weight=0.5, label="intention", graph_space="self",
              extra_attrs={
                  "type": "communication_intention", "kind": "communication",
                  "status": "ready", "activation": 0.9, "score": 0.9,
                  "rehearsal_base": 0.9,
                  "basis": ([latest_nid] if anchor is not None else [])
                  + ["用户"],
                  "goal": None, "illocutionary_act": "assertive",
                  "dialogue_act": "information_statement",
                  "reply_goal": "share_related_knowledge",
                  "explain": {"concentration": 0.4},
                  "created": time.strftime("%Y/%m/%d %H:%M:%S"),
                  "born_ts": now, "last_change_ts": now, "born_pulse": 0,
                  "digestion_type": "companion",
                  "source_act": latest_nid, "source_urls": [],
                  "epistemic": "interpret",   # 陪伴观察=她的解读，非事实
                  "increment_note": f"今日 Steam 启动 {len(starts)} 次",
                  "text": text})
    if not kg.add_node(ci):
        return None
    # 陪伴观察 = 用户经历 → 塑造为"延续话题"（走社交动机闸）
    try:
        import intent_shaping as _IS
        _IS.shape_ci(kg, ci, text=text, override=True,
                     context={"user_related": True})
    except Exception:                          # noqa: BLE001
        pass
    try:
        import thought_fermentation as _TF
        _TF.ensure(ci.extra_attrs, now)
    except Exception:                          # noqa: BLE001
        pass
    st["last_day"] = today
    st["last_ts"] = now
    logger.info("[Digestion] Steam 陪伴念头: %s", text[:60])
    return ci


def beat(kg, state, now=None, max_n: int = _MAX_PER_BEAT):
    """消化兜底扫：24h 内未消化的 high/medium 体验 → 认知增量 → CI。

    返回 {"digested": N, "made": N, "skipped": M}。幂等：材料节点盖
    digested_ts（随图持久），异常后自然恢复（未标记的下拍重扫）。"""
    now = float(now or time.time())
    st = state.setdefault("digestion", {})
    st["last_ts"] = now
    # Steam 陪伴念头（③供给侧：关于共同生活的观察，每天 1 条）
    try:
        _comp = _steam_companion(kg, state, now)
        if _comp is not None:
            made = 1                          # 陪伴念头计入产出
    except Exception:                          # noqa: BLE001
        logger.debug("[Digestion] Steam 陪伴失败（不拦）", exc_info=True)
    cutoff = now - _FRESH_WINDOW_S
    made, skipped = 0, 0
    try:
        with kg._lock:
            def _fermentable(n):
                ea = n.extra_attrs or {}
                v = ea.get("value")
                txt = str(ea.get("text") or "")
                # high/medium 直接收；low 需正文摘要≥150 字（2026-11-12
                # 供给侧放宽：browse 深读抓到正文的 low 体验有料可发酵，
                # 纯标题级仍排除）
                return (ea.get("type") == "activity_experience"
                        and not ea.get("digested_ts")
                        and (v in ("high", "medium")
                             or (v == "low" and len(txt) >= 150)))
            fresh = [n for nid, n in kg.nodes.items()
                     if str(nid).startswith("Activity_")
                     and _fermentable(n)]
            fresh.sort(key=lambda n: str(getattr(n, "created") or ""),
                       reverse=True)
    except Exception:                          # noqa: BLE001
        # 2026-11-13 实修：此前这里的异常被静默吞掉（fresh.sort 的
        # n.get 对 Node 不存在）→ 发酵器上线以来每一次运行都是
        # 0,0,0 零产出。任何静默吞错至少要留下 traceback。
        logger.error("[Digestion] beat 收集阶段异常", exc_info=True)
        return {"digested": 0, "made": 0, "skipped": 0}
    for n in fresh:
        if made >= max_n:
            break
        ea = n.extra_attrs or {}
        # 新鲜度：created 串解析尽力而为
        try:
            import datetime as _dt
            ct = _dt.datetime.strptime(str(n.get("created"))[:19],
                                       "%Y/%m/%d %H:%M:%S").timestamp()
            if ct < cutoff:
                ea["digested_ts"] = now         # 过旧的直接标记跳过
                skipped += 1
                continue
        except Exception:                      # noqa: BLE001
            pass
        try:
            inc = classify_increment(kg, n)
            if inc["kind"] in ("none", "observe"):
                ea["digested_ts"] = now         # 无增量也标记（不重扫）
                skipped += 1
                continue
            ci = _make_digestion_ci(kg, n, inc, now)
            ea["digested_ts"] = now
            if ci is not None:
                made += 1
        except Exception:                      # noqa: BLE001
            logger.debug("[Digestion] 单条消化失败（不拦整体）",
                         exc_info=True)
            skipped += 1
    return {"digested": len(fresh), "made": made, "skipped": skipped}
