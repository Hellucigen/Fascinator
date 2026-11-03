# comm_state.py — 命题级交际记账（P1：told 落账 + 三通道分类）
#
# 定位（2026-10-31 架构设计 P1）："这条具体事实我告诉过用户没有"是**账本**，
# 不是判断力。全部为纯函数：不碰扩散、不加边、不调 LLM、不改 confidence/遗忘。
# CG 只写在**承载文本的内容节点**的 extra_attrs.cg 上（形态与 _stamp_shared
# 的戳记同构，零扩散足迹）；裸概念节点不持有事实级状态（用户提及一个词 ≠
# 用户知道相关事实）。
#
# cg = {"st": "told", "told_by": CI_id, "ts": epoch,
#       "reminds": [ts,...]}                # P1 只实现 told；其余态 P2
# 时间语义：told 是历史事实，永不过期、永不因冷却/TTL 重新变成 news；
# 时间只允许影响"提醒价值"（remind 通道的判据之一）。

import re
import time

# 归一文本达到这个长度的节点才算"命题"（太短的纯词不算）
MIN_PROP_LEN = 6
# 大节点文本被"表达覆盖"判据（讲到了它）：二元组包含度
MATCH_CONTAINMENT = 0.5
# "同一事实的重复来源"判据（近等价改写）：高到 0.85 才算 dup——
# 标题相同但"没细读→读了一页"这类实质尾差必须留在 news 侧
DUP_CONTAINMENT = 0.85
# 提醒节流（语境派生，非冷却冒充新颖度）：同一命题 6h 内提醒至多一次
REMIND_MIN_GAP_S = 6 * 3600.0
# 提醒语境窗：用户近 30min 内的话重新触及该命题锚点
REMIND_CONTEXT_WINDOW_S = 1800.0


def norm(s):
    return "".join(ch for ch in str(s or "") if ch.isalnum())


def bigrams(s):
    s = norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else \
        ({s} if s else set())


def _contain(a, b):
    """a 的二元组有多少出现在 b 里（a 被 b 覆盖度）。"""
    A, B = bigrams(a), bigrams(b)
    if not A or not B:
        return 0.0
    return len(A & B) / len(A)


_ANCHOR_RE = re.compile(
    r"[A-Za-z][A-Za-z0-9 .\-]{2,}"                  # 拉丁串（含空格/连字符整体）
    r"|[\u4e00-\u9fff]{4,}")                        # 中文串锚（≥4 字）


def anchors(s):
    """命题的强锚点集：拉丁串按分隔符拆成原子词（HOUSAB/WhatsApp 各自）+
    长中文串；全部**归一**后比对（回答文本里没有空格/标点可比）。"""
    out = set()
    for m in _ANCHOR_RE.findall(str(s or "")):
        for part in re.split(r"[ .\-]+", m):
            p = norm(part).lower()
            if len(p) >= 4 or (p and all("\u4e00" <= c <= "\u9fff"
                                         for c in p) and len(p) >= 4):
                out.add(p)
    return out


def _anchor_hit(node_text, hay_norm_lower):
    return any(a and a in hay_norm_lower for a in anchors(node_text))


def _anchors_cjk_hit(node_text, user_text):
    """命题的**实质中文**锚（长中文串与其 4-gram）是否出现在用户句。
    专名（拉丁）不算——提及概念≠引用事实。"""
    hay = norm(user_text)
    if not hay:
        return False
    for run in re.findall(r"[一-鿿]{4,}", str(node_text or "")):
        if run in hay:
            return True
        for i in range(len(run) - 3):
            if run[i:i + 4] in hay:
                return True
    return False


def prop_text(node):
    """内容节点的命题文本：text 优先，退 attr_evidence；无文本→不是命题。"""
    ea = getattr(node, "extra_attrs", None) or {}
    t = str(ea.get("text") or ea.get("attr_evidence") or "").strip()
    return t if len(norm(t)) >= MIN_PROP_LEN else ""


def is_matched(node_text, answer_text):
    """最终说出口的句子是否真的讲到了这条命题（CI basis ≠ 表达内容）。
    判据：二元组覆盖 ≥0.5，或命中任一强锚点（专名/长中文串原样出现）。"""
    if not node_text or not answer_text:
        return False
    if _contain(node_text, answer_text) >= MATCH_CONTAINMENT:
        return True
    return _anchor_hit(node_text, norm(answer_text).lower())


def matched_propositions(pairs, answer_text):
    """pairs=[(id,text)] → 实际被表达覆盖到的命题 id。"""
    return [pid for pid, txt in pairs if is_matched(txt, answer_text)]


def classify(pairs, cg_map):
    """三分类（返回 news / dup 的 id 列表）。
    pairs: [(id, 命题文本)]；cg_map: {id: cg|None}（节点现状）。
    - 无 cg 且不与任何已讲文本近等价 → news
    - 有 cg（told）→ dup
    - 无 cg 但与某条已讲文本 dup 级重合 → 重复来源（dup，**知识仍可入图**，
      只是不能再当新闻宣布）"""
    news, dup = [], []
    told_texts = [t for pid, t in pairs if cg_map.get(pid)]
    for pid, txt in pairs:
        if cg_map.get(pid):
            dup.append(pid)
            continue
        if any(_contain(txt, tt) >= DUP_CONTAINMENT for tt in told_texts):
            dup.append(pid)
        else:
            news.append(pid)
    return news, dup


def remind_context(pairs, cg_map, user_recent_text, now):
    """提醒语境（P1 基本判据）：news=0 时，用户近窗话语重新锚到某条
    told 命题，且该命题 6h 内未被提醒过 → 允许一次 remind。
    持续高激活本身**不构成**提醒理由。"""
    if not user_recent_text:
        return []
    ur = norm(user_recent_text).lower()
    allowed = []
    for pid, txt in pairs:
        cg = cg_map.get(pid)
        if not cg:
            continue
        last = max([float(x) for x in (cg.get("reminds") or [])] or [0.0])
        if now - last < REMIND_MIN_GAP_S:
            continue
        if _anchor_hit(txt, ur):
            allowed.append(pid)
    return allowed


def stamp_told(nodes_get, ci, matched_ids, ci_id, now,
               act_type="statement"):
    """投递成功后的记账（由持有 kg 锁的调用方传入 nodes_get(id)->node）。
    只讲 matched（实际被表达覆盖）的命题；concept/无文本节点自动不在其中。
    幂等：已有 cg 的节点只补 remind/不重置 told 时间（历史不篡改）。"""
    ea = getattr(ci, "extra_attrs", None)
    if ea is None:
        return []
    ea["propositions"] = list(matched_ids)
    ea["act_type"] = act_type
    newly = []
    for pid in matched_ids:
        n = nodes_get(pid)
        if n is None:
            continue
        nea = n.extra_attrs
        if nea is None:
            nea = {}
            n.extra_attrs = nea
        cg = nea.get("cg")
        if not cg:
            nea["cg"] = {"st": "told", "told_by": ci_id, "ts": now,
                         "reminds": []}
            newly.append(pid)
        elif act_type == "remind":
            cg = dict(cg)
            cg["reminds"] = list(cg.get("reminds") or []) + [now]
            nea["cg"] = cg
            newly.append(pid)
    return newly


# ── P2：用户反馈 → 命题状态转移（收到回应≠理解；理解≠认同；提及概念≠知道事实）──

_RE_KNOWN = re.compile(r"(我之前就|我早就|我本来就)?(知道|了解)(这个|这件事|这事|它|这个信息)?")
_RE_DISPUTE = re.compile(r"不是这样|你说错|说错了|这个信息不对|信息有误|实际上应该是|不对吧|搞错了")
_RE_PROBE = re.compile(r"然后呢|后来呢|为什么会这样|怎么回事|具体说|具体是|怎么样了|展开说说|接着说")
_RE_HEDGE = re.compile(r"吧[。？?！!]?\s*$|可能|也许|大概|好像|说不定|应该")
_RE_QMARK = re.compile(r"[？?]\s*$|吗[。？?！!]?\s*$|(什么|怎么|为什么|哪些|谁)")


def _is_question(user_text: str) -> bool:
    return bool(_RE_QMARK.search(str(user_text or "").strip()))


_RE_ACCEPT = re.compile(r"确认了?|没错|是的|对的?|确实是这样")


_RE_ACK_ONLY = re.compile(r"^(嗯+|哦+|噢+|好的?|行|原来如此|这样啊|哈哈+|哈哈|6|牛|👍|👌)[。！~！~\s]*$")
_RE_PLAIN_KNOWN = re.compile(r"(知道了|明白了|了解了|懂了)[。！~\s]*$")


def classify_reaction(user_text: str):
    """六种用户行为的闭合词表判定（词表级，非 NLP；未命中→None=普通语境）。
    优先级：disputed > known > probe > ack。模糊确认（知道了/明白了）归 ack，
    不因含"知道"就跳 shared。"""
    t = str(user_text or "").strip()
    if not t:
        return None
    if _RE_DISPUTE.search(t):
        return "disputed"
    # 内容否定短句（"HOUSAB 不是仿冒站"）：不含固定短语但构成异议——
    # 是否真指到命题由 associate 的双向内容判据把关，这里只供候选
    if re.search(r"不是|并不|没有这|错了|有误", t) and len(t) <= 40:
        return "disputed"
    m = _RE_KNOWN.search(t)
    if m and (m.group(1) or m.group(3)):
        return "known"                       # "我之前就知道这个"形态才够格
    if _RE_PROBE.search(t):
        return "probe"
    if _RE_ACK_ONLY.match(t) or _RE_PLAIN_KNOWN.match(t):
        return "ack"
    return None


def _prop_hit(prop_text_, user_text):
    """用户话语是否真的触及这条命题（内容级，非概念级）。"""
    if not prop_text_ or not user_text:
        return False
    if _contain(prop_text_, user_text) >= 0.5:
        return True
    return _anchor_hit(prop_text_, norm(user_text).lower())


def associate(kg, user_text, utt_id, now,
              recent_window_s: float = 5400.0):
    """把用户回应关联到具体表达事件与命题（P2 核心）。

    规则：
      restate/known/disputed → 内容匹配即可命中（隔很久的明确回应也合法）；
      probe/ack/普通回应     → 只作用于**时间邻近**（≤90min）的最近表达，
                                隔久的"嗯"不升级任何旧命题；
      命中 0 条命题           → 不更新（关联不确定时宁可不记）。
    返回 [(prop_id, old_st, new_st)]。历史追加去重，told 原始记录永保留。"""
    react = classify_reaction(user_text)
    told_scan = []
    hits = []
    with kg._lock:
        for nid, node in kg.nodes.items():
            ea = getattr(node, "extra_attrs", None) or {}
            cg = ea.get("cg")
            if not cg or not cg.get("st"):
                continue
            told_scan.append((nid, node, cg))
    if not told_scan:
        return []
    # 时间邻近：最近一次 told 表达（按 cg.ts 最大值）
    latest_ts = max((float(cg.get("ts") or 0) for _, _, cg in told_scan),
                    default=0.0)
    recent_enough = latest_ts and (now - latest_ts) <= recent_window_s
    for nid, node, cg in told_scan:
        pt = prop_text(node)
        if not pt:
            continue
        hit = _prop_hit(pt, user_text)
        if react == "disputed":
            # 纠正必须双向指到内容：用户句与命题互相覆盖 ≥0.5，且命题的
            # 实质中文锚出现在纠正句里——纯专名锚点会把同簇命题连坐
            # （2026-10-31 实测：HOUSAB 锚点波及"搜索结果第三条"命题）
            if (_contain(user_text, pt) >= 0.5
                    and _anchors_cjk_hit(pt, user_text)):
                hits.append((nid, node, cg, "content"))
        elif (cg.get("st") == "disputed"
              and _RE_ACCEPT.search(user_text or "")
              and _anchor_hit(pt, norm(user_text).lower())):
            # 争议解除：确认词 + 锚点即可（用户只需确认，不必复述全文）；
            # disputed→shared，异议留 hist
            hits.append((nid, node, cg, "accept"))
        elif react == "known":
            # 明确声明"我知道"：指向具体命题（内容命中）或刚说完的
            # （时间邻近，"这个"指代刚刚那句）——提过概念≠知道事实
            if hit or recent_enough:
                hits.append((nid, node, cg, "content" if hit else "recent"))
        elif react in ("probe", "ack"):
            # 追问/普通回应只对刚说完的话成立（隔久的"嗯"不升级旧命题）
            if recent_enough:
                hits.append((nid, node, cg, "recent"))
        elif react is None and _contain(pt, user_text) >= 0.35                 and _anchors_cjk_hit(pt, user_text):
            # 无词表命中但命题**实质内容**被覆盖（含中文锚，专名不算）：
            # 复述（shared）或疑问/试探（acknowledged）——问句/迟疑探测分流。
            # 纯专名提及（"HOUSAB 在第三条"）不升级事实。
            hits.append((nid, node, cg, "content"))
    if not hits:
        return []
    changes = []
    for nid, node, cg, how in hits:
        st = cg.get("st")
        if react == "disputed":
            new = "disputed"
        elif react == "known":
            new = "shared"
        elif react == "probe":
            new = "acknowledged" if st == "told" else st
        elif react == "ack":
            new = "acknowledged" if st == "told" else st
        elif how == "accept" and st == "disputed":
            new = "shared"                        # 争议解除，异议留 hist
        elif how == "content":
            # 内容级回应：疑问/迟疑 → acknowledged（读到≠认同）；
            # 平实陈述 → shared（复述=理解的操作性检验）
            if _is_question(user_text) or _RE_HEDGE.search(user_text or ""):
                new = "acknowledged" if st == "told" else st
            else:
                new = "shared" if st in ("told", "acknowledged") else st
        else:
            new = st                              # 无特判 → 不变
        if new == st and st in ("shared", "disputed", "acknowledged"):
            continue                              # 重复回应不追加相同记录
        if new == st:
            continue
        cg2 = dict(cg)
        hist = list(cg2.get("hist") or [])
        if hist and hist[-1].get("st") == new and hist[-1].get("by") == utt_id:
            continue
        hist.append({"st": new, "ts": now, "by": utt_id or "",
                     "why": react or "response", "how": how})
        cg2["hist"] = hist[-12:]
        cg2["st"] = new
        cg2["last_reaction"] = {"ts": now, "by": utt_id or "",
                                "why": react or "response"}
        nea = getattr(node, "extra_attrs", None) or {}
        nea["cg"] = cg2
        node.extra_attrs = nea
        changes.append((nid, st, new))
    return changes


def cg_tag(node):
    """被动材料渲染用的短标记（无 CG → 空）。"""
    cg = (getattr(node, "extra_attrs", None) or {}).get("cg") or {}
    st = cg.get("st")
    return {None: "", "told": "(已告知)", "acknowledged": "(用户已回应)",
            "shared": "(用户明确确认)", "disputed": "(存在异议)"}.get(st, "")


# ── P3：持续承诺（commitment）——请求、结算、交付、取消 ──
# 复用 CI 结构（type=intention, status="tracked"——刻意避开 ST_READY，
# 不进表达候选池）；生命周期 cstate: open→working→ready→delivered|cancelled。
# 任务完成≠承诺完成：结果入图只到 ready；delivered 只认真实交付证据。

_COMMIT_RE = re.compile(
    r"帮我校?准?查一下|查一下|查查|帮我查|搜一下|去查|调查一下|查到了告诉我|"
    r"看看.{0,12}(?:实际|到底|究竟|是什么|干什么用的?|做什么用的?)")
_CANCEL_RE = re.compile(r"算了|不用查了?|别查了?|不需要查|不用管那个了?")
_IMP_WORDS = {"查一下", "查查", "帮我查", "搜一下", "去查", "调查一下",
              "帮我", "看看", "实际", "到底", "究竟", "用途", "告诉我",
              "查到了", "是什么", "干什么", "那个", "这个", "一下"}


def norm_key(s):
    return norm(s).lower()


# P5.8 泛称的原则化判定（接替整串命中块表——"能看到的地点"漏网实锤）：
# 中文复合名词的**中心语在尾部**，尾部是泛称中心语（地点/时间/研究/…）
# 的短语不是调查目标；疑问/能愿前缀（哪里能看到…）同理。表本身仍可能
# 不全，但判定从"逐条枚举短语"降为"枚举语言功能词"——功能词集小且封闭。
_GENERIC_HEADS = {"地点", "时间", "研究", "信息", "资料", "情况", "方式",
                  "问题", "内容", "细节", "进展", "动态", "消息", "排名",
                  "榜单", "评价", "口碑", "教程", "攻略", "原理", "危害",
                  "作用", "用途", "方法", "历史", "起源", "影响", "关系",
                  "价格", "发现方式", "上线时间", "发布时间"}
_INTERROG_PREFIX = ("什么", "怎么", "如何", "为什么", "哪些", "哪个",
                    "哪里", "哪儿", "多少", "能不能", "有没有", "是不是",
                    "是否", "能否")


def _is_generic(k):
    if k in _GENERIC_HEADS:
        return True
    if len(k) > 2 and k[-2:] in _GENERIC_HEADS:
        return True
    return k.startswith(_INTERROG_PREFIX)


def target_key(parsed_nodes, text):
    """请求的目标锚（2026-10-31 E2E 实锤修复）：解析概念里**排除枢纽与
    日期后取最长**——旧实现取第一个，把 'Fascinator' 当成了调查目标
    （真实请求"查一下圆周率日"开账成 target=fascinator）。
    2026-11-01 实锤追加：泛称尾词不是调查目标——"查一下甜味剂的危害
    最新研究"曾开账成 target=最新研究（每条新闻标题都含它=枢纽污染，
    round-1 搜索词也跟着跑偏成泛新闻）。泛称候选降权到实体之后。"""
    _skip = {"用户", "haru", "fascinator", "self", "fas"}
    cands = []
    for n in (parsed_nodes or []):
        raw = str(n or "")
        k = norm_key(raw)
        if len(k) < 2 or k in _skip or k in _IMP_WORDS:
            continue
        if re.fullmatch(r"[0-9/.:-]+", raw.strip()):
            continue                          # 日期/数字概念不是调查目标
        # 泛称降权：实体候选整体排在泛称之前（同级内长度优先），
        # 仍可兜底（句里只有泛称时照选）
        cands.append((0 if _is_generic(k) else 1, len(k), k))
    if cands:
        cands.sort(reverse=True)              # 实体优先，泛称兜底
        return cands[0][2]
    best, blen = "", 0
    for w in re.split(r"[，。,.!！?？\s、的了吗呢吧啊]", str(text or "")):
        k = norm_key(w)
        if len(k) >= 2 and k not in _IMP_WORDS and len(k) > blen \
                and not _COMMIT_RE.search(w):
            best, blen = k, len(k)
    return best or None


def should_create_commitment(existing_cstates, key):
    """幂等：同 key 已有未完结承诺 → 不重复开账。"""
    return not any(c in ("open", "working", "ready")
                   for c in (existing_cstates or []))


# ── P4.1：承诺驱动探索（复用 self-search 管线的计划纯函数）──
# 动机分离：source=commitment 的探索由欠账驱动，不占 curiosity 的随机
# seed；两者共用同一执行管线（do_web_search/入图/留痕）。
COMMIT_MIN_GAP_S = 1800.0        # 同一承诺两次尝试的最小间隔（延后而非循环）
COMMIT_MAX_ATTEMPTS = 3          # 自动尝试上限；超过则停止自动重搜（保留账）


def commitment_search_plan(commits, searched_keys, now,
                           min_gap_s: float = COMMIT_MIN_GAP_S,
                           max_attempts: int = COMMIT_MAX_ATTEMPTS):
    """从 open/working 承诺中挑一个本轮要探索的（纯函数，零副作用）。

    commits: [(ci_id, ea_dict)]（调用方从图里取，ea 含 target_key/target_disp/
             cstate/attempts/last_attempt_ts）
    searched_keys: 已查过的 {target|query} 归一集合（explorer 去重集）。
    返回 (ci_id, query, target_key) 或 None。

    规则：
      - 只认 open/working；ready/delivered/cancelled 不再探索（§5）。
      - attempts ≥ max → 停止自动重搜（账保留，等用户或新证据）。
      - 距上次尝试 < min_gap → 延后（不是每几十秒重复触发）。
      - (target, query) 在去重集 → 跳过（同一目标只查一次，除非换措辞）。
      - 多承诺按 created_ts 最早优先（先来先还，基本公平）。"""
    best = None
    for cid, ea in (commits or []):
        st = str(ea.get("cstate") or "")
        if st not in ("open", "working"):
            continue
        key = norm_key(ea.get("target_key") or "")
        if not key:
            continue
        attempts = int(ea.get("attempts") or 0)
        if attempts >= max_attempts:
            continue
        if str(ea.get("result_status") or "") == "exhausted":
            continue                     # 交代过穷尽 → 只等用户/新证据重激活
        ra = float(ea.get("retry_after") or 0)
        if ra and now < ra:
            continue                     # unavailable 的退避窗（网络错误短重试）
        last = float(ea.get("last_attempt_ts") or 0)
        # unavailable 的重试间隔走 retry_after（短），不走 1800s 常规间隔
        _gap = 900.0 if str(ea.get("result_status") or "") == "unavailable"             else min_gap_s
        if last and now - last < _gap:
            continue
        disp = str(ea.get("target_disp") or "").strip() or key
        query = disp
        if searched_key_for(key, query) in (searched_keys or set()):
            continue
        created = float(ea.get("created_ts") or 0)
        if best is None or created < best[3]:
            best = (cid, query, key, created)
    if best is None:
        return None
    return best[0], best[1], best[2]


def search_outcome_plan(results_raw, q, attempts, net_failures=0):
    """把一轮真实搜索的原始返回分成可交付的调查结果语义（纯函数）。

    返回 dict：
      status: success | partial | inconclusive
              （unavailable/exhausted 由调用方在异常/上限分支处理）
      go_ready: bool —— 是否生成"调查交代节点"进入 ready
      record_text: 交代节点文本（go_ready 时非空；来自真实尝试，无编造）
      relevant_n: 相关结果条数（全部保留进搜索记录节点当证据）

    诚实分级（§二）：找到相关网页 ≠ 可靠证据——一律 partial 起步；
    ≥3 条相关才允许标 success（且记录的是"找到 N 条相关资料"，
    不是"已经回答"）。0 条相关 = inconclusive（服务正常但没找到）。"""
    ql = str(q or "").lower()
    # 前缀收紧（2026-11-01 实锤："深海热泉"退化结果《深海》电影靠
    # 2 字前缀混进相关计数）。单段查询要求全匹配；多段查询保留 2 字
    # 前缀（长查询的标题级命中本来就稀）。
    _single = " " not in ql.strip()
    def _rel(r):
        blob = (str(r.get("title", "")) + str(r.get("snippet", ""))).lower()
        if _single:
            return ql in blob
        return ql in blob or (len(ql) >= 2 and ql[:2] in blob)
    rel = [r for r in (results_raw or []) if _rel(r)]
    n = len(rel)
    if n == 0:
        status = "inconclusive"
        go_ready = (attempts + 1) >= 3      # 连"没找到"也攒够次数才交代
        record = (f"调查「{q}」：搜了 {attempts + 1} 次，都没有找到可靠的"
                  f"资料——先如实交个底，不拿猜测糊弄。") if go_ready else ""
        return {"status": status, "go_ready": go_ready,
                "record_text": record if go_ready else "", "relevant_n": 0}
    status = "success" if n >= 3 else "partial"
    return {"status": status, "go_ready": False, "record_text": "",
            "relevant_n": n}


def survey_record_text(target_disp, attempts, status, detail=""):
    """不可用/穷尽场景的交代节点文本（全部来自真实尝试计数）。"""
    if status == "unavailable":
        return (f"调查「{target_disp}」：搜索服务一直连不上"
                f"（试了 {net_fail_repr(attempts)} 次，{detail}），"
                f"还没能完成调查。")
    if status == "exhausted":
        return (f"调查「{target_disp}」：试了 {attempts} 次"
                f"{'，' + detail if detail else ''}，"
                f"还是没找到能确认的可靠资料——先如实说一声，"
                f"不拿猜测糊弄。")
    return f"调查「{target_disp}」：{detail}"


def net_fail_repr(n):
    return f"{n} 次" if n > 1 else "1 次"


def reactivate_commitment(ea, now, reason="user_reask"):
    """重新激活（用户明确再要求 / 重提同目标）：新一轮尝试，历史保留。"""
    hist = list(ea.get("history") or [])
    hist.append({"cstate": ea.get("cstate"), "result_status":
                 ea.get("result_status"), "ts": now, "why": reason})
    ea["history"] = hist[-12:]
    ea["cstate"] = "open"
    ea["attempts"] = 0
    ea["net_failures"] = 0
    ea["result_status"] = None
    ea["retry_after"] = 0
    ea["last_attempt_ts"] = 0
    ea["updated_at"] = time.strftime("%Y/%m/%d %H:%M:%S")
    ea["updated_ts"] = now
    return ea


# ── P4.3：证据质量评估（只用搜索已返回的数据，零新增调用/抓取）──
# 结果状态（success/partial/…）描述"搜索执行得怎么样"；
# evidence assessment 描述"拿到的材料能不能支撑回答"。两者正交。

_ASPECT_SPLIT = re.compile(
    r"[，。,.!！?？\s、的了吗呢吧啊]|查一下|查查|帮我查|搜一下|去查|告诉我|"
    r"查到了|实际|到底|究竟|是什么|哪一天|哪些|为什么|怎么样|干什么的?|"
    r"做什么用的?|的用途|的用法|来历|背景")


def extract_aspects(text, target_key):
    """请求文本中除命令式词与目标之外的实质词段（问题面向）。"""
    t = norm_key(target_key)
    txt = re.sub(r"【[^】]*】", "", str(text or ""))   # 剥标记块（如【E2E验收】）
    out = []
    for w in re.split(r"[，。,.!！?？\s]", txt):
        for seg in _ASPECT_SPLIT.split(w):
            k = norm_key(seg)
            if len(k) >= 2 and k != t and k not in _IMP_WORDS                     and not re.fullmatch(r"[0-9/.:-]+", k):
                out.append(k)
    return out


def _domain(url):
    m = re.search(r"https?://([^/]+)", str(url or ""))
    d = (m.group(1) if m else "").lower()
    return re.sub(r"^(www|m|baike|wap)\.", "", d) if d else ""


def _tier(domain):
    """来源类型参考因素（不否决内容质量）：gov/edu=官方学术；baike/wiki=
    用户编辑；news/机构词=机构；其余=普通网页。"""
    if any(d in domain for d in (".gov", ".edu", ".org"))             or domain.endswith(".int"):
        return "official"
    if "baike" in domain or "wiki" in domain:
        return "community_edited"
    if any(w in domain for w in ("news", "daily", "times", "media")):
        return "institution"
    return "generic"


def assess_evidence(results, q, target_disp, aspects, question_text=None):
    """证据质量评估（纯函数，只吃 do_web_search 的返回结构）。

    返回 {status, independent_n, dup_clusters, coverage, source_tiers,
          years, conflicts, direct_hits}。
    status ∈ direct_support | indirect_support | insufficient |
             conflicting | unverified。

    结构判据（全部可从 title/snippet/url 复算，无正文抓取）：
      - 独立来源 = 域名不同且标题二元组相似 <0.7（同一消息的多次转载
        只算一份证据）。
      - 直接性 = 摘要里同时出现目标与断言性内容（目标之外的实质词）。
      - 冲突 = 两个独立来源对目标都给出**不同的数字/年份断言**。
        保守：只检测可结构提取的数字/年份，措辞冲突不猜。"""
    ql = norm_key(q)
    tgt = norm_key(target_disp)
    aspect_set = set(aspects or [])
    seen_domains, seen_titles = {}, []
    direct_hits, years = [], []
    tiers = {}
    for r in (results or []):
        blob = str(r.get("title", "")) + " " + str(r.get("snippet", ""))
        dom = _domain(r.get("url"))
        tb = bigrams(re.sub(r"\d+", "", norm(r.get("title"))))
        dup = any(_contain(tb, bt) >= 0.7 or bt and
                  len(bt & tb) / max(len(bt), 1) >= 0.7
                  for bt in seen_titles)
        if dup:
            continue                          # 内容近等 → 同一消息的转载，不算独立
        seen_titles.append(tb)
        seen_domains[dom] = seen_domains.get(dom, 0) + 1
        seen_domains[dom] = seen_domains.get(dom, 0) + 1
        tiers[_tier(dom)] = tiers.get(_tier(dom), 0) + 1
        nb = norm(blob)
        has_tgt = tgt and tgt in nb
        aspect_hits = [a for a in aspect_set if a in nb]
        # 断言性：目标或问题面向（aspect）出现在摘要里，且摘要足够长
        # （虚词敏感的 target 精确匹配由 aspect 命中补位："吸烟的危害"
        # vs "吸烟危害健康" 之类改写不应丢失直接证据）
        if (has_tgt or aspect_hits) and len(nb) >= max(len(tgt), 8) + 6:
            direct_hits.append((dom, aspect_hits))
        for y in re.findall(r"(?:19|20)\d{2}", blob):
            years.append(int(y))
    independent_n = len(seen_domains)
    # 覆盖率（含日期类问题的专项判定："哪一天/什么时候"问的是日期，
    # 摘要里有"X月X日"形态且伴随目标 → 视为覆盖了问题面向）
    # 日期类问句在**用户原请求**里（搜索词 q 是清洗后的目标词，不含问式）
    _q_date_ask = bool(re.search(r"哪一天|哪一年|什么时候|几号|哪个月",
                                 question_text or q or ""))
    full_cov = sum(1 for _, ah in direct_hits if ah)
    if _q_date_ask and direct_hits:
        for r in (results or []):
            blob = str(r.get("snippet", ""))
            if re.search(r"\d{1,2}月\d{1,2}日|\d{1,2}月\d{1,2}", blob)                     and tgt in norm(blob):
                full_cov += 1
                break
    coverage = ("full" if direct_hits and full_cov
                else ("partial" if direct_hits else "keyword_only"))
    # 冲突：同目标的不同年份数字断言（独立域名间）
    conflicts = []
    yr_by_dom = {}
    for r in (results or []):
        d = _domain(r.get("url"))
        blob = (str(r.get("title", "")) + str(r.get("snippet", "")))
        if tgt and tgt in norm(blob):
            ys = set(re.findall(r"(?:19|20)\d{2}", blob))
            if ys:
                yr_by_dom.setdefault(d, set()).update(ys)
    doms = list(yr_by_dom)
    for i in range(len(doms)):
        for j in range(i + 1, len(doms)):
            a, b = yr_by_dom[doms[i]], yr_by_dom[doms[j]]
            if a and b and not (a & b):
                conflicts.append((doms[i], doms[j]))
    # 综合状态
    official_direct = any(t == "official" for d, t in
                          ((dom, _tier(dom)) for dom in seen_domains))
    status = "unverified"
    if conflicts:
        status = "conflicting"
    elif direct_hits and coverage == "full" and independent_n >= 2:
        status = "direct_support"
    elif direct_hits and (official_direct or independent_n >= 2):
        status = "direct_support"
    elif direct_hits:
        status = "indirect_support"
    elif independent_n >= 1 and all(
            len(str(r.get("snippet") or "")) < 20 for r in (results or [])):
        status = "unverified"
    elif independent_n >= 1:
        status = "indirect_support"
    return {"status": status, "independent_n": independent_n,
            "dup_clusters": len(results or []) - independent_n,
            "coverage": coverage, "source_tiers": tiers,
            "years": sorted(set(years)), "conflicts": conflicts,
            "direct_hits": len(direct_hits)}


def evidence_note_text(target_disp, ev, relevant_n):
    """按证据评估生成摘要节点 text（材料行，表达层据此自然交代）。"""
    st = ev.get("status")
    n = ev.get("independent_n")
    base = f"调查「{target_disp}」：找到 {relevant_n} 条相关资料（{n} 个不同来源）。"
    if st == "direct_support":
        return base + "多个来源对目标有直接说明，可以引用。"
    if st == "indirect_support":
        return base + "有相关线索，但还没看到直接确认目标说法的来源。"
    if st == "conflicting":
        return base + "不同来源的说法对不上，暂时不能确定哪个对。"
    if st == "unverified":
        return base + "只有搜索结果的标题和摘要，还没拿到足够内容，不能算核实。"
    return base + "目前找到的材料还不足以确定答案。"


def searched_key_for(target_key: str, query: str):
    """explorer 去重集的 commitment 键形态（与好奇 (target, question) 区分）。"""
    return "commit|" + norm_key(target_key) + "|" + norm_key(query)


# ── P4.4：搜索目标提取与证据缺口驱动的补充调查 ──

# 命令/对话噪声词（从搜索 query 中剥除）
_NOISE = re.compile(
    r"^(?:你去?|帮我?|麻烦|请|能不能|可以|我想|想知道|我要|告诉?我|查到了?告诉我|"
    r"到时候告诉我|一下|帮忙|看看|去|查|了解|确认|核实|说明|交代)[查搜看问]?"
    r"|查一下|查查|搜一下|帮我查|去查|调查一下|到了?告诉我|"
    r"【[^】]*】|（E2E验收）|(?:E2E验收)"
)


def extract_search_query(text, parsed_nodes, target_key):
    """从用户原话中提取干净的搜索查询（剥离对话噪声，保留专有名词和
    实质限定词）。返回 (query, target_disp)——query 用于 do_web_search，
    target_disp 是可读的目标名。"""
    raw = str(text or "")
    # 剥除标记块
    raw = re.sub(r"【[^】]*】", "", raw)
    raw = re.sub(r"（E2E验收）", "", raw)
    # 逐段拆分后过滤命令/噪声词
    segs = re.split(r"[，。,.!！?？\s、的了吗呢吧啊]", raw)
    keep = []
    for w in segs:
        k = norm_key(w)
        if not k or len(k) < 2:
            continue
        if _NOISE.search(w):
            # 命令词段→剥掉命令部分，保留剩余实质内容
            cleaned = _NOISE.sub("", w).strip()
            ck = norm_key(cleaned)
            if len(ck) >= 2:
                keep.append(cleaned.strip())
            continue
        keep.append(w.strip())
    # 目标词：优先 parsed_nodes（非枢纽、最长）
    disp = ""
    for n in (parsed_nodes or []):
        k = norm_key(n)
        if len(k) >= 2 and k not in _IMP_WORDS and \
                k not in {"用户", "haru", "fascinator", "self", "fas"} and \
                not re.fullmatch(r"[0-9/.:-]+", str(n).strip()):
            if len(k) > len(norm_key(disp)):
                disp = str(n)
    if not disp:
        # fallback: 从保留段中取最长
        for w in keep:
            k = norm_key(w)
            if len(k) > len(norm_key(disp)):
                disp = w
    # query = 保留段拼接（去重连续相同段），限制长度
    seen_q = set()
    q_parts = []
    for w in keep:
        k = norm_key(w)
        if k and k not in seen_q:
            seen_q.add(k)
            q_parts.append(w)
    query = " ".join(q_parts)[:60].strip()
    # 二次清洗：剥掉段首残留的命令碎片
    query = re.sub(r"^(?:一下|去|帮|请|我想|要知道|你)\s*", "", query).strip()
    query = re.sub(r"\s+", " ", query)
    if len(norm_key(query)) < 2:
        query = disp or target_key or ""
    return query, disp


def identify_gaps(assessment, question_text, target_disp):
    """从 assessment + 原始问题中提取证据缺口（结构可判定的）。
    返回 [(gap_type, gap_detail)]——用于构造下一轮搜索的调整方向。"""
    gaps = []
    st = assessment.get("status") or ""
    cov = assessment.get("coverage") or ""
    qt = str(question_text or "")
    if st in ("insufficient", "unverified"):
        gaps.append(("no_direct", "没有找到直接回答目标的来源"))
    if st == "indirect_support":
        gaps.append(("indirect_only", "只有间接线索，缺少直接确认"))
    if st == "conflicting":
        gaps.append(("conflicting", "不同来源的数字/说法不一致"))
    if cov == "keyword_only":
        gaps.append(("keyword_only", "搜索只命中了关键词，没有覆盖问题的实际面向"))
    if assessment.get("dup_clusters", 0) > 0 and \
            assessment.get("independent_n", 0) <= 1:
        gaps.append(("all_transfer", "全部是转载，没有独立来源"))
    # 日期类问题没有找到日期
    if re.search(r"哪一天|哪一年|什么时候|几号|几月|上线时间|发布时间|日期", qt) \
            and not assessment.get("years"):
        gaps.append(("no_date", "问题在问时间，但搜索结果中没有找到具体日期"))
    return gaps


def next_investigation_query(ea, now):
    """缺口驱动的补充搜索（P4.4 核心）：working 承诺已有 evidence/gaps →
    构造与上轮不同的调整查询；无缺口信息时回落 target_disp。

    返回 query 或 None（无法构造更好的查询→维持原样或停止）。"""
    gaps = ea.get("gaps") or []
    tgt = str(ea.get("target_disp") or ea.get("target_key") or "")
    rounds = ea.get("search_rounds") or []
    asked = {norm_key(r.get("query") or "") for r in rounds if r.get("query")}
    if not gaps:
        return None
    # 缺口→搜索调整方向（闭合词表映射，不猜语义）
    _GAP_QUERY = {
        "no_date":        "{t} 正式上线 公告 日期",
        "indirect_only":  "{t} 官方 确认 公告",
        "conflicting":    "{t} 正式 官方公告",
        "keyword_only":   "{t} {a}",
        "all_transfer":   "{t} 官方 新闻",
        "no_direct":      "{t} 详细 说明",
    }
    for gap_type, detail in gaps:
        tmpl = _GAP_QUERY.get(gap_type)
        if not tmpl:
            continue
        # aspect 取第一个非目标词的实质段
        a = ""
        for g in gaps:
            pass  # aspects 从 ea 取
        aspects = ea.get("aspects") or []
        if aspects:
            a = str(aspects[0])
        query = tmpl.replace("{t}", tgt).replace("{a}", a)
        nk = norm_key(query)
        if nk and nk not in asked:
            return query
    return None


# ── P5.6 概念节点品质闸 ─────────────────────────────────────────────
# 搜索结果标题 → 概念节点。垃圾结果（查询=整句对话时 bing 按"你"分词
# 命中《你》汉语字典/主题曲）不得变成概念节点污染图谱。

def clean_concept_title(title):
    """搜索结果标题 → 概念候选名：剥来源分隔（" - "后缀）、括注、
    站点后缀（_百度百科 / |知乎 等）。"""
    t = str(title or "").split(" - ")[0]
    t = re.sub(r"[（(].*?[)）]", "", t).strip()
    t = re.sub(r"[_|].*$", "", t).strip()
    return t.strip()


def concept_eligible(title, snippet, target_key):
    """概念创建资格（P5.6 防垃圾闸）。返回清洗后标题（""=不合格）：
    ① 清洗后长度 ≥2；② title+snippet 与承诺目标有词面关联——目标键
    （或其 4 字前缀）出现在其中。两个条件都过才许建概念节点。"""
    t = clean_concept_title(title)
    if len(t) < 2:
        return ""
    blob = norm_key(str(title or "") + " " + str(snippet or ""))
    tk = norm_key(str(target_key or ""))
    if not tk:
        return t
    probe = tk if len(tk) <= 4 else tk[:4]
    return t if probe in blob else ""


def record_relevant_for_target(results, target_key):
    """结果级相关性闸（承诺门认领用，2026-11-01 实锤配套）：搜索记录
    的 results 至少一条在 title+snippet 中含目标键（或其 2 字前缀）。
    查询词含目标 ≠ 结果相关——bing 多词退化会按首字匹配出垃圾。
    fail-open：无目标键或无结构化 results（旧记录/文本型记录）→ True，
    沿用查询词判据不误杀。"""
    tk = norm_key(str(target_key or ""))
    if not tk:
        return True
    rs = list(results or [])
    if not rs:
        return True
    # 前缀收紧（2026-11-01 实锤）："深海热泉"的 2 字前缀"深海"命中
    # 《深海》电影标题——垃圾被当相关。4 字内用全键，更长用 4 字前缀。
    probe = tk if len(tk) <= 4 else tk[:4]
    for r in rs:
        blob = norm_key(str(r.get("title", "")) + " "
                        + str(r.get("snippet", "")))
        if tk in blob or probe in blob:
            return True
    return False
