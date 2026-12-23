# citation_ledger.py — P5.22 L2/L3：引用式生成的证据台账（纯函数，零依赖）
#
# 设计（HARU 四层根因的结构解）：
#   L2 生成契约：每轮把**可引用证据**编成封闭清单（E1..En，带类型与
#     内容摘要），要求第一人称事实句以 [En] 标注出处；
#   出口校验：引用了不存在的 id → 该句按无据处理；无引用标记的
#     事实句不拦（比喻/想象/提问天然不带引用，保护表达自由），
#     但**落库时被记为 ungrounded claim** → L3。
#   L3 claim 账：chat_log 行携带 claims 结构，render 组装时把
#     上一轮的 ungrounded 事实句显式标出来——她的过去对她自己
#     诚实，续写链从数据源头断开。
#
# 验证面与界限（诚实）：id 存在性可精确验证；"引用是否真的支撑
# 句子内容"不可机验——清单呈现OCR/账本的**原文摘要**让夸大在
# prompt 内自暴，残余交给 L3 落账+人工抽审。本模块不做任何
# 词表/形态判断（与 L1 立法一致）。

import re

_CITE_RE = re.compile(r"\[(E\d{1,2})\]")
_SENT_SPLIT = re.compile(r"([。！？!?…；;\n])")

# 第一人称事实叙述的**最小触发**（不是闸！只为挑出需要记账的句子——
# 判错代价=某句话没被记进 claim 账，不拦任何输出；与形态闸本质不同）
_FIRST_PERSON_RE = re.compile(r"我|刚|方才")
_FACTIVE_HINT_RE = re.compile(
    r"看|听|扫|瞥|确认|检查|理|整理|收拾|搜|查|做|跑|玩|打开|启动|删|改|"
    r"备份|同步|上线|亮|显示|写|读|练|修|调|刷|逛|弄|试")


def build_ledger(items, max_items=8):
    """items: [(kind, text, meta)] kind∈{act obs evt user_report}。
    返回 (ledger_text, id_map)。obs 类必须带内容摘要（防夸大的关键：
    "屏幕上有 X"的证据清单直接把 OCR 实际文本列出）。"""
    rows, id_map = [], {}
    n = 0
    for kind, text, meta in items:
        if n >= max_items:
            break
        t = str(text or "").strip()
        if not t:
            continue
        n += 1
        eid = f"E{n}"
        id_map[eid] = kind
        if kind == "obs":
            rows.append(f"- {eid}[屏幕上看到] {t[:160]}")
        elif kind == "act":
            # 2026-11-11：120→200——活动体验条目现带"（来源 URL）"段，
            # 120 会把出处整段截掉（②b 实锤），可验证引用进不了清单。
            # 2026-11-26：220 字浏览经历行带 110 字摘要，200 会切掉摘要
            # 尾巴——回答侧刚拿到材料又被证据清单截断，等于没修。240 刚好
            # 容纳"标题+摘要+出处尾"且仍是可读的一段。
            rows.append(f"- {eid}[我做过] {t[:240]}")
        elif kind == "evt":
            rows.append(f"- {eid}[发生的事] {t[:120]}")
        elif kind == "user_fact":
            rows.append(f"- {eid}[用户登记的事实] {t[:120]}")
        else:
            rows.append(f"- {eid}[ta说的] {t[:120]}")
    if not rows:
        return "", {}
    header = ("【本轮可引用证据（引用用，不是要照念的话）】"
              "说到自己做过/看到/确认过的事，句末用 [E编号] 标注出处；"
              "清单里没有的，就不要当作事实说——可以想象、可以问、"
              "可以说不知道。")
    return header + "\n" + "\n".join(rows), id_map


def parse_citations(text, id_map=None):
    """(cleaned_text, claims, violations)
    id_map: 本轮证据 id 集合（None=跳过存在性校验）。
    引用不存在 id 的句子 → violations（调用方剔除）；
    无标记的第一人称叙述句保留输出但记为 ungrounded claim（L3 落账，
    不拦——比喻/想象/提问自由必须保住）。"""
    if not text:
        return text, [], []
    id_map = id_map or {}
    parts = _SENT_SPLIT.split(str(text))
    kept, claims, violations = [], [], []
    for i in range(0, len(parts), 2):
        s = parts[i]
        punct = parts[i + 1] if i + 1 < len(parts) else ""
        ids = _CITE_RE.findall(s)
        stripped = _CITE_RE.sub("", s).strip()
        if ids and id_map and any(e not in id_map for e in ids):
            violations.append(stripped[:60])
            continue
        kept.append(stripped + punct)
        if _FIRST_PERSON_RE.search(stripped) and _FACTIVE_HINT_RE.search(stripped):
            claims.append((stripped[:120], ids))
    cleaned = "".join(kept).strip()
    return cleaned, claims, violations


def format_claims_for_log(claims, id_map):
    """转成落库结构：[{s, cited:[有效id], ungrounded:bool}]。"""
    out = []
    for s, ids in claims:
        good = [e for e in ids if e in id_map]
        out.append({"s": s, "cited": good, "ungrounded": not good})
    return out


def collect_items(kg, life_lines=None, chat_rows=None, recent_n=3):
    """从真实状态收集证据条目（纯读）。
    life_lines: _life_events 渲染行（act）；
    eye_text 节点: OCR 实际文本原文进摘要（夸大自暴的核心设计）；
    Steam_* 观察事件: evt；chat_rows 用户输入: user_report。"""
    import time as _t
    items = []
    # 自引语洗白排除（2026-11-11"第12层"案）：她的表达文本回写成
    # 体验账后，下次被自己引用为 E 证据=谎话洗白链。指纹确定性可辨：
    # 真实体验记录从不带 [E?] 引用标（引用标只产生于表达成品），
    # 凡含 [E<digit> 的体验行即复读句，不进 factual 证据清单。
    for ln in (life_lines or [])[:6]:
        _l = str(ln).lstrip("- ")
        if re.search(r"\[E\d", _l):
            continue
        items.append(("act", _l, None))
    _now = _t.time()
    eyes = []
    if kg is not None:
        with kg._lock:
            for n in kg.nodes.values():
                nid = str(n.id)
                if nid.startswith("eye_text"):
                    ca = getattr(n, "created", None)
                    ct = 0.0
                    if hasattr(ca, "timestamp"):
                        ct = ca.timestamp()
                    elif ca:
                        for _fmt in ("%Y/%m/%d %H:%M:%S",
                                     "%Y-%m-%d %H:%M:%S"):
                            try:
                                import datetime as _dt
                                ct = _dt.datetime.strptime(
                                    str(ca)[:19], _fmt).timestamp()
                                break
                            except ValueError:
                                continue
                    eyes.append((ct, nid, n.extra_attrs or {}))
            steam = [str(n.id) + " " + str((n.extra_attrs or {}).get("text") or "")
                     for n in kg.nodes.values()
                     if str(n.id).startswith("Steam_")]
    for _ct, _nid, ea in sorted(eyes, reverse=True)[:2]:
        if _now - _ct > 6 * 3600:
            continue
        texts = [str(t.get("text") or "") for t in (ea.get("texts") or [])][:12]
        if texts:
            items.append(("obs", "屏幕文字内容：" + " / ".join(texts), None))
    for s in steam[-3:]:
        items.append(("evt", s.replace("Steam_game_started_", "进程观察: ")[:80], None))
    # 活动体验证据（2026-11-10 经验→表达链路修复）：_note_experience 落图
    # 的 activity_experience 节点（digest 正文摘要/N2 收获/卡组笔记进度）
    # 此前完全不在收集范围——她表达时引用不到自己刚做的活动的**内容**，
    # 只能说标题级（19:02"折纸飞机标题挺正经——"戛然而止的根因），正文
    # 转述无据必被审查拦。收 24h 内 high/medium 档（low 档日常过手不进
    # 证据），带 urls 出处；trust=observed 是她自己的经历记录，非伪装
    # 外部事实。
    acts_exp = []
    if kg is not None:
        with kg._lock:
            for n in kg.nodes.values():
                ea = n.extra_attrs or {}
                if (str(nid_ := str(n.id)).startswith("Activity_")
                        and ea.get("type") == "activity_experience"
                        and (ea.get("value") in ("high", "medium")
                             or ea.get("kind") == "activity_intake")):
                    ca = getattr(n, "created", None)
                    ct = 0.0
                    if hasattr(ca, "timestamp"):
                        ct = ca.timestamp()
                    elif ca:
                        for _fmt in ("%Y/%m/%d %H:%M:%S",
                                     "%Y-%m-%d %H:%M:%S"):
                            try:
                                import datetime as _dt2
                                ct = _dt2.datetime.strptime(
                                    str(ca)[:19], _fmt).timestamp()
                                break
                            except ValueError:
                                continue
                    if _now - ct <= 24 * 3600:
                        acts_exp.append((ct, n))
    # 排序键只用 ct：同拍创建的体验 ct 相同，元组第二元素（Node）参与
    # 比较会 TypeError（E2E 模拟实锤——三条同批体验必崩，生产级隐患）。
    for _ct, _n in sorted(acts_exp, key=lambda x: x[0], reverse=True)[:3]:
        _ea = _n.extra_attrs or {}
        _urls = [str(u) for u in (_ea.get("urls") or [])][:1]
        _line = str(_ea.get("text") or "")[:120]
        if _urls:
            _line += "（来源 " + _urls[0][:64] + "）"
        if _line and not re.search(r"\[E\d", _line):
            # 同上：带引用标的行=表达复读，不作证据
            items.append(("act", _line, None))
    for r in (chat_rows or [])[-4:]:
        ui = str((r or {}).get("user_input") or "").strip()
        if ui and not ui.startswith(("(主动)", "(FAS")):
            items.append(("user_report", ui[:100], None))
    # 配置登记的客观事实（生日等，2026-11-30 实锤）：blessing_occasion
    # 节点带 date/date_text，是用户亲自登记的可核对事实。此前只在主体
    # 事实块里，E 清单（"清单里没有的不要当事实说"）里没有 → 模型两句
    # 都答"不知道/得你告诉我"。进证据清单，和主体事实双保险。
    if kg is not None:
        with kg._lock:
            for n in kg.nodes.values():
                ea = n.extra_attrs or {}
                if str(ea.get("type") or "") != "blessing_occasion":
                    continue
                _date = str(ea.get("date") or "")
                if not _date:
                    continue
                _occ = str(ea.get("occasion") or "场合")
                _dtxt = str(ea.get("date_text") or _date)
                _rel_note = str(ea.get("time_relation_note") or "")
                _fact_line = "用户%s：%s（用户配置登记" % (_occ, _dtxt)
                if _rel_note:
                    _fact_line += "；" + _rel_note
                _fact_line += "）"
                items.append(("user_fact", _fact_line, None))
    # 类别交错混排（2026-11-11 整合修复）：收集顺序里 life_lines(≤6)+
    # obs(≤2)+evt(≤3) 排在体验/用户消息之前，build_ledger 取前 8 时
    # **体验与用户消息常被整体挤出**（E 清单单一化——全是行为行/屏幕行，
    # 她刚做的活动的正文证据反而进不了清单）。按类别轮转重排（组内保持
    # 原有新近序），max_items 不变的前提下保证 8 条里各类都有代表。
    _buckets = {}
    for _it in items:
        _buckets.setdefault(_it[0], []).append(_it)
    _order = ("user_fact", "act", "exp", "obs", "evt", "user_report")
    _mixed, _idx = [], 0
    while any(_buckets.values()):
        k = _order[_idx % len(_order)]
        if _buckets.get(k):
            _mixed.append(_buckets[k].pop(0))
        _idx += 1
    return _mixed
