# -*- coding: utf-8 -*-
"""projects：她的"事业型"信息源活动（2026-11-10 扩建）。

表达素材 = 活动副产品。三件持续在做的事，各自产出**带出处**的话题：
  digest    晨报——每天上午把她在意的 top3 概念各搜一轮，汇总成
            "今天想的三件事"（搜索结果+链接入图，可被主动表达引用）
  n2        生词本——从用户话语里收割日语词，查证、记账、沉淀成
            "和你共同的事"（出处=用户原话片段，天然可citation）
  wiki      尖塔卡组笔记——把 sts2_sim 卡牌数据逐节整理成她自己的
            攻略 md 文件（进度入图，"笔记写到 37/210 张"是汇报素材）

纪律（与 browse/research 同一套）：
  · 一切联网走 ActivityLedger 日预算，调用即记账；
  · 只读外部接口，不写生产图之外的数据；写文件仅限 data/ 下自己的项目目录；
  · 体验入图带 concept，让既有的"有据表达→审计层"链路自然接管——
    这里不产生任何无出处断言。
"""
import json
import logging
import os
import re
import time

logger = logging.getLogger("projects")

_KANA = re.compile(r"[\u3041-\u30ffー]{2,12}")


def _data_dir(ctx):
    return (os.environ.get("FAS_LIVING_DATA_DIR")
            or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "data"))


def _ledger(ctx):
    from living_loop import shared_activity_ledger
    return shared_activity_ledger(os.path.join(_data_dir(ctx),
                                       "living_ledger.json"))


def _budget_ok(ctx, need=1):
    try:
        return _ledger(ctx).web_budget_left(int(ctx["config"].get(
            "living_loop_daily_web_budget", 40))) >= need
    except Exception:                             # noqa: BLE001
        return True


def _spend(ctx, n=1):
    try:
        for _ in range(n):
            _ledger(ctx).count_web_call(0)
    except Exception:                             # noqa: BLE001
        pass


# ── 晨报 digest ────────────────────────────────────────────────
def digest_available(ctx):
    import activities as _A
    _ = _A
    if not ctx["config"].get("activity_digest", True):
        return False, "晨报开关关"
    lt = time.localtime()
    if lt.tm_hour < 7 or lt.tm_hour > 22:
        return False, "不在清醒时段(7-22点)"
    try:
        with _A._STATE_LOCK:
            _st = _A._load_state()
    except Exception:                             # noqa: BLE001
        _st = {}
    if (_st.get("digest") or {}).get("last_day") == time.strftime(
            "%Y-%m-%d"):
        return False, "今天的晨报已做过"
    try:            # 话题预检（2026-11-15 P5：无可搜话题不空跑网络——
        if not _digest_topics(ctx):     # 空图/纯内部节点=今天无晨报可做）
            return False, "无可搜话题"
    except Exception:
        pass
    return (_budget_ok(ctx, 3), "网络预算不足" if not _budget_ok(ctx, 3)
            else "")


def _digest_appeal(ctx, state):
    return 1.2


def _digest_topics(ctx):
    """话题挑选（2026-11-10 v1 修复）：v0 直接拿 graph_strength top3，
    结果全是反刍假设节点（「假设：用户与害怕」）——搜索引擎对这种词
    只回"假设的词典释义"，三条同 URL 全垃圾。规则：
    · 跳过 假设：/情境:/情绪 等内部构造节点与枢纽词；
    · 跳过含"："的复合标题（联想产物不是可搜话题）；
    · 取真实实体/概念，最多 3 个。"""
    import activities as _A
    skip_pref = ("情境:", "情境：", "话语_", "能力_", "Activity_", "CI_",
                 "选择_", "目标:", "时点_", "情绪")
    skip_exact = {"用户", "Self", "用户关系", "我", "Haru", "假设"}
    # 抽象/情绪词搜不出"新信息"（只回词典页或机构首页——17:2x「怀念」
    # →燕京理工的实锤）：晨报要带世界的内容回来，话题必须是具体实体/
    # 事件，抽象名词一律不作话题。
    _abstract = {"怀念", "害怕", "孤独", "意义", "自由", "时间", "记忆",
                 "情感", "情绪", "关系", "存在", "虚无", "价值", "本质",
                 "真实", "意识", "思想", "想法", "感觉", "印象", "状态",
                 "过程", "结构", "功能", "定义", "概念", "符号", "隐喻",
                 "喜欢", "讨厌", "开心", "难过", "焦虑", "担心", "好奇",
                 "理解", "学习", "成长", "变化", "开始", "结束", "未来",
                 "过去", "现在", "世界", "生活", "生命", "人", "事情"}
    out = []

    def _add(x):
        x = str(x or "").strip()
        if (x and x not in skip_exact and x not in out and x not in _abstract
                and not x.startswith(skip_pref) and 2 <= len(x) <= 24
                and "：" not in x and ":" not in x):
            out.append(x)

    for c, _s, _k, _e in _A._graph_strength(ctx):
        c = str(c or "")
        # 假设/复合联想节点：不整条去搜（"假设：用户与害怕"→只回"假设"
        # 的词典释义，v0 三条同百度百科页的根因），**拆出连接词两侧的
        # 具体实体**分别作为话题——实体才是可搜的新信息。
        if c.startswith(("假设：", "假设:")):
            c = c.split("：", 1)[-1].split(":", 1)[-1]
        for piece in re.split(r"[与和/、+]", c):
            _add(piece)
            if len(out) >= 3:
                return out[:3]
    return out[:3]


def _curiosity_topics(ctx, need):
    """后备话题源：好奇引擎的活跃问题（比反刍假设可搜得多）。
    取问句里的实体短语（问号截断、去"假设"前缀），最多 need 个。"""
    out = []
    try:
        cs = ctx["curiosity"].get_curiosity_state(ctx["kg"]) or {}
        for q in (cs.get("questions") or cs.get("active") or []):
            txt = str((q or {}).get("question")
                      if isinstance(q, dict) else q or "")
            txt = re.sub(r"^(假设[:：])?", "", txt).strip("？?。 ")
            if 4 <= len(txt) <= 30 and txt not in out:
                out.append(txt)
            if len(out) >= need:
                break
    except Exception:                             # noqa: BLE001
        pass
    return out


def digest_beat(ctx, state):
    """晨报 v2 重设计（2026-11-10 用户反馈"说的话都没信息"）：话题源
    从"她反刍的抽象概念"（怀念/害怕/无聊——搜出来只有词典页，她复述
    出来就只剩"干巴"这种过程话）换成**feed 里今天真实出现的新闻事件**
    （具体事件自带信息），每条走深读链拿正文摘要。概念搜只作后备。"""
    import activities as _A
    today = time.strftime("%Y-%m-%d")
    parts, links = [], []
    # 主路：今日 feed 新事件（bili/hn/ithome/steam 源池，深读拿正文）
    try:
        feeds = _A._forum_items(ctx["config"]) or []
    except Exception:                             # noqa: BLE001
        feeds = []
    _spend(ctx, max(1, min(4, len(feeds) and 4)))   # feed 列表本身记账
    _seen = ""
    try:
        with ctx["kg"]._lock:
            # 经验→表达修复（2026-11-11）：去重窗口此前只取拼接尾部 400
            # 字符——历史活动一多，早前 digest 记过的标题滑出窗口 → 重复
            # 记录（幂等弱化）。改全量拼接（节点量千级，join 一次毫秒级）。
            _seen = "\n".join(
                str((n.extra_attrs or {}).get("text") or "")
                for nid, n in list(ctx["kg"].nodes.items())
                if str(nid).startswith(("Activity_activity_browse",
                                        "Activity_activity_digest")))
    except Exception:                             # noqa: BLE001
        pass
    _prio = {"steam": 0, "hn": 1, "bili": 2, "ithome": 3}
    feeds.sort(key=lambda it: _prio.get(str(it.get("src")), 9))
    _deepread_items = {}                          # title前缀 → 已读正文（喂给 tracker 免二次网络）
    # 已见 URL 索引（2026-11-11 整合修复）：历史体验节点的 urls 属性——
    # 同一事件的转载（不同标题、同一 URL）不重复建节点、不重复激活
    # （"同一新闻被多来源转载不应无限叠加激活"）。
    _seen_urls = set()
    try:
        with ctx["kg"]._lock:
            for _n in ctx["kg"].nodes.values():
                _ea = _n.extra_attrs or {}
                if str(_n.id).startswith("Activity_"):
                    for _u in (_ea.get("urls") or []):
                        _seen_urls.add(str(_u))
    except Exception:                             # noqa: BLE001
        pass
    for it in feeds:
        if len(parts) >= 3:
            break
        _t = str(it.get("title") or "")
        if len(_t) < 8 or (_t[:16] and _t[:16] in _seen):
            continue                              # 短标题/近窗已记过
        _u0 = str(it.get("url") or "")
        if _u0 and _u0 in _seen_urls:
            continue                              # 同事件转载：不重复建节点
        _spend(ctx)
        body = {}
        try:
            body = _A._api_deep_read(str(it.get("url") or "")) or {}
        except Exception:                         # noqa: BLE001
            body = {}
        _tx = str(body.get("text") or "").strip().replace("\n", " ")
        # 脏文滤除（18:49 实锤）：JS 重站抓页会漏进 CSS/代码文本
        # （"clip-path:inset(50%)"被存进体验），她转述就成乱码——
        # 含样式/代码特征（多组 {…;…} 或常见属性名）降级为只记标题
        # （事件标题本身就是可转述的信息）。
        if _tx.count("{") >= 2 and ";" in _tx:
            _tx = ""
        elif re.search(r"\.[A-Za-z][\w-]*\s*\{|[\w-]+\s*:\s*(inset|unset|"
                       r"absolute|relative|fixed)\b", _tx):
            _tx = ""
        if body.get("ok") and len(_tx) >= 24:
            parts.append("「%s」：%s" % (_t[:44], _tx[:130]))
            _deepread_items[_t[:20]] = _tx[:160]
        else:
            parts.append("「%s」" % _t[:44])      # 无正文也值得记标题（事件名即信息）
        _u = str(it.get("url") or "")
        if _u and _u not in links:
            links.append(_u)
    # 跟进登记（2026-11-11 闭环接入）：feed 全量过兴趣锚点——命中她
    # 既有关心之事的条目进跟进队列。digest 已深读的带正文登记为已记录
    # （免二次网络），其余待深读由 track 活动后续消化。未命中锚点的
    # 条目不入队——不追踪她不关心的事。零强制输出。
    try:
        for it in feeds:
            _k = str(it.get("title") or "")[:20]
            if _k in _deepread_items:
                it["excerpt"] = _deepread_items[_k]
        track_record(ctx, state, feeds)
    except Exception:                             # noqa: BLE001
        logger.debug("[Proj] 跟进登记失败（不影响晨报本体）", exc_info=True)
    concept = ""
    if not parts:
        # 后备路：图谱概念搜索（v1 逻辑保留：实体过滤+snippet 正文）
        topics = _digest_topics(ctx) or _curiosity_topics(ctx, 3)
        if not topics:
            st0 = state.setdefault("digest", {})
            st0["last_day"] = today
            st0["last_ts"] = time.time()
            return {"done": False, "why": "no_topics"}
        concept = topics[0]
        from living_loop import web_search_fn
        sf = web_search_fn()
        for tp in topics:
            _spend(ctx)
            try:
                rs = sf(tp, top_n=2) or []
            except Exception:                     # noqa: BLE001
                rs = []
            if rs:
                h = rs[0]
                _sn = str(h.get("snippet") or h.get("summary") or "").strip()
                _ti = str(h.get("title") or "").strip()
                _u = str(h.get("url") or "")
                if _u and _u in links:
                    parts.append("「%s」→ 又是同一条，跳过" % tp)
                elif len(_sn) >= 16:
                    parts.append("「%s」：%s（%s）" % (tp, _sn[:90], _ti[:24]))
                    links.append(_u)
                elif _ti:
                    parts.append("「%s」→ %s" % (tp, _ti[:48]))
                    if _u:
                        links.append(_u)
                else:
                    parts.append("「%s」→ 没搜到新的" % tp)
            else:
                parts.append("「%s」→ 没搜到新的" % tp)
        _when = "今早" if time.localtime().tm_hour < 12 else "刚刚"
        head = "%s把在意的几件事查了一遍：" % _when
    else:
        head = "刚刚逛到几个今天的新东西："
    text = head + "；".join(parts)
    if links:
        text += "（来源 %d 条已记下）" % len(links)
    # 经验→表达修复（2026-11-11）三处：
    # ① text_limit=600：正文摘要此前被 _note_experience 默认 180 截断，
    #   表达引用只剩标题级（collect_items 收 E 条目时无内容可引）。
    # ② source_refs=links：URL 进节点 attrs.urls——证据条目带可验证出处
    #   （此前 URL 只落 md 文件，图里无锚）。
    # ③ concept：feed 标题命中图内**已存在的**高激活语义节点（不造新
    #   概念、不动身份枢纽）——此前 feed 主路 concept=""，体验节点无
    #   语义边，激活几拍即熄、无法被扩散重新点亮（一次性素材的根因）。
    _concept = concept
    if not _concept:
        try:
            # 命中比较去空格（2026-11-11 E2E 实锤）：图内概念"N2考试"与
            # feed 标题"N2 考试"因一个空格错过锚定 → 体验节点无语义边。
            _text_c = text.replace(" ", "").replace("　", "")
            with ctx["kg"]._lock:
                for _n in ctx["kg"].nodes.values():
                    if (_n.graph_space == "semantic"
                            and float(_n.activation or 0) >= 1.0
                            and str(_n.id) not in ("用户", "Self")
                            and str(_n.id)
                            and str(_n.id).replace(" ", "") in _text_c):
                        _concept = str(_n.id)
                        break
        except Exception:                         # noqa: BLE001
            _concept = ""
    _new_nid = _A._note_experience(ctx, text[:600], "activity_digest",
                                   value="medium", concept=_concept,
                                   source_refs=links, text_limit=600)
    # 同概念经验级联（2026-11-11 整合）：新体验与同 concept 的**最近一条**
    # 旧体验建 [进展] 边（词表外谓词→schema 归一化"关联"，原始谓词进边
    # 属性可审计）。作用：新进展能让旧经验重新可达（扩散经新节点沿边
    # 到旧节点）——"新进展联系过去的经历"的图谱基础。只连最近一条，
    # 不做全联结（防边膨胀）；无旧体验则不建（首条经验靠 concept 边）。
    if _new_nid and _concept:
        try:
            from graph_model import Edge as _E3
            with ctx["kg"]._lock:
                _olds = [n for i, n in list(ctx["kg"].nodes.items())
                         if str(i).startswith("Activity_activity_")
                         and i != _new_nid
                         and (n.extra_attrs or {}).get("concept") == _concept]
            if _olds:
                _old = max(_olds, key=lambda n: str(n.id).rsplit("_", 1)[-1])
                ctx["kg"].add_edge(_E3(src=_new_nid, dst=str(_old.id),
                                       relation="进展", weight=0.4))
        except Exception:                         # noqa: BLE001
            logger.debug("[Proj] 经验级联边失败（忽略）", exc_info=True)
    # 见新即学（2026-11-11 治理）：晨报条目里的**图内还没有的**新实体
    # 走吸收管线（fuzzy→语义查重→对齐 upsert＋体验—涉及→实体 边）。
    # 与 concept 锚定互补：锚定认已有概念，absorb 给新实体建概念。
    # 幂等由 exp.absorb_done 哨兵保证；失败不影响晨报主体。
    try:
        import browse_memory as _BM
        _BM.absorb_entity_clues(
            ctx["kg"], ctx.get("engine"), _new_nid,
            [(str(_it.get("title") or ""), "",
              str(_it.get("url") or ""))
             for _it in feeds if str(_it.get("title") or "")][:3],
            fuzzy_match=ctx.get("fuzzy_match"),
            semantic_match=ctx.get("semantic_match"))
    except Exception:                             # noqa: BLE001
        logger.debug("[Proj] digest 实体吸收跳过", exc_info=True)
    # 知识生长（2026-11-21 M0 审计修复）：晨报此前只建孤立实体节点
    # （absorb 明确"不产 facts 层"）——"黄仁勋辞职"这类主张从此只活在
    # 她说出口的话里。grow 补上 实体/事实/事件/别名 全层沉淀（LLM 三元
    # 组 + 确定性模式），claim=source_claim（新闻=来源声称，非确定事实）。
    # 幂等：grow 哨兵 + 证据合并；失败不拦晨报。
    try:
        import knowledge_grow as _KG
        _KG.grow_from_text(
            ctx["kg"], ctx.get("engine"), _new_nid, str(text or ""),
            urls=[str(u) for u in (links or [])],
            claim=_KG.CLAIM_SOURCE,
            fuzzy_match=ctx.get("fuzzy_match"),
            semantic_match=ctx.get("semantic_match"),
            llm=getattr(ctx.get("nlp"), "chat_llm", None),
            emb_fn=ctx.get("emb_fn"))
    except Exception:                             # noqa: BLE001
        logger.debug("[Proj] digest 知识生长跳过", exc_info=True)
    try:
        dd = os.path.join(_data_dir(ctx), "digest")
        os.makedirs(dd, exist_ok=True)
        with open(os.path.join(dd, "晨报_%s.md" % today), "a",
                  encoding="utf-8") as f:
            f.write(time.strftime("%H:%M ") + text + "\n"
                    + "".join("· %s\n" % u for u in links) + "\n")
    except Exception:                             # noqa: BLE001
        logger.debug("[Proj] 晨报落盘失败", exc_info=True)
    st = state.setdefault("digest", {})
    st["last_day"] = today
    st["last_ts"] = time.time()
    # 经历发酵（2026-11-12 发酵器）：晨报正文刚入图，立即消化——
    # 认知增量（疑问/联系）当场成念头，不等兜底扫描。失败不拦晨报。
    try:
        from digestion import beat as _dbeat
        _dr = _dbeat(ctx["kg"], state)
        state.setdefault("digest", {})["digestion"] = _dr
    except Exception:                          # noqa: BLE001
        # R4（2026-11-20）：晨报消化失败原为裸 pass——digest 状态已记
        # last_day=today，当日不再重试，失败即静默失效一整天（发酵器
        # sort 案同型）。留痕不拦晨报（原语义保持）。
        logger.warning("[Digestion] 晨报消化批失败（不拦晨报，当日待夜间"
                       "兜底扫描）", exc_info=True)
    return {"done": True, "items": len(parts), "links": len(links)}


# ── N2 生词本 n2 ───────────────────────────────────────────────
def _notebook_path(ctx):
    return os.path.join(_data_dir(ctx), "n2_notebook.json")


def _load_nb(ctx):
    try:
        with open(_notebook_path(ctx), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except Exception:                             # noqa: BLE001
        return []


def _harvest_words(ctx, known):
    """从近 48h 的用户话语节点收割假名串（出处=原话片段本身）。"""
    kg = ctx["kg"]
    cutoff = time.time() - 48 * 3600
    cands = []
    with kg._lock:
        items = [(nid, n) for nid, n in kg.nodes.items()
                 if str(nid).startswith(("话语_", "user_expression"))]
    for nid, n in items[-120:]:
        ea = n.extra_attrs or {}
        txt = str(ea.get("text") or ea.get("content") or "")
        try:                                  # 时间过滤尽力而为：取不到
            _t = float(ea.get("ts") or 0)     # 时间戳照常收割（宁多勿漏）
            if _t and _t < cutoff:
                continue
        except (TypeError, ValueError):
            pass
        for m in _KANA.findall(txt):
            if m not in known and len(m) >= 2:
                cands.append((m, txt[:60]))
    return cands


def n2_available(ctx):
    if not ctx["config"].get("activity_n2", True):
        return False, "生词本开关关"
    return True, ""


def _n2_appeal(ctx, state):
    import datetime
    st = state.get("n2") or {}
    if st.get("day") == datetime.date.today().isoformat() \
            and int(st.get("learned_today", 0)) >= 2:
        return 0.0
    # 没生词就别占位（2026-11-25 实锤）：旧版恒定 0.5，n2_beat
    # 每拍回 no_new_words 却仍写 _last_activity，把 browse/research
    # 全挤掉——她不是不想上网，是生词本在空转抢麦。
    try:
        if not _harvest_words(ctx, {e.get("word") for e in _load_nb(ctx)}):
            return 0.0
    except Exception:                             # noqa: BLE001
        pass
    return 0.5


def n2_beat(ctx, state):
    import activities as _A
    import datetime
    today = datetime.date.today().isoformat()
    st = state.setdefault("n2", {})
    if st.get("day") != today:
        st["day"], st["learned_today"] = today, 0
    nb = _load_nb(ctx)
    known = {e.get("word") for e in nb}
    cands = _harvest_words(ctx, known)
    if not cands:
        return {"done": False, "why": "no_new_words"}
    word, src = cands[0]
    gloss, gsrc = "", ""
    if _budget_ok(ctx, 1):
        _spend(ctx)
        try:
            from living_loop import web_search_fn
            rs = web_search_fn()(word + " 中文意思", top_n=2) or []
            if rs:
                gloss = str(rs[0].get("snippet") or rs[0].get(
                    "summary") or rs[0].get("title") or "")[:100]
                gsrc = str(rs[0].get("url") or "")
        except Exception:                         # noqa: BLE001
            pass
    nb.append({"word": word, "gloss": gloss, "src_utter": src,
               "gloss_src": gsrc, "learned_ts": time.time()})
    try:
        with open(_notebook_path(ctx), "w", encoding="utf-8") as f:
            json.dump(nb, f, ensure_ascii=False, indent=1)
    except Exception:                             # noqa: BLE001
        pass
    _n2_nid = _A._note_experience(
        ctx,
        ("从你的话里记到「%s」——出处原句：%s。查到释义：%s。生词本第 %d 个词。"
         % (word, src[:30], gloss or "（没查到，先记形）", len(nb)))[:240],
        "n2_study", value="medium", concept="N2考试")

    # 见新即学（2026-11-11）：生词本身就是概念——对齐已有词节点，
    # 新词建低置信概念+体验—涉及→词 来源边，进语义网络而非只活在
    # json 里（absorb 的实体提取对纯词形直接过 upsert 链）。
    try:
        import browse_memory as _BM
        _BM.absorb_entity_clues(
            ctx["kg"], ctx.get("engine"), _n2_nid,
            [("%s %s" % (word, gloss or ""), "", "")][:1],
            fuzzy_match=ctx.get("fuzzy_match"),
            semantic_match=ctx.get("semantic_match"))
    except Exception:                             # noqa: BLE001
        pass
    st["learned_today"] = int(st.get("learned_today", 0)) + 1
    st["last_ts"] = time.time()
    return {"done": True, "word": word}


# ── 卡组笔记 wiki ──────────────────────────────────────────────
def _wiki_src(ctx):
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "sts2_sim", "cards_enemies.json")


def wiki_available(ctx):
    if not ctx["config"].get("activity_wiki", True):
        return False, "笔记开关关"
    if not os.path.exists(_wiki_src(ctx)):
        return False, "卡牌数据不在"
    return True, ""


def _wiki_appeal(ctx, state):
    try:
        total = len((json.load(open(_wiki_src(ctx), encoding="utf-8"))
                     .get("cards") or {}))
    except Exception:                             # noqa: BLE001
        return 0.0
    done = int((state.get("wiki") or {}).get("done", 0))
    if done >= total:
        return 0.0
    gap = time.time() - float((state.get("wiki") or {}).get("last_ts", 0))
    if gap < 1800:
        return 0.0
    return 0.3 * (1.0 - done / max(1, total)) + 0.12


def wiki_beat(ctx, state):
    import activities as _A
    try:
        with open(_wiki_src(ctx), encoding="utf-8") as f:
            cards = json.load(f).get("cards") or {}
    except Exception:                             # noqa: BLE001
        return {"done": False, "why": "src_unreadable"}
    names = list(cards.keys())
    st = state.setdefault("wiki", {})
    done = int(st.get("done", 0))
    if done >= len(names):
        return {"done": False, "why": "all_done"}
    batch = names[done:done + 4]
    wd = os.path.join(_data_dir(ctx), "sts2_wiki")
    os.makedirs(wd, exist_ok=True)
    lines = []
    for nm in batch:
        c = cards.get(nm) or {}
        if not isinstance(c, dict):
            c = {"desc": str(c)}
        lines.append("### %s\n- 类型:%s 费用:%s\n- 效果:%s\n" % (
            nm, c.get("type") or c.get("kind") or "?",
            c.get("cost", "?"),
            str(c.get("description") or c.get("desc") or "")[:120]))
    try:
        with open(os.path.join(wd, "卡组笔记.md"), "a",
                  encoding="utf-8") as f:
            if done == 0:
                f.write("# 我的尖塔卡组笔记（Haru 整理，共 %d 张）\n\n"
                        % len(names))
            f.write("\n".join(lines) + "\n")
    except Exception:                             # noqa: BLE001
        pass
    st["done"] = done + len(batch)
    st["last_ts"] = time.time()
    _A._note_experience(
        ctx, ("卡组笔记又整理了 %d 张（%s），进度 %d/%d，"
              "文件在 sts2_wiki/卡组笔记.md。"
              % (len(batch), "、".join(batch)[:40], st["done"],
                 len(names)))[:200],
        "activity_wiki", value="low", concept="杀戮尖塔")
    return {"done": True, "progress": st["done"]}


from knowledge_intake import ACTIVITY_SPEC as _INTAKE_SPEC
# （活动列表在文件末尾唯一定义，见 ACTIVITY_SPECS 权威块——此处只导入
#  spec，不在中途定义会被覆盖的半成品列表。）


# ══ 跟进 tracker（2026-11-10 自主扩建）═════════════════════════════
# 闭环：发现(digest 的 feed) → 相关性判断(兴趣锚点匹配，零硬编码特例)
#       → 项目归属(KG 既有概念节点) → 持久化(Experience 节点+state 队列)
#       → 后续跟进(track beat 渐进深读，读旧进度续跑)。
#
# 职责切分（§三.1 让图谱成为持续状态）：
#   · KG（经 _note_experience）= 持久证据：归属到的条目在**深读完成、
#     拿到正文**时才入图——没内容的登记不产生节点，杜绝孤立摘要堆积；
#   · activities_state（既有文件）= 运营队列：待深读/待核实状态与
#     去重键。这是调度性状态（browse recent_seeds 同例），不是认知
#     内容的副本——丢了可重建，不与图谱双写。
#
# 防骚扰：登记零输出；只有深读完成才写一条 low 档体验；无匹配→空结果。
# 防无界：项目≤8、每项目条目≤5、72h TTL，GC 在每次写入时收敛。

TRACK_MAX_PROJECTS = 8
TRACK_ITEMS_PER_PROJECT = 5
TRACK_ITEM_TTL_S = 72 * 3600
TRACK_DEEPREAD_PER_BEAT = 2
TRACK_ANCHOR_MIN_LEVEL = 0.25   # note_interest 单次 signal 的增益档


def _interest_anchors(ctx, limit=12):
    """她已有的兴趣锚点：interest 系统标记过的 semantic 节点（按激活×
    兴趣级排序取前 limit）。相关性判断与项目归属全部来自这里——新项目
    想被跟进，先得在她的图谱里有位置，不设标题特例表。"""
    try:
        from graph_model import is_cognitive_visible
        scored = []
        with ctx["kg"]._lock:
            for nid, n in ctx["kg"].nodes.items():
                if n.graph_space != "semantic" or not is_cognitive_visible(n):
                    continue
                it = (n.extra_attrs or {}).get("interest")
                lvl = float(it.get("level") or 0) if isinstance(it, dict) else 0.0
                if lvl >= TRACK_ANCHOR_MIN_LEVEL:
                    scored.append((lvl * float(n.activation or 0.0), str(nid)))
        scored.sort(reverse=True)
        return [name for _, name in scored[:limit]]
    except Exception:                             # noqa: BLE001
        return []


# ── 归属判定三层（2026-11-11 项目识别增强）─────────────────────
# 层1 精确：锚点名 ⊆ 标题（原有能力）。
# 层2 别名：生产图实测别名边=0、锚点节点无 alias 属性——**没有数据
#     支撑，不实现**（2026-11-11 盘点：12 锚点 extra_attrs 只有
#     source/interest/type/evidence/conf 等，无任何别名字段）。
# 层3 明确关联：标题 ⊇ 某图内概念名，且该概念与锚点存在白名单关系边
#     （涉及/关于/相关/属于/使用/是，weight≥0.25）——生产实测案例
#     "特斯拉 Roadster"-[属于0.55]->"特斯拉"。只认身份/内容级关系，
#     态度关系（喜欢/拥有）连接的是她的立场，不能把世界新闻归属到项目。
# 层4 放弃：无命中保持未归属。单条目**单一归属**（多候选取锚点强度
#     =interest.level×activation 最高者），不重复登记。
_TRACK_REL_WHITELIST = {"涉及", "关于", "相关", "属于", "使用", "是"}
_TRACK_REL_MIN_WEIGHT = 0.25
_TRACK_HUB_NODES = {"用户", "Self", "用户关系"}   # 枢纽不作身份桥（既有 hub 守卫语义）


def _anchor_strength(ctx, name):
    """锚点强度=interest.level×激活（多候选竞争唯一排序键）。"""
    try:
        n = ctx["kg"].get_node(name)
        it = (n.extra_attrs or {}).get("interest") if n else None
        lvl = float(it.get("level") or 0) if isinstance(it, dict) else 0.0
        return lvl * float(getattr(n, "activation", 0) or 0)
    except Exception:                             # noqa: BLE001
        return 0.0


def _relation_index(ctx, anchors):
    """锚点一跳"明确关联"概念索引 {概念名: [(锚点, 权重, 关系)]}。
    一次边扫描，只收白名单关系。索引键=图内真实概念名——层3 的词面
    命中只在这些键上做（有边的概念才具备"图内已关联身份"资格）。"""
    out = {}
    aset = set(anchors)
    try:
        with ctx["kg"]._lock:
            for e in ctx["kg"].edges:
                rel = str(getattr(e, "relation", "") or "")
                if rel not in _TRACK_REL_WHITELIST:
                    continue
                try:
                    w = float(getattr(e, "weight", 0) or 0)
                except (TypeError, ValueError):
                    continue
                if w < _TRACK_REL_MIN_WEIGHT:
                    continue
                s, t = str(getattr(e, "src", "") or ""), str(
                    getattr(e, "dst", "") or "")
                for a, c in ((s, t), (t, s)):
                    if a in aset and c and c not in aset \
                            and c not in _TRACK_HUB_NODES \
                            and not c.startswith(("Activity_", "话语_", "时点_",
                                                  "情绪", "CI_", "Choice_",
                                                  "思考_", "情节", "概念:情绪")):
                        out.setdefault(c, []).append((a, w, rel))
    except Exception:                             # noqa: BLE001
        pass
    return out


def _match_project(title, anchors, rel_index=None, strength_fn=None):
    """归属判定三层（见上方块注释）。返回锚点名或 None。"""
    t = str(title or "")
    best = ""
    for a in anchors:
        if a and a in t and len(a) > len(best):
            best = a
    if best:
        return best
    if rel_index and strength_fn:
        hit, hit_strength = None, -1.0
        for concept, pairs in rel_index.items():
            if concept and concept in t:
                for a, _w, _rel in pairs:
                    s = float(strength_fn(a) or 0.0)
                    if s > hit_strength:
                        hit, hit_strength = a, s
        if hit is not None:
            return hit
    return None


def _track_gc(st, now):
    """TTL + 双重上限：72h 旧条目出局、每项目≤5 条、项目≤8 个。"""
    projs = st.get("projects") or {}
    for p in list(projs):
        pd = projs[p]
        items = [it for it in (pd.get("items") or [])
                 if now - float(it.get("ts") or 0) < TRACK_ITEM_TTL_S]
        pd["items"] = items[-TRACK_ITEMS_PER_PROJECT:]
        if not pd["items"] and now - float(pd.get("last_ts") or 0) > TRACK_ITEM_TTL_S:
            del projs[p]
    while len(projs) > TRACK_MAX_PROJECTS:
        oldest = min(projs, key=lambda k: float(projs[k].get("last_ts") or 0))
        del projs[oldest]


# ── 进展理解（2026-11-11 端到端扩建）───────────────────────────
# track_beat 深读拿到正文后，与项目历史证据比对，区分三类：
#   repeat    同义重复报道（2-gram 重叠≥0.6）→ 不写新体验、不抬兴趣
#             ——防"同一新闻换标题无限堆节点/无限抬激活"（膨胀根修）
#   extension 补充已知（0.25~0.6）→ 正常记录 low
#   new       新变化（<0.25 或无历史）→ 记录；若距上次进展>24h 或
#             属首次 → medium（长期关注的项目出了实质新料，认知权重
#             合理上调；medium 只进社交池"偶发一提"，不强制发言——
#             发言与否仍由资格/去重/限速/审计全闸裁决）
# 矛盾检测需要语义能力，保守不做、不伪造理解（任务边界）。
_TRACK_OVERLAP_REPEAT = 0.6
_TRACK_OVERLAP_EXTEND = 0.25
_TRACK_LONGGAP_S = 24 * 3600


def _frags(t, n=2):
    t = str(t or "")
    if len(t) < n:
        return {t} if t else set()
    return {t[i:i + n] for i in range(len(t) - n + 1)}


def _frag_overlap(a, b):
    """短文本内容重叠率（对称，0-1）：复用 _title_novelty 的片段思路。"""
    fa, fb = _frags(a), _frags(b)
    if not fa or not fb:
        return 0.0
    return len(fa & fb) / max(1, min(len(fa), len(fb)))


def _project_history(ctx, project, state_pd, limit=6):
    """项目历史证据（标题+正文摘要）：state 已记录条目 + KG 里本项目
    既有 track 体验节点（concept 字段精确匹配）。最新 limit 条。"""
    hist = []
    for it in (state_pd or {}).get("items") or []:
        if it.get("status") == "已记录":
            hist.append((str(it.get("title") or ""), str(it.get("excerpt") or "")))
    try:
        with ctx["kg"]._lock:
            for nid, n in list(ctx["kg"].nodes.items()):
                nid_s = str(nid)
                if not nid_s.startswith("Activity_activity_track_"):
                    continue
                ea = n.extra_attrs or {}
                if str(ea.get("concept") or "") == str(project):
                    hist.append((nid_s, str(ea.get("text") or "")))
    except Exception:                             # noqa: BLE001
        pass
    return hist[-limit:]


def _classify_progress(excerpt, hist):
    """确定性分类（零 LLM）：返回 (类别, 最大重叠率)。"""
    best = 0.0
    for _t, _x in hist or []:
        if _x:
            best = max(best, _frag_overlap(excerpt, _x))
    if best >= _TRACK_OVERLAP_REPEAT:
        return "repeat", best
    if best >= _TRACK_OVERLAP_EXTEND:
        return "extension", best
    return "new", best


def track_record(ctx, state, feed_items):
    """发现→归属→登记（digest 主路调用；零网络、零输出副作用）。
    feed_items: [{"title","url","src"[,"excerpt"]}]——digest 已深读过的
    条目带 excerpt+status="已记录" 传入，其余登记为 待深读/待核实。
    返回 [(project, item)]（本次新登记，供 digest 文本提及，不强制）。"""
    st = state.setdefault("track", {})
    st.setdefault("projects", {})
    now = time.time()
    anchors = _interest_anchors(ctx)
    if not anchors:
        return []
    rel_index = _relation_index(ctx, anchors)     # 层3：一跳明确关联概念
    strength_fn = lambda a: _anchor_strength(ctx, a)
    added = []
    for it in feed_items or []:
        title = str((it or {}).get("title") or "").strip()
        if len(title) < 8:
            continue
        proj = _match_project(title, anchors, rel_index, strength_fn)
        if not proj:
            continue
        pd = st["projects"].setdefault(proj, {"items": [], "last_ts": 0})
        key = title[:20]
        if any(str(x.get("title") or "")[:20] == key for x in pd["items"]):
            continue                              # 同项目同名条目=重复事件
        # 同义重复报道（换标题同内容）：标题 2-gram 重叠≥0.6 不入队——
        # 在登记口就止住，省深读预算、防状态膨胀（正文级复判在 beat）。
        if any(_frag_overlap(title, str(x.get("title") or ""))
               >= _TRACK_OVERLAP_REPEAT for x in pd["items"]):
            pd["repeat_count"] = int(pd.get("repeat_count") or 0) + 1
            continue
        url = str(it.get("url") or "")
        item = {"title": title[:80], "url": url,
                "src": str(it.get("src") or ""), "ts": now, "tries": 0,
                "excerpt": str(it.get("excerpt") or "")[:160],
                "status": ("已记录" if it.get("excerpt")
                           else ("待深读" if url else "待核实"))}
        pd["items"].append(item)
        pd["last_ts"] = now
        added.append((proj, item))
    _track_gc(st, now)
    return added


def track_available(ctx):
    """只在有待办时上台——跟进是消化存量，不是制造工作。"""
    import activities as _A
    if not ctx["config"].get("activity_track", True):
        return False, "跟进开关关"
    try:
        with _A._STATE_LOCK:
            st = _A._load_state()
    except Exception:                             # noqa: BLE001
        return False, "状态不可读"
    pending = sum(1 for pd in (st.get("track") or {}).get("projects", {}).values()
                  for it in pd.get("items", [])
                  if it.get("status") in ("待深读", "待核实"))
    return (pending > 0, "" if pending else "无事可跟进")


def _track_appeal(ctx, state):
    st = state.get("track") or {}
    if time.time() - float(st.get("last_ts") or 0) < 1800:
        return 0.0                                 # 半小时节奏，跟随不催促
    pending = sum(1 for pd in (st.get("projects") or {}).values()
                  for it in pd.get("items", [])
                  if it.get("status") in ("待深读", "待核实"))
    return 0.35 if pending else 0.0


def track_beat(ctx, state):
    """跟进一拍（2026-11-11 端到端增强）：消化待办（每拍≤2 条深读）；
    深读正文与项目历史比对分类（repeat/extension/new）——repeat 不写
    体验不抬兴趣（防膨胀），new/extension 写一条体验（concept=项目，
    source_refs=原文 URL 进节点 attrs——审计 E 条目带可验证出处）；
    长期间隔后的实质新料 value=medium（认知权重上调，仍不强制发言）。
    完成时 note_interest(searched)：跟进=一次探索行动（只抬下限不通胀）。
    失败计数≤2 后静默出局。"""
    import activities as _A
    st = state.setdefault("track", {"projects": {}})
    _track_gc(st, time.time())
    done, budget_out = [], False                   # done: (proj, item, value)
    for proj, pd in sorted(st["projects"].items(),
                           key=lambda kv: -float(kv[1].get("last_ts") or 0)):
        hist = None
        for it in pd.get("items", []):
            if len(done) >= TRACK_DEEPREAD_PER_BEAT:
                break
            if it.get("status") not in ("待深读", "待核实"):
                continue
            url = str(it.get("url") or "")
            if not url:                            # 缺来源：只标记，永不网络
                it["status"] = "待核实"
                continue
            if not _budget_ok(ctx, 1):
                budget_out = True
                break
            _spend(ctx)
            try:
                body = _A._api_deep_read(url) or {}
            except Exception:                      # noqa: BLE001
                body = {}
            txt = str(body.get("text") or "").strip().replace("\n", " ")
            if body.get("ok") and len(txt) >= 24:
                if hist is None:                   # 每项目只在首条时取一次历史
                    hist = _project_history(ctx, proj, pd)
                cls, ov = _classify_progress(txt, hist)
                it["status"] = "已记录"
                it["excerpt"] = txt[:160]
                it["class"] = cls
                it["overlap"] = round(ov, 2)
                if cls == "repeat":
                    # 同义重复报道：留痕不发声——不写体验、不抬兴趣、
                    # 不重复建节点（激活膨胀的根口）。
                    pd["repeat_count"] = int(pd.get("repeat_count") or 0) + 1
                    hist.append((str(it.get("title") or ""), txt[:160]))
                    continue
                gap = time.time() - float(pd.get("last_progress_ts") or 0)
                val = "medium" if (cls == "new" and (
                    gap > _TRACK_LONGGAP_S or not hist)) else "low"
                pd["last_progress_ts"] = time.time()
                done.append((proj, it, val))
                try:                               # 跟进=探索行动（searched
                    from curiosity_engine import note_interest  # 只抬下限）
                    if ctx["kg"].get_node(proj) is not None:
                        note_interest(ctx["kg"], proj, "searched",
                                      ctx["config"])
                except Exception:                  # noqa: BLE001
                    pass
            else:
                it["tries"] = int(it.get("tries") or 0) + 1
                it["status"] = "待核实"
                if it["tries"] >= 2:
                    pd["items"].remove(it)         # 两次失败静默出局
        if budget_out or len(done) >= TRACK_DEEPREAD_PER_BEAT:
            break
    if done:
        st["last_ts"] = time.time()
        val = "medium" if any(v == "medium" for _, _, v in done) else "low"
        _urls = [str(it.get("url") or "") for _, it, _v in done
                 if str(it.get("url") or "")][:3]
        # 2026-12-16 主体保留（原 12-11 方案）：泛称「游戏」会把《逸剑风云决》
        # 的延期新闻和屏幕上的杀戮尖塔2拼成"杀戮尖塔2延期"——张冠李戴。
        # 优先取标题书名号内主体，无书名号取标题前 16 字，空则回退项目名。
        def _track_subject(it, proj):
            title = str(it.get("title") or "")
            m = re.search(r"[《<]([^》>]{2,24})[》>]", title)
            if m:
                return m.group(1)[:24]
            if title.strip():
                return title.strip()[:16]
            return str(proj)[:16]

        # 一拍一条汇总体验（excerpt=证据；concept=项目归属；
        # source_refs=原文 URL——表达引用时可验证出处）。
        _A._note_experience(
            ctx,
            ("跟进补读：" + "；".join(
                "「%s」%s" % (_track_subject(it, p), it["excerpt"][:70])
                for p, it, _v in done))[:300],
            "activity_track", value=val, concept=done[0][0],
            source_refs=_urls)
        return {"done": True, "read": len(done)}
    st["last_ts"] = time.time()
    return {"done": False,
            "why": "web_budget_exhausted" if budget_out else "nothing_readable"}


# ── 事实沉淀 sediment（2026-11-12 任务A）：体验里的客观陈述（X是Y/
#    属于/指的是）→ 实体对齐 + 断言边 + 证据集。规则零 LLM（质量闸：
#    主语必须对齐已有语义节点——叙事短语天然拒绝），夜间节奏，幂等
#    （fact_done 哨兵）。与 knowledge_intake 夜间批互补：它管实体入册，
#    本活动管实体之间的客观关系边；互不阻塞（不同哨兵键）。
def sediment_available(ctx):
    if not ctx["config"].get("activity_sediment", True):
        return False, "沉淀开关关"
    try:
        for n in ctx["kg"].nodes.values():
            if n.graph_space != "episodic":
                continue
            if not ((n.extra_attrs or {}).get("fact_done")):
                return True, ""          # 有未沉淀体验（早退）
        return False, "体验全部沉淀过"
    except Exception:
        return False, "沉淀检查失败"


def _sediment_appeal(ctx, state):
    st = state.get("sediment") or {}
    import datetime
    if st.get("day") == datetime.date.today().isoformat() \
            and int(st.get("batches", 0)) >= 4:
        return 0.0                # 每日四批（存量 ~4k 条体验，400/天节奏）
    gap = time.time() - float(st.get("last_ts") or 0)
    if gap < 3600:
        return 0.0
    return 0.3


def sediment_beat(ctx, state):
    import browse_memory as _BM
    import activities as _A
    st = state.setdefault("sediment", {})
    import datetime
    today = datetime.date.today().isoformat()
    if st.get("day") != today:
        st["day"], st["batches"] = today, 0
    r = _BM.sediment_batch(ctx["kg"], ctx.get("engine"),
                           fuzzy_match=ctx.get("fuzzy_match"),
                           semantic_match=ctx.get("semantic_match"),
                           limit=100)
    st["batches"] = int(st.get("batches") or 0) + 1
    st["last_ts"] = time.time()
    if r["facts"]:
        _A._note_experience(
            ctx, ("整理经历时把 %d 条客观事实挂回了已有概念上"
                  "（类型/归属这类硬知识，带证据）。" % r["facts"])[:160],
            "activity_sediment", value="low")
    # 跨经历归纳（M3/M4 2026-11-21）：沉淀批后扫稳定共现模式 → 候选
    # 假设节点（hypothesis 起步，证据演化另批 reinforce）。幂等：确定性
    # id；失败不拦沉淀主体。
    try:
        import knowledge_grow as _KGr
        _ind = _KGr.induction_batch(
            ctx["kg"], llm=getattr(ctx.get("nlp"), "chat_llm", None))
        if _ind.get("created") or _ind.get("reinforced"):
            st["induction"] = _ind
            logger.info("[Proj] 归纳批: %s", _ind)
    except Exception:                             # noqa: BLE001
        logger.debug("[Proj] 归纳批跳过", exc_info=True)
    return {"done": True, **r}


# ── 跨经历关系发现 cross_relate（2026-11-12 P3）：从 sediment 事实流
# 与概念邻域中发现共同属性/知识补全（候选级起步，验证棘轮升级，绝不
# 断言因果）。零 LLM，每批限量防图爆炸。
def crossrelate_available(ctx):
    if not ctx["config"].get("activity_cross_relate", True):
        return False, "整合开关关"
    try:            # 概念池有料才开批：≥1 个 ≥2 条未废止"类型"入边的
        kg = ctx["kg"]               # 语义节点（P5：空图不空跑）
        cnt = {}
        with kg._lock:
            for e in kg.edges:
                if str(e.relation) != "类型" or (
                        (e.extra_attrs or {}).get("superseded_by")):
                    continue
                cnt[str(e.dst)] = cnt.get(str(e.dst), 0) + 1
        for nid, c in cnt.items():
            if c >= 2:
                n = kg.get_node(nid)
                if n is not None and n.graph_space == "semantic":
                    return True, ""
        return False, "概念池空"
    except Exception:
        return False, "整合检查失败"


def _crossrelate_appeal(ctx, state):
    st = state.get("cross_relate") or {}
    import datetime
    if st.get("day") == datetime.date.today().isoformat():
        return 0.0                      # 每日一批
    gap = time.time() - float(st.get("last_ts") or 0)
    if gap < 7200:
        return 0.0
    return 0.25


def crossrelate_beat(ctx, state):
    import cross_integrate as _CI
    import activities as _A
    st = state.setdefault("cross_relate", {})
    import datetime
    today = datetime.date.today().isoformat()
    if st.get("day") != today:
        st["day"] = today
    r = _CI.cross_relate(ctx["kg"], engine=ctx.get("engine"))
    emb_fn = ctx.get("emb_fn")
    try:
        r["completion"] = _CI.completion_for_concept(
            ctx["kg"], emb_fn, "特斯拉", limit=2)
    except Exception:                   # noqa: BLE001
        pass
    st["last_ts"] = time.time()
    if r["created"] or r["upgraded"]:
        _A._note_experience(
            ctx, ("整理经历时发现了一些横向联系：%d 条新关系候选"
                  "（都还是候选，等更多经历来验证），%d 条被独立证据"
                  "升级确认。" % (r["created"], r["upgraded"]))[:180],
            "activity_crossrelate", value="low")
    return {"done": True, **r}


# 活动注册的**唯一权威列表**（此前有重复定义互踩：intake 夜间治理批被
# 后一个列表覆盖 → 静默失效，"模块加了能力没上去"。2026-11-12 收口为
# 单一定义，含全部五个活动。新增活动只改这里）。
ACTIVITY_SPECS = [
    ("digest", digest_available, _digest_appeal, digest_beat),
    ("n2", n2_available, _n2_appeal, n2_beat),
    ("wiki", wiki_available, _wiki_appeal, wiki_beat),
    ("track", track_available, _track_appeal, track_beat),
    _INTAKE_SPEC,                 # 夜间知识治理批（睡眠固化）——见新即学
    ("sediment", sediment_available, _sediment_appeal, sediment_beat),
    ("cross_relate", crossrelate_available, _crossrelate_appeal,
     crossrelate_beat),
]

# 游戏适配器骨架（2026-11-19）：dst/starval——默认关（activity_dst/
# activity_starval=False），注册不改变现行为；说玩时开开关+装回 E 盘 mod。
from game_adapters import ACTIVITY_SPECS as _GAME_SPECS
ACTIVITY_SPECS = ACTIVITY_SPECS + list(_GAME_SPECS)
