# -*- coding: utf-8 -*-
"""knowledge_grow — 经历→实体/事实/事件 的自动知识生长管线（2026-11-21）。

M0 审计根因（黄仁勋案例实锤，生产图 10477 节点）：
  · absorb_entity_clues / knowledge_intake 只建孤立实体节点，不产 S-R-O
    事实边——"Jensen Huang" 节点建了、任职关系永远缺位；
  · 外部文本（新闻标题/晨报摘要）没有关系抽取通道（词表无 任职于/辞职/
    收购/发布，consolidate 规则只认 上线/停运/公布/续作）；
  · 无跨语言别名归并——Jensen Huang↔黄仁勋、NVIDIA↔英伟达 各建各的；
  · 新闻主张没有事件候选机制，"黄仁勋辞职"只活在她说出口的话里。

本模块在**现有统一图谱与既有约定**（fuzzy/语义查重、aliases 表、
Edge.extra_attrs 证据链、belief_revision 修订）上补这一层：

  M1 实体：已概念子串复用（图上已有的实体优先认领）+ 命名启发（人物/
     组织后缀、拉丁全名）+ LLM 类型（可选）→ 别名归并 → 复用或新建
     （低置信、带来源与首次发现时间），生而不孤（涉及边 + 孤儿救援）。
  M2 事实：确定性高精度模式（任职/辞职/发布/收购/合作/是/属于）+
     LLM 三元组（可选），一律 claim 等级（来源声称/用户转述），证据
     (evidence/url/excerpt/method) 上边；同 (s,rel,o) 只并证据不重建；
     冲突交 belief_revision。禁止把来源声称写成确定事实。
  M3 汇合：括号同位（"英伟达（NVIDIA）"）与 LLM 别名 → aliases 表 +
     别名边；事实边把不同经历的实体连进同一知识结构；独立来源投票
     走 browse_memory.bump_src_vote 既有机制。

纪律：
  · 不建平行库——一切节点/边走 graph_model 主写入口（归一漏斗+hub 守卫）；
  · 枢纽（用户/Haru/Self）不进事实端点（10-19 弹丸论破伪造涉及边教训）；
  · fail-open：LLM/嵌入不可用时确定性路径照常；
  · 幂等：grow 哨兵 + 证据集合并，同一经历重复处理零重复产物。
"""
import json
import logging
import re
import time

from graph_model import Edge, Node, is_content_scaffold
from graph_schema import HUB_ENTITY_NAMES, category_for, normalize_verbose

logger = logging.getLogger("knowledge_grow")

# ── 时序认知（M2：发生时间/报道时间/发现时间 三分）────────────────
# event_time：原文明示的事件时间（相对词按**阅读时刻**锚定解析并标注
#   basis=relative_resolved）；绝不从发布日期推断事件日期——推不出来
#   就留空（None）。
# reported_at：报道时间 = 经历（阅读）时刻。
# first_seen：系统发现时间（既有字段）。
_DATE_PATTERNS = (
    (re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日"), "ymd"),
    (re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})"), "ymd"),
    (re.compile(r"(\d{1,2})月(\d{1,2})日"), "md"),
    (re.compile(r"\b((?:19|20)\d{2})[ \-]([A-Z][a-z]{2,8})\.?[ \-](\d{1,2})\b"),
     "ym_en"),                                # 2026 Nov 21
    (re.compile(r"\b([A-Z][a-z]{2,8})\.? (\d{1,2})(?:st|nd|rd|th)?,? "
                r"((?:19|20)\d{2})\b"), "mdy_en"),   # Nov 21, 2026
)
_MONTH_EN = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
             "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_RELATIVE_DAYS = {"今天": 0, "昨日": 1, "昨天": 1, "前天": 2,
                  "刚刚": 0, "当天": 0}
_RELATIVE_MARKS = ("上周", "上月", "上周五", "周一", "周二", "周三", "周四",
                   "周五", "周六", "周日", "今年", "去年", "近日", "日前")
import datetime as _dt


def extract_event_time(text: str, anchor_ts: float = None):
    """从原文抽显式日期；相对词在 anchor_ts（阅读时刻）可靠时解析。

    返回 {"date": "YYYY-MM-DD"|None, "basis": "explicit"|"relative_resolved"
          |None, "raw": 原文片段|None}。无任何可靠参照 → date=None。
    绝不用报道日期充当事件日期。"""
    t = str(text or "")
    for rx, kind in _DATE_PATTERNS:
        m = rx.search(t)
        if not m:
            continue
        try:
            if kind == "ymd":
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            elif kind == "md":
                # 无年份的 月日：锚定在阅读年（跨年时就近取）——仍是原文
                # 明示的日期，只是年份补全
                mo, d = int(m.group(1)), int(m.group(2))
                if not anchor_ts:
                    return {"date": None, "basis": None, "raw": m.group(0)}
                y = _dt.datetime.fromtimestamp(anchor_ts).year
                try:
                    cand = _dt.date(y, mo, d)
                    anchor_d = _dt.date.fromtimestamp(anchor_ts)
                    if (anchor_d - cand).days > 180:
                        cand = _dt.date(y - 1, mo, d)
                except ValueError:
                    return {"date": None, "basis": None, "raw": m.group(0)}
                y, mo, d = cand.year, cand.month, cand.day
            elif kind == "ym_en":
                mo = _MONTH_EN.get(str(m.group(2)).lower())
                if not mo:
                    continue
                y, d = int(m.group(1)), int(m.group(3))
            else:  # mdy_en
                mo = _MONTH_EN.get(str(m.group(1)).lower())
                if not mo:
                    continue
                d, y = int(m.group(2)), int(m.group(3))
            _dt.date(y, mo, d)
            return {"date": f"{y:04d}-{mo:02d}-{d:02d}",
                    "basis": "explicit", "raw": m.group(0)}
        except (ValueError, KeyError):
            continue
    # 相对时间：仅在提供 anchor（阅读时刻=该词的可靠参照）时解析
    for word, off in _RELATIVE_DAYS.items():
        idx = t.find(word)
        if idx >= 0 and anchor_ts:
            d = _dt.date.fromtimestamp(anchor_ts) - _dt.timedelta(days=off)
            return {"date": d.isoformat(), "basis": "relative_resolved",
                    "raw": t[max(0, idx - 6):idx + len(word) + 4]}
    # 模糊相对词（上周/近日…）：只标记存在，不造具体日期
    for word in _RELATIVE_MARKS:
        if word in t:
            return {"date": None, "basis": "vague_relative",
                    "raw": word}
    return {"date": None, "basis": None, "raw": None}


def entity_timeline(kg, entity_id):
    """实体的历史变化时间线（M2.7）：事件按发生/报道时间排序，
    区分历史与当前。返回 {"events": [...], "facts": [...],
    "current": 当前仍在成立的最新事实/事件, "past": [...]}。"""
    cid = _canon_entity_id(kg, str(entity_id or ""))
    items = []
    for e in kg.get_out_edges(cid) + kg.get_in_edges(cid):
        xa = e.extra_attrs if isinstance(e.extra_attrs, dict) else {}
        other = e.dst if e.src == cid else e.src
        if xa.get("fact"):
            items.append({"kind": "fact", "rel": e.relation,
                          "other": str(other),
                          "direction": "out" if e.src == cid else "in",
                          "claim": xa.get("claim"),
                          "evidence": xa.get("evidence") or [],
                          "date": xa.get("event_time"),
                          "excerpt": xa.get("excerpt")})
    for nid, n in kg.nodes.items():
        if not str(nid).startswith("事件_"):
            continue
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        if str(ea.get("actor") or "") == cid or \
                str(ea.get("object") or "") == cid:
            items.append({"kind": "event", "event": str(nid),
                          "action": ea.get("action"),
                          "role": "actor" if str(ea.get("actor")) == cid
                          else "object",
                          "event_time": ea.get("event_time"),
                          "reported_at": ea.get("reported_at"),
                          "claim": ea.get("claim"),
                          "sources": ea.get("sources") or []})
    events = [i for i in items if i["kind"] == "event"]
    facts = [i for i in items if i["kind"] == "fact"]
    # 当前状态：时间可知的事件按 event_time 取最新；无时间的按发现序。
    # 历史=其余。注意"当前"只是查询时视图，不写回图（历史不删）。
    def _key(i):
        return i.get("event_time") or ""
    events_sorted = sorted(events, key=_key)
    current = events_sorted[-1] if events_sorted else None
    past = events_sorted[:-1] if events_sorted else []
    return {"entity": cid, "events": events_sorted, "facts": facts,
            "current": current, "past": past}


# ── 主张等级（M2：区分来源声称/用户转述/系统复述；绝不写"已确认"）──
CLAIM_SOURCE = "source_claim"     # 外部新闻/网页声称
CLAIM_USER = "user_report"        # 用户转述/教导
CLAIM_ECHO = "self_restatement"   # Haru 对读到/听到的内容的复述（最弱）
_CLAIM_CONF_CAP = {CLAIM_SOURCE: 0.62, CLAIM_USER: 0.75, CLAIM_ECHO: 0.55}

_FACT_CONF = {"rule": 0.5, "llm": 0.55}   # 边权重基准（低于 deep=0.55 既有值持平）

# 已知实体复用排除（与 digestion._NOISE_PREFIX 同口径：脚手架/枢纽/流水号
# 不作为可复用实体）
_NOISE_PREFIX = ("PTCG", "时点_", "话语_", "回答记录", "搜索记录_",
                 "文件操作记录", "Activity_", "user_expression",
                 "能力_", "反思_", "情境:", "状态:", "思考_", "eye_",
                 "行动_", "CI_", "Steam_game", "对话_", "记忆_",
                 "UnknownEntity_", "UnknownBlock_", "UnknownPlayer_",
                 "UnknownObject_", "UnknownConcept_", "UnknownBlock")

# ── 实体形态启发 ─────────────────────────────────────────────────
_ORG_SUFFIX_RE = re.compile(
    r"(公司|集团|控股|大学|学院|研究所|实验室|科技|网络|传媒|工作室|银行|"
    r"基金|医院|协会|Agency|Institute|Laborator(?:y|ies)|Corp(?:oration)?|"
    r"Inc(?:orporated)?|Ltd|LLC|GmbH|University|Labs?|Co\.,? Ltd)$")
# 拉丁人名形态：2-3 个首字母大写词（Jensen Huang / Sam Altman）
_LATIN_PERSON_RE = re.compile(r"\b([A-Z][a-z]{1,11}) ([A-Z][a-z]{1,11})"
                              r"(?: ([A-Z][a-z]{1,11}))?\b")
# 人名截断停字（"奥尔特曼被妹妹指控"→在 被 处截断；"黄仁勋好像辞职"→
# 在 好像 处截断）
_PERSON_CUT_RE = re.compile(
    r"[的被将已和与就说称指出要向从把对在：:，。！？；、！]|好像|疑似|据称|"
    r"可能|或许|传闻|传出|正式|刚刚|已经|即将")
_PURE_CJK_RE = re.compile(r"^[一-鿿]{2,4}$")

# 实体候选的字面卫生：含停字/动词的一律不是实体。
# 注意：'为' 不进单字表——华为/百度为 等品牌名合法；函数词用法由下面的
# 整词表拦（成为/因为/作为…）。
_ENTITY_BAD_RE = re.compile(
    r"[的了是在被将已把对或及就就说称表示指出认宣通报需要要以有没"
    r"今天明天昨天：:，。！？；、！\"'“”«»《》【】\[\]{}]")
# 注：能/可/会/通/出/报 不进单字表——智能/能源/可乐/大会/通用/出版/日报
# 都是高频合法实体名成分；它们的函数词用法由整词表拦。
_ENTITY_BAD_FUNCWORDS_RE = re.compile(
    r"因为|成为|作为|认为|行为|为了|称为|变为|分为|定为|算为|成了|"
    r"可能|能够|能不能")
# 新闻叙述高频副词/衔接词——出现在候选名里=抓到句段了（"英伟达随后"）
_ENTITY_BAD_WORDS_RE = re.compile(
    r"随后|今日|昨日|今天|昨天|当天|上午|下午|晚上|刚刚|同时|此外|另外|"
    r"其中|以及|并且|但是|然后|接着|据悉|报道|消息|目前|此前|近日|马上|"
    r"再次|已经|即将|竟然|依然|仍然")


def _looks_entity(name: str) -> bool:
    """字面卫生闸：长度、停字、叙述副词、纯数字、流水号。
    例外：单个全角冒号放行（作品名自带："黑神话：悟空"）。"""
    s = str(name or "").strip()
    if not (2 <= len(s) <= 30) or s.isdigit():
        return False
    probe = s.replace("：", "") if s.count("：") == 1 else s
    if _ENTITY_BAD_RE.search(probe):
        return False
    if _ENTITY_BAD_FUNCWORDS_RE.search(probe):
        return False
    if _ENTITY_BAD_WORDS_RE.search(probe):
        return False
    if s.lower() in ("the", "and", "for", "with", "new"):
        return False
    return True


def guess_entity_type(name: str) -> str:
    """确定性类型启发（M1 实体类别；LLM 类型优先于此）。"""
    s = str(name or "").strip()
    if _ORG_SUFFIX_RE.search(s):
        return "组织"
    if _PURE_CJK_RE.match(s) and s.endswith(("先生", "女士", "博士", "教授")):
        return "人物"
    if re.match(r"^[A-Z][A-Za-z.\-]*( [A-Z][A-Za-z.\-]*){1,2}$", s):
        return "人物"          # 拉丁全名（首字母大写 2-3 词）
    if re.search(r"(RTX|GPU|显卡|芯片|处理器|手机|笔记本|机器人|显卡|"
                 r"GPU|CPU|引擎|平台|系统|模型|App|API|OS)$", s):
        return "产品"
    return "概念"


# ── 已知实体子串复用（M1.3：优先复用已有节点）────────────────────
def known_entities_in(kg, text: str, max_n: int = 8) -> list:
    """正文命中的**已有**语义概念（按节点长度降序=更具体优先）。
    与 digestion._entities_in 同思路，但排除内容脚手架（本体/标签/时间桶
    出现在文中不是实体）。"""
    t = str(text or "")
    if len(t) < 6:
        return []
    ents = []
    try:
        with kg._lock:
            for nid, n in kg.nodes.items():
                i = str(nid)
                if (n.graph_space != "semantic" or len(i) < 2
                        or len(i) > 24 or i.startswith(_NOISE_PREFIX)
                        or ":" in i or is_content_scaffold(n)):
                    continue
                if i in t:
                    ents.append(i)
    except Exception:                          # noqa: BLE001
        return []
    ents.sort(key=len, reverse=True)          # 长名优先（更具体）
    out, lower_kept = [], set()
    for e in ents:                            # 去掉被长名包含的短名
        if any(e in k for k in lower_kept):
            continue
        lower_kept.add(e)
        out.append(e)
        if len(out) >= max_n:
            break
    return out


# ── 确定性事实模式（高精度；每条命中都要求两端过实体卫生闸）────────
# 注：事实类模式跑在**去括号文本**上（"英伟达（NVIDIA）发布X"若不去掉
# 括号，X 无法贴住动词）；别名模式跑原文。
_TITLE_PERSON_RE = re.compile(
    r"([一-鿿A-Za-z0-9·&.\-]{2,18}?)(?:的|\s)?"
    r"(?:CEO|CTO|COO|CFO|首席执行官|首席执行(?:官)?|首席(?:科学|技术)官|"
    r"董事长|总裁|总经理|副总裁|创始人|创办人|老板|负责人)(?:\s)?"
    r"([一-鿿]{2,4}|[A-Za-z][A-Za-z.\-]*(?: [A-Z][A-Za-z.\-]*){0,2})")
_PERSON_TITLE_RE = re.compile(
    r"([一-鿿]{2,4}|[A-Za-z][A-Za-z.\-]*(?: [A-Z][A-Za-z.\-]*){0,2})"
    r"(?:曾)?(?:是|为|系)(?:\s)?"
    r"([一-鿿A-Za-z0-9·&.\-]{2,18})(?:的|\s)"
    r"(?:CEO|董事长|总裁|创始人|首席执行官)")
_EVENT_RE = re.compile(
    r"([一-鿿A-Za-z0-9·&.\- ]{2,18}?)(?:的|\s)?"
    r"(辞职|卸任|离职|宣布退休|退休|申请上市|提交上市申请|正式上市|"
    r"破产|倒闭|被收购|被并购)")
# 英文事件/事实（HN 标题为主源）
_EN_EVENT_RE = re.compile(
    r"\b([A-Z][A-Za-z.]+(?: [A-Z][A-Za-z.]+){0,2})\s+"
    r"(resigns|steps down|retires|files for bankruptcy|files for IPO|"
    r"goes public|shuts down)\b")
_EN_EVENT_VERB_CN = {"resigns": "辞职", "steps down": "辞职",
                     "retires": "退休", "files for bankruptcy": "破产",
                     "files for IPO": "申请上市", "goes public": "上市",
                     "shuts down": "倒闭"}
_EN_ACQ_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9.\-]*(?: [A-Z][A-Za-z0-9.\-]*){0,3})\s+"
    r"(?:acquires|to acquire|buys)\s+"
    r"([A-Z][A-Za-z0-9.\-]*(?: [A-Z][A-Za-z0-9.\-]*){0,3})\b", re.I)
_RELEASE_RE = re.compile(
    r"([一-鿿A-Za-z0-9·&.\-]{2,18})(?:的)?"
    r"(发布|推出|上线|发售|开源)(?![会日])(?:了)?(?:全新|新款|新一代|新)?"
    r"([一-鿿A-Za-z0-9·&.\- ：]{2,24}?)(?=的|，|。|！|？|；|;|$)")
# 注：Y 类含 ：——作品名自带冒号（"黑神话：悟空"）；句内冒号引出的叙述
# 由实体卫生闸兜底（"消息：今天…"含停字/副词被拒）。
_ACQ_RE = re.compile(
    r"([一-鿿A-Za-z0-9·&.\-]{2,18})(?:被)([一-鿿A-Za-z0-9·&.\-]{2,18})"
    r"(收购|并购)")
_ACQ2_RE = re.compile(
    r"([一-鿿A-Za-z0-9·&.\-]{2,18})(收购|并购|买下)(?:了)?"
    r"([一-鿿A-Za-z0-9·&.\- ]{2,24}?)(?=的|，|。|！|？|；|：|;|$)")
_COOP_RE = re.compile(
    r"([一-鿿A-Za-z0-9·&.\-]{2,18})(?:与|和|同|携手)"
    r"([一-鿿A-Za-z0-9·&.\-]{2,18}?)(?:达成)?(?:战略合作|正式合作|合作|联合)")
# 括号同位别名："英伟达（NVIDIA）" / "黄仁勋 (Jensen Huang)"
_ALIAS_PAREN_RE = re.compile(
    r"([一-鿿A-Za-z0-9·&.\- ]{2,20})[（(]([一-鿿A-Za-z0-9·&.\- ]{2,20})[）)]")
_ALIAS_INNER_BAD = re.compile(
    r"[的了是在被将已就说称表示指出认为宣布通报指控驳回发布收购辞职上市]"
    r"|案件|消息|报道|新闻")


def _clean_person(s: str) -> str:
    """人名截断：停字/尾动词处切断；纯 CJK 超 4 字=抓多了，拒绝。"""
    s = str(s or "").strip()
    m = _PERSON_CUT_RE.search(s)
    if m:
        s = s[:m.start()].strip()
    # 贪婪捕获的尾部动词修剪（"黄仁勋宣"→黄仁勋；"黄仁勋辞"→黄仁勋）
    _trail = ("宣布", "表示", "指出", "辞职", "退休", "离职", "离任",
              "出席", "发表", "接受", "会见", "回应", "否认", "澄清",
              "透露", "抵达", "称", "说", "谈", "访", "已", "将", "曾",
              "辞", "卸", "退", "离", "卒", "逝", "亡")
    changed = True
    while changed and s:
        changed = False
        for tp in _trail:
            if s.endswith(tp) and len(s) > len(tp):
                s = s[:-len(tp)].strip()
                changed = True
                break
    if not s:
        return ""
    if re.fullmatch(r"[一-鿿]+", s) and len(s) > 4:
        return ""
    return s


_TITLE_STRIP_RE = re.compile(
    r"(CEO|CTO|COO|CFO|首席执行官|首席执行|首席(?:科学|技术)官|董事长|"
    r"总裁|总经理|副总裁|创始人|创办人)")


def _split_title_subject(subj: str):
    """事件主体剥头衔："英伟达CEO黄仁勋宣布"→(英伟达, 黄仁勋宣布)。
    注意 re.split 带捕获组会把分隔符留在结果里——先滤掉本身就是头衔词
    的段（"CEO Jensen Huang"→(无org, Jensen Huang)，org 由前文再找）。"""
    parts = [p.strip() for p in _TITLE_STRIP_RE.split(subj) if p.strip()]
    parts = [p for p in parts if not _TITLE_STRIP_RE.fullmatch(p)]
    if len(parts) < 2:
        return "", (parts[0] if parts else subj)
    return parts[0], parts[-1]


def _clean_obj(s: str) -> str:
    """宾语截断：去尾随 的/了 与叙述尾词，停字已由 lookahead 保证。"""
    s = str(s or "").strip(" ，。：:、-")
    s = re.sub(r"[的了]+$", "", s).strip()
    for tail in ("完成", "成功", "正式", "顺利", "今日", "今天"):
        if s.endswith(tail) and len(s) > len(tail):
            s = s[:-len(tail)].strip()
            break
    return s


_ADVERB_TAIL_RE = re.compile(
    r"(随后|今天|昨日|当天|正式|刚刚|已经|同时|其次|此外|此前|近日|当晚|"
    r"稍后|日前|宣布|表示|证实|确认|声称|披露|周二|周三|周四|周五|周六|"
    r"周日|周一)$")
# 泛指主体——"公司发布X"的主语没有信息量，拒绝落图（防噪声实体）
_GENERIC_NAMES = frozenset({
    "公司", "本公司", "该公司", "官方", "厂商", "双方", "自家", "外界",
    "大家", "网友", "该产品", "新品", "产品",
})


def _trim_adverb_tail(s: str) -> str:
    """主体尾部叙述副词修剪（"英伟达随后"→英伟达）。"""
    s = str(s or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _ADVERB_TAIL_RE.sub("", s).strip()
    return s


def _subject_ok(s: str) -> bool:
    """事实主体闸：过卫生闸且非泛指（'公司发布X'不入图）。"""
    s = _trim_adverb_tail(str(s or "").strip())
    return bool(s) and s not in _GENERIC_NAMES and _looks_entity(s)


def _org_ok(kg, org: str) -> bool:
    """组织侧校验：过卫生闸即放行（品牌名无后缀也合法——英伟达/华为）；
    句段已由 _looks_entity 的停字/副词表拦下。"""
    org = str(org or "").strip()
    return _looks_entity(org) and org not in HUB_ENTITY_NAMES


def extract_facts_grow(kg, text: str):
    """确定性模式抽取 → {"facts": [{s,rel,o,excerpt,method}],
    "events": [{subject,verb,object}], "aliases": [(a,b)]}。
    零 LLM；每条只表达原文明确陈述。"""
    t = str(text or "").replace("\n", " ").strip()
    facts, events, aliases = [], [], []
    if len(t) < 6:
        return {"facts": facts, "events": events, "aliases": aliases}
    # 事实模式用去括号文本（括号同位别名会隔断主语与动词）；别名用原文
    t_bare = _ALIAS_PAREN_RE.sub(lambda m: m.group(1), t)

    def _quote(a, b):
        return t[max(0, a - 10):min(len(t), b + 20)].strip()

    # 1) 头衔同位：{org}CEO{person} / {person}是{org}的CEO
    for m in _TITLE_PERSON_RE.finditer(t_bare):
        org = _trim_adverb_tail(m.group(1).strip())
        person = _clean_person(m.group(2))
        if (_org_ok(kg, org) and _looks_entity(person)
                and person not in HUB_ENTITY_NAMES):
            facts.append({"s": person, "rel": "任职于", "o": org,
                          "excerpt": _quote(m.start(), m.end()),
                          "method": "rule", "role":
                              "头衔任职", "person_type": "人物"})
    for m in _PERSON_TITLE_RE.finditer(t_bare):
        person, org = _clean_person(m.group(1)), m.group(2).strip()
        if (_org_ok(kg, org) and _looks_entity(person)
                and person not in HUB_ENTITY_NAMES):
            facts.append({"s": person, "rel": "任职于", "o": org,
                          "excerpt": _quote(m.start(), m.end()),
                          "method": "rule", "person_type": "人物"})

    # 2) 事件动词：{person}(的{org})?辞职/上市/破产…
    #    （M1 事件化：事件语义全部归事件节点——actor/object/时间/来源/
    #     置信在事件节点属性上；不再落 人-[动词]->组织 的伪关系边）
    _EV_VERB_BAD = ("辞职", "退休", "上市", "破产", "倒闭", "离职",
                    "卸任", "声明", "消息", "传闻", "报道")
    for m in _EVENT_RE.finditer(t_bare):
        subj, verb = m.group(1).strip(), m.group(2)
        # 代词/虚词主体拒绝（"他宣布辞职"——宣布已被停字截断，这里兜底）
        if subj in ("他", "她", "它", "我们", "他们", "公司", "本人"):
            continue
        org = ""
        # "英伟达CEO黄仁勋宣布辞职"：主体捕获吞了头衔——剥头衔重组
        if _TITLE_STRIP_RE.search(subj):
            _o, subj = _split_title_subject(subj)
            if _org_ok(kg, _o):
                org = _o
        if "的" in subj:
            left, _, right = subj.rpartition("的")
            if _org_ok(kg, left.strip()):
                org = left.strip()
            subj = right.strip()
        subj = _clean_person(_trim_adverb_tail(subj))
        if not _looks_entity(subj) \
                or any(b in subj for b in _EV_VERB_BAD):
            continue
        events.append({"subject": subj, "verb": verb, "object": org or None,
                       "excerpt": _quote(m.start(), m.end()),
                       "person_type": "人物"})
        # （M1）事件动词不再落人物-组织事实边——事件节点承载全部语义。
        # 唯一例外：被收购——收购方的 持续关系 由 _ACQ_RE 的 收购 边表达。

    # 2b) 英文事件（HN 标题："Jensen Huang resigns"）
    for m in _EN_EVENT_RE.finditer(t):
        subj = m.group(1).strip()
        verb_en = str(m.group(2) or "").strip().lower()
        verb = _EN_EVENT_VERB_CN.get(verb_en, "")
        if not (verb and _looks_entity(subj)):
            continue
        org = ""
        # 主体吞头衔（"NVIDIA CEO Jensen Huang resigns" 从 CEO 处起配）——
        # 剥头衔重组，组织进事件 object（M1：不落动词事实边）
        if _TITLE_STRIP_RE.search(subj):
            _o, subj = _split_title_subject(subj)
            if _org_ok(kg, _o):
                org = _o
        # "resigns as NVIDIA CEO" 同样带出组织；org 仍空时从主体前文找
        # （"NVIDIA CEO Jensen Huang resigns" 的 org 在主体之前）
        mo = re.search(r"as ([A-Z][A-Za-z0-9.\- ]{2,24}?)\s*"
                       r"(?:CEO|CTO|COO|CFO|president|chairman)\b", t[m.end():],
                       re.I)
        if mo and _looks_entity(mo.group(1).strip()):
            org = mo.group(1).strip()
        if not org:
            mo2 = re.search(
                r"([A-Z][A-Za-z0-9.\-]{2,20}(?: [A-Z][A-Za-z0-9.\-]{2,20})?)"
                r"\s+(?:CEO|CTO|COO|CFO|president|chairman)\s+[A-Z]", t)
            if mo2 and _looks_entity(mo2.group(1).strip()):
                org = mo2.group(1).strip()
        events.append({"subject": subj, "verb": verb,
                       "object": org or None,
                       "excerpt": _quote(m.start(), m.end()),
                       "person_type": "人物"})
    for m in _EN_ACQ_RE.finditer(t):
        a, b = m.group(1).strip(), m.group(2).strip()
        if _subject_ok(a) and _looks_entity(b) \
                and a not in HUB_ENTITY_NAMES and b not in HUB_ENTITY_NAMES:
            facts.append({"s": a, "rel": "收购", "o": b,
                          "excerpt": _quote(m.start(), m.end()),
                          "method": "rule"})

    # 3) 发布：{org}发布{Y}（"发布会/发布日"由 (?![会日]) 排除）
    for m in _RELEASE_RE.finditer(t_bare):
        x = _trim_adverb_tail(m.group(1).strip())
        y = _clean_obj(m.group(3))
        if _subject_ok(x) and _looks_entity(y) \
                and x not in HUB_ENTITY_NAMES and y not in HUB_ENTITY_NAMES:
            facts.append({"s": x, "rel": "发布", "o": y,
                          "excerpt": _quote(m.start(), m.end()),
                          "method": "rule"})

    # 4) 收购（主动/被动）
    for m in _ACQ_RE.finditer(t_bare):
        a, b = _trim_adverb_tail(m.group(1).strip()), \
            _trim_adverb_tail(m.group(2).strip())
        if _looks_entity(a) and _subject_ok(b):
            facts.append({"s": b, "rel": "收购", "o": a,
                          "excerpt": _quote(m.start(), m.end()),
                          "method": "rule"})
    for m in _ACQ2_RE.finditer(t_bare):
        a = _trim_adverb_tail(m.group(1).strip())
        b = _clean_obj(m.group(3))
        if _subject_ok(a) and _looks_entity(b) \
                and a not in HUB_ENTITY_NAMES:
            facts.append({"s": a, "rel": "收购", "o": b,
                          "excerpt": _quote(m.start(), m.end()),
                          "method": "rule"})

    # 5) 合作
    for m in _COOP_RE.finditer(t_bare):
        a = _trim_adverb_tail(m.group(1).strip())
        b = _trim_adverb_tail(m.group(2).strip())
        if _subject_ok(a) and _subject_ok(b) \
                and a not in HUB_ENTITY_NAMES and b not in HUB_ENTITY_NAMES:
            facts.append({"s": a, "rel": "合作", "o": b,
                          "excerpt": _quote(m.start(), m.end()),
                          "method": "rule"})

    # 6) 括号同位别名（X（Y））
    for m in _ALIAS_PAREN_RE.finditer(t):
        a, b = m.group(1).strip(), m.group(2).strip()
        if not (_looks_entity(a) and _looks_entity(b)):
            continue
        if _ALIAS_INNER_BAD.search(a) or _ALIAS_INNER_BAD.search(b):
            continue
        # 至少一侧能对上图上节点，或两侧呈 中↔拉 互译形态
        known = (kg.get_node(a) is not None) or (kg.get_node(b) is not None)
        cross = bool(re.search(r"[一-鿿]", a)) != bool(re.search(r"[一-鿿]", b))
        if known or cross:
            aliases.append((a, b))

    return {"facts": facts, "events": events, "aliases": aliases}


# ── LLM 深度抽取（可选；fail-open）────────────────────────────────
_GROW_SYSTEM = (
    "你是知识抽取器。从外部材料（新闻标题/摘要/网页正文，非用户自述）里抽取"
    "实体、事实关系、事件、别名。只输出严格 JSON，不要解释。规则：\n"
    "1. entities：具体命名物。每项 {\"id\":名称,\"type\":类型}，type∈"
    "人物|组织|产品|技术|概念|地点。不要抽象情绪词、不要日常物品。\n"
    "2. facts：材料**明确陈述**的关系。每项 {\"s\",\"rel\",\"o\","
    "\"excerpt\":≤40字原文}。rel 优先选：是|属于|包含|具有|位于|拥有|使用|"
    "任职于|担任|创办|收购|发布|辞职|合作|竞争|导致|影响|类型；词表表达不了"
    "的具体谓词可用原文谓词（≤6字）。\n"
    "3. events：材料陈述的事件（辞职/发布/收购/上市/破产/事故…）。每项 "
    "{\"subject\",\"verb\",\"object\":可空,\"date\":原文日期或空}。\n"
    "4. aliases：材料表明同一实体的不同写法/译名。每项 {\"a\",\"b\"}。"
    "不确定就输出空数组。\n"
    "5. 这些全部是来源声称，不是已核实事实——不要自行判断真伪。\n"
    "6. 没有就给空数组；宁缺毋滥，禁止编造。"
    "schema: {\"entities\":[],\"facts\":[],\"events\":[],\"aliases\":[]}"
)


def llm_extract(llm, text: str) -> dict:
    """LLM 抽取；失败/超时/解析不出 → 全空（fail-open，绝不半成品）。
    兼容两种后端：langchain chat 模型（prompt|llm 链）与 create_backend
    风格（.invoke(消息列表)→str，graph_expansion 离线管线同款）。"""
    empty = {"entities": [], "facts": [], "events": [], "aliases": []}
    if llm is None or not (text or "").strip():
        return empty
    user = str(text)[:700]
    chain = None
    try:
        from langchain_core.prompts import ChatPromptTemplate
        prompt = ChatPromptTemplate.from_messages([
            ("system", _GROW_SYSTEM),
            ("human", "{{x}}")], template_format="mustache")
        chain = prompt | llm                   # 非 langchain 后端在此抛
    except Exception:                          # noqa: BLE001
        chain = None                           # 离线/非 langchain 后端
    try:
        if chain is not None:
            resp = chain.invoke({"x": user})
        else:                                  # create_backend 风格
            resp = llm.invoke([{"role": "system", "content": _GROW_SYSTEM},
                               {"role": "user", "content": user}])
        txt = str(getattr(resp, "content", None) or
                  (resp if isinstance(resp, str) else ""))
        m = re.search(r"\{.*\}", txt, re.S)
        if not m:
            return empty
        d = json.loads(m.group(0))
        out = {}
        for k in ("entities", "facts", "events", "aliases"):
            v = d.get(k)
            out[k] = v if isinstance(v, list) else []
        return out
    except Exception:                          # noqa: BLE001
        logger.debug("[Grow] LLM 抽取失败（跳过深度档）", exc_info=True)
        return empty


# ── 别名归并（M3：跨语言/跨写法汇合）──────────────────────────────
def _norm_alias(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "").strip().casefold())


def _attach_alias(kg, canonical_id: str, alias: str) -> bool:
    """把 alias 记到 canonical 节点的 aliases 表（fuzzy_match 永久可解析）。"""
    n = kg.nodes.get(canonical_id)
    if n is None:
        return False
    ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
    als = [str(x) for x in (ea.get("aliases") or [])]
    if alias in als or alias == canonical_id:
        return False
    als.append(alias)
    ea["aliases"] = als[:12]
    n.extra_attrs = ea
    n.touch()
    return True


def apply_aliases(kg, pairs, fuzzy_match=None):
    """别名对落图：已有节点侧为 canonical（aliases 表+别名边）；
    双方都不存在时不建节点（别名不是实体）。
    返回 {"bridged": n, "recorded": n}。"""
    bridged = recorded = 0
    for a, b in (pairs or [])[:6]:
        a, b = str(a or "").strip(), str(b or "").strip()
        if not (_looks_entity(a) and _looks_entity(b)) or a == b:
            continue
        na, nb = kg.get_node(a), kg.get_node(b)
        if na is not None and nb is not None:
            # 双节点并存：互挂 aliases + 别名边（不删节点——历史保留）
            r1 = _attach_alias(kg, a, b)
            r2 = _attach_alias(kg, b, a)
            if (r1 or r2) and kg.get_edge(a, b, "别名") is None:
                kg.add_edge(Edge(src=a, dst=b, relation="别名", weight=0.9,
                                 extra_attrs={"method": "grow_alias"}))
            if r1 or r2:
                bridged += 1
            continue
        if na is not None:
            recorded += bool(_attach_alias(kg, a, b))
            continue
        if nb is not None:
            recorded += bool(_attach_alias(kg, b, a))
            continue
        # 双新：不建节点（别名不是实体）。跨语言译名对（中↔拉）存入
        # pending 小账——等任一侧日后真正入图时由 resolve 命中再挂。
        # （随进程重启丢失可接受：别名会在下次文本共现时再次被提出。）
        cn = a if re.search(r"[一-鿿]", a) else b
        lat = b if cn == a else a
        if len(_PENDING_ALIASES) < 200 and _looks_entity(cn) \
                and _looks_entity(lat):
            nk = _norm_alias(lat)
            if nk not in _PENDING_ALIASES:
                _PENDING_ALIASES[nk] = cn
                recorded += 1
    return {"bridged": bridged, "recorded": recorded}


_PENDING_ALIASES = {}        # norm(alias) → 待挂 canonical（双新时暂存）


# ── 实体身份桥接（M2：显式别名证据，绝不字符串相似猜测）────────────
def candidate_alias_pairs(kg, max_pairs=16):
    """同实体的候选名对（跨语言形态 + 共享信号 + 尚未互挂别名）。

    共享信号：①共享语义邻居（经倒排索引枚举，防 O(N²)）；②参与同一
    动作的事件（"黄仁勋辞职"与"Jensen Huang resigns"——事件未归并时
    没有共享邻居，动作签名相同即候选）。按信号强度降序返回前 max_pairs
    对（强度 = 2×共享语义邻居数 + 动作签名重叠数 + 共享经历数）。
    只生成候选，身份判定交给 LLM（llm_bridge_aliases）或人工——
    本函数绝不自行合并。"""
    def shape(x):
        import re as _r
        return (bool(_r.search(r"[A-Za-z]{3,}", x)),
                bool(_r.search(r"[一-鿿]", x)))

    def _is_cand(nid, n):
        return (n is not None and n.graph_space == "semantic"
                and nid not in HUB_ENTITY_NAMES
                and not str(nid).startswith(_NOISE_PREFIX)
                and (n.extra_attrs or {}).get("type") != "world_event")

    def aliased(a, b):
        na = kg.nodes.get(a)
        if na and b in (na.extra_attrs or {}).get("aliases", []):
            return True
        return kg.get_edge(a, b, "别名") is not None

    def _shape_ok(a, b):
        sa, sb = shape(a), shape(b)
        return ((sa[0] and sb[1] and not sa[1]) or
                (sb[0] and sa[1] and not sb[1]))

    scores = {}      # (a,b) → [score, 信号样本]

    def _add(a, b, pts, sig):
        key = (min(a, b), max(a, b))
        rec = scores.setdefault(key, [0, sig])
        rec[0] += pts
        if sig.startswith("动作:"):
            rec[0] += 3          # 同动作事件签名是强同体证据，排最前

    # ① 倒排：共享**语义**邻居 → 配对（×2 分；枢纽截断防 O(N²)）。
    #    纯经历共现不算信号——同一篇晨报提到的任何两个词都会共享它，
    #    在全图尺度是噪声源（Minecraft↔看看 类）。
    by_nbr = {}
    for nid, n in kg.nodes.items():
        if not _is_cand(nid, n):
            continue
        for e in kg.get_out_edges(str(nid)) + kg.get_in_edges(str(nid)):
            other = e.dst if e.src == str(nid) else e.src
            om = kg.nodes.get(other)
            if om is not None and om.graph_space == "semantic" \
                    and (om.extra_attrs or {}).get("type") != "world_event":
                by_nbr.setdefault(other, set()).add(str(nid))
    for nbr, members in by_nbr.items():
        ms = sorted(members)
        cap = ms[:24] if len(ms) > 24 else ms
        for i in range(len(cap)):
            for j in range(i + 1, len(cap)):
                a, b = cap[i], cap[j]
                if not _shape_ok(a, b) or aliased(a, b):
                    continue
                _add(a, b, 2, str(nbr)[:16])
    # ② 事件动作签名：同动作事件的**全部关联实体**（actor/object/邻接）
    #    配对——"黄仁勋辞职"与"Jensen Huang resigns"未归并时，人名经
    #    actor、公司名经 object 各自配对。
    by_action = {}
    for nid, n in kg.nodes.items():
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        if (ea.get("type") == "world_event"
                and (ea.get("actor") or ea.get("subject"))):
            act = str(ea.get("action") or ea.get("verb") or "")
            members = {str(ea.get("actor") or ea.get("subject")),
                       str(ea.get("object") or "")}
            for e in kg.get_out_edges(str(nid)) + kg.get_in_edges(str(nid)):
                members.add(e.dst if e.src == str(nid) else e.src)
            members.discard("")
            by_action.setdefault(act, set()).update(members)
    for act, members in by_action.items():
        ms = sorted(members)
        for i in range(len(ms)):
            for j in range(i + 1, len(ms)):
                a, b = ms[i], ms[j]
                if not _is_cand(a, kg.nodes.get(a)) \
                        or not _is_cand(b, kg.nodes.get(b)):
                    continue
                if not _shape_ok(a, b) or aliased(a, b):
                    continue
                _add(a, b, 2, "动作:%s" % act[:10])
    cands = sorted(scores.items(), key=lambda kv: -kv[1][0])
    out = []
    for (a, b), (score, sig) in cands:
        out.append((a, b, [sig]))
        if len(out) >= max_pairs:
            break
    return out


_BRIDGE_SYSTEM = (
    "你是实体身份判定器。给你若干实体对（含各自图内邻居与证据摘句）。"
    "判断每对是否指**同一实体**（同一人物/组织/产品的不同写法、译名）。"
    "规则：只有证据明确支持才判 same=true（同名职位/同事件无关人物都算"
    "否）；宁可判否，绝不猜测。"
    '只输出严格 JSON：{"pairs":[{"i":0,"same":true,'
    '"canonical":"两者中更常用的名字","reason":"≤20字"}]}'
)


def llm_bridge_aliases(kg, llm, max_pairs=16, stats=None, rounds=3):
    """候选名对 → LLM 身份判定 → 确认同体才互挂别名（M2）。

    迭代至多 rounds 轮：第一轮桥人名后，事件结构会让组织对（英伟达↔
    NVIDIA）浮出为新一轮候选。每轮一个 LLM 调用。
    返回 {"pairs": n, "bridged": n}。失败/无 LLM → 零操作。"""
    total_pairs = total_bridged = 0
    for _r in range(max(1, rounds)):
        if llm is None:
            break
        cands = candidate_alias_pairs(kg, max_pairs)
        if not cands:
            break
        lines = ["%d. %s <=> %s（共同信号: %s）"
                 % (i, a, b, "、".join(shared))
                 for i, (a, b, shared) in enumerate(cands)]
        bridged = 0
        try:
            user = "\n".join(lines)
            try:
                from langchain_core.prompts import ChatPromptTemplate
                prompt = ChatPromptTemplate.from_messages(
                    [("system", _BRIDGE_SYSTEM), ("human", "{{x}}")],
                    template_format="mustache")
                try:
                    resp = (prompt | llm).invoke({"x": user})
                except TypeError:
                    resp = llm.invoke([{"role": "system",
                                        "content": _BRIDGE_SYSTEM},
                                       {"role": "user", "content": user}])
            except Exception:              # noqa: BLE001
                resp = llm.invoke([{"role": "system",
                                    "content": _BRIDGE_SYSTEM},
                                   {"role": "user", "content": user}])
            txt = str(getattr(resp, "content", None) or
                      (resp if isinstance(resp, str) else ""))
            m = re.search(r"\{.*\}", txt, re.S)
            if not m:
                break
            d = json.loads(m.group(0))
            for p in d.get("pairs") or []:
                try:
                    idx = int(p.get("i"))
                    same = bool(p.get("same"))
                except (TypeError, ValueError):
                    continue
                if not same or not (0 <= idx < len(cands)):
                    continue
                a, b, _shared = cands[idx]
                ar = apply_aliases(kg, [(a, b)])
                bridged += ar["bridged"] + ar["recorded"]
                if stats is not None:
                    stats.setdefault("alias_reasons", []).append(
                        "%s<=>%s: %s" % (a, b, str(p.get("reason") or "")[:24]))
        except Exception:                  # noqa: BLE001
            logger.debug("[Grow] 别名桥接失败（零操作）", exc_info=True)
            break
        total_pairs += len(cands)
        total_bridged += bridged
        if bridged == 0:
            break                          # LLM 判否 → 不再迭代
    return {"pairs": total_pairs, "bridged": total_bridged}


def merge_duplicate_events(kg):
    """事件归并（M2）：别名感知键 (canon_actor, action, canon_object) 相同
    的事件节点 → 最早者为代表，其余标记 same_event_as + 同一 双向边；
    sources/urls 并入代表（证据保留、节点不删）。不同时间（date 冲突）
    不合并。返回 {"groups": n, "merged": n}。"""
    groups = {}
    for nid, n in list(kg.nodes.items()):
        if str(nid).startswith("事件_"):
            ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
            actor = _canon_entity_id(kg, str(ea.get("actor")
                                             or ea.get("subject") or ""))
            action = str(ea.get("action") or ea.get("verb") or "")
            obj = str(ea.get("object") or "")
            obj = _canon_entity_id(kg, obj) if obj and \
                kg.get_node(obj) else ""
            key = (actor, action, obj)
            if key[0] and key[1]:
                groups.setdefault(key, []).append(str(nid))
    merged = 0
    for key, ids in groups.items():
        if len(ids) < 2:
            continue
        ids.sort(key=lambda x: str(kg.nodes[x].created or ""))
        primary = ids[0]
        pe = kg.nodes[primary]
        pea = pe.extra_attrs if isinstance(pe.extra_attrs, dict) else {}
        for dup_id in ids[1:]:
            de = kg.nodes.get(dup_id)
            if de is None:
                continue
            dea = de.extra_attrs if isinstance(de.extra_attrs, dict) else {}
            # 不同时间发生的相似事件不合并（M2.7）
            d1, d2 = str(pea.get("date") or ""), str(dea.get("date") or "")
            if d1 and d2 and d1[:7] != d2[:7]:
                continue
            for k in ("sources", "urls"):
                both = set(pea.get(k) or []) | set(dea.get(k) or [])
                pea[k] = sorted(both)
            dea["same_event_as"] = primary
            dea["merged"] = True
            de.extra_attrs = dea
            if kg.get_edge(dup_id, primary, "同一") is None:
                kg.add_edge(Edge(src=dup_id, dst=primary, relation="同一",
                                 weight=0.9,
                                 extra_attrs={"method": "grow_event_merge"}))
            merged += 1
        pe.extra_attrs = pea
    return {"groups": len(groups), "merged": merged}


# ── 实体对齐/新建（M1 主入口）────────────────────────────────────
def resolve_or_create(kg, engine, name, ent_type, source, claim,
                      fuzzy_match=None, semantic_match=None,
                      alias_idx=None, created_out=None):
    """别名表 → fuzzy → 语义查重 → 新建（低置信带来源）。
    返回 canonical 节点 id 或 None（名字不合法）。"""
    name = str(name or "").strip()
    if not _looks_entity(name) or name in HUB_ENTITY_NAMES:
        return None
    if alias_idx:
        hit = alias_idx.get(_norm_alias(name))
        if hit and kg.get_node(hit) is not None:
            return hit
    mapped = fuzzy_match(name) if fuzzy_match else None
    if mapped and kg.get_node(mapped) is not None:
        return str(mapped)
    try:
        sm = semantic_match(name) if semantic_match else None
    except Exception:                          # noqa: BLE001
        sm = None
    if sm and str(sm) in kg.nodes and str(sm) != name:
        return str(sm)
    if kg.get_node(name) is not None:
        return name
    node = Node(id=name[:30], weight=0.35, label="declarative-semantic",
                graph_space="semantic", confidence=0.4,
                extra_attrs={"type": ent_type or "概念",
                             "source": str(source or "")[:120],
                             "srcs": [str(source or "grow")[:120]],
                             "first_seen": time.time(),
                             "extraction": "grow",
                             "claim": claim,
                             "verified": False})
    if not kg.add_node(node):
        return None
    if engine is not None:
        try:
            engine.name_to_node[name[:30]] = kg.nodes[name[:30]]
        except Exception:                      # noqa: BLE001
            pass
    if created_out is not None:
        created_out.append(name[:30])
    return name[:30]


def _fact_edge_key(kg, s, rel, o):
    return kg.get_edge(s, o, rel)


# ── 事件动词（M1：事件语义归事件节点，不落"人-[动词]->组织"伪关系边）──
# 这类谓词描述一次性动作，不是持续关系；检索/传播/修正以事件为单元。
EVENT_VERBS = frozenset({
    "辞职", "卸任", "离职", "退休", "宣布退休", "破产", "倒闭",
    "申请上市", "提交上市申请", "正式上市", "上市", "被收购", "被并购",
})
# 持续性关系动词（收 fact 边 + 事件双承载）：收购（并购后存在）、发布、合作


def _canon_entity_id(kg, nid: str) -> str:
    """别名闭包：把 nid 归一到它所属别名组的代表节点（M2）。

    代表取组内确定性最优：度数最高（信息最全）> 创建更早 > 字典序。
    平局也必须收敛（互挂别名时双方对称）——否则事件键永远合不上。
    只走显式 aliases 登记与 别名 边——绝不做字符串相似猜测。"""
    if not nid or kg.get_node(nid) is None:
        return nid or ""

    def _rank(x):
        n = kg.nodes.get(x)
        deg = (len(kg.get_out_edges(x)) + len(kg.get_in_edges(x))) if n else 0
        created = str(getattr(n, "created", "") or "9999")
        return (-deg, created, x)

    seen = {nid}
    frontier = [nid]
    best = nid
    best_rank = _rank(nid)
    while frontier:
        cur = frontier.pop()
        cn = kg.nodes.get(cur)
        if cn is None:
            continue
        nbrs = []
        for al in (cn.extra_attrs or {}).get("aliases") or []:
            if kg.get_node(str(al)) is not None:
                nbrs.append(str(al))
        for e in kg.get_out_edges(cur) + kg.get_in_edges(cur):
            if e.relation != "别名":
                continue
            other = e.dst if e.src == cur else e.src
            if kg.get_node(other) is not None:
                nbrs.append(other)
        for other in nbrs:
            if other in seen:
                continue
            seen.add(other)
            frontier.append(other)
            r = _rank(other)
            if r < best_rank:
                best, best_rank = other, r
    return best


def _write_fact(kg, s_al, o_al, f, exp_id, url, claim, stats, skipped):
    """事实边落图（幂等：同 s-rel-o 只并证据）。冲突交 belief_revision。"""
    rel_in = str(f.get("rel") or "").strip()
    if not rel_in:
        skipped.append("空关系: %s→%s" % (s_al, o_al))
        return
    canon, kind = normalize_verbose(rel_in)
    if kind == "empty":
        skipped.append("关系为空: %s" % rel_in)
        return
    ex = _fact_edge_key(kg, s_al, canon, o_al)
    w = _FACT_CONF.get(f.get("method") or "rule", 0.5)
    cap = _CLAIM_CONF_CAP.get(claim, 0.62)
    if ex is not None:
        xa = ex.extra_attrs if isinstance(ex.extra_attrs, dict) else {}
        ev = set(xa.get("evidence") or []) | {exp_id}
        xa["evidence"] = sorted(ev)
        if xa.get("url") and url and xa["url"] != url:
            xa["multi_source"] = True
        xa["confidence"] = round(min(cap, float(
            xa.get("confidence") or 0.3) + 0.05), 2)
        ex.extra_attrs = xa
        ex.touch()
        stats["facts_merged"] += 1
        return
    attrs = {"fact": True,
             "excerpt": str(f.get("excerpt") or "")[:120],
             "evidence": [exp_id],
             "url": str(url or "")[:160],
             "method": f.get("method") or "rule",
             "claim": claim,             # 来源声称/用户转述——非确定事实
             "confidence": min(w, cap),
             "verified": False}
    if f.get("role"):
        attrs["role"] = str(f["role"])[:20]
    if kind == "fallback":
        # 词表外具体谓词：保原词入图待审计（browse_memory 同款语义保真）
        attrs.update({"relation_raw": rel_in[:24],
                      "relation_status": "unnormalized"})
        ok = kg.add_edge(Edge(src=s_al, dst=o_al, relation=rel_in[:12],
                              weight=min(w, cap),
                              relation_category="semantic_relation",
                              extra_attrs=attrs), keep_relation=True)
    else:
        ok = kg.add_edge(Edge(src=s_al, dst=o_al, relation=canon,
                              weight=min(w, cap),
                              relation_category=category_for(canon),
                              extra_attrs=attrs))
    if ok:
        stats["facts"] += 1
        # 冲突识别（保留证据历史，不静默覆盖——M2/M6F）
        try:
            from belief_revision import detect_and_revise as _dar
            _dar(kg, s_al, canon, o_al, exp_id)
        except Exception:                      # noqa: BLE001
            pass
    else:
        skipped.append("边被拒: %s-[%s]->%s" % (s_al, canon, o_al))


def _write_event(kg, engine, ev, exp_id, url, claim, fuzzy_match,
                 semantic_match, alias_idx, stats, created_ents, skipped,
                 anchor_iso=""):
    """事件候选 → 事件节点（Event/Actor/Action/Object/Time/Evidence/
    Source/Confidence 结构化承载，M1 事件化重构）。

    事件语义归事件节点，不落"人物-[动词]->组织"的伪关系边（辞职不是
    一段持续关系）——检索/传播/修正都以事件为单元：
      actor-[参与]->event（双向，episodic）
      event-[涉及]->object（双向，cognitive；客体存在时）
    幂等：确定性 id（actor 经别名闭包归一 → 跨语言事件自动同节点）。
    """
    subj = str(ev.get("subject") or "").strip()
    verb = str(ev.get("verb") or "").strip()
    if not _looks_entity(subj) or not verb:
        skipped.append("事件不合法: %r %r" % (subj, verb))
        return
    s_al = resolve_or_create(kg, engine, subj,
                             ev.get("person_type") or guess_entity_type(subj),
                             url or exp_id, claim, fuzzy_match,
                             semantic_match, alias_idx, created_ents)
    if not s_al:
        skipped.append("事件主体无法对齐: %s" % subj)
        return
    obj_name = str(ev.get("object") or "").strip()
    obj_al = ""
    if obj_name and obj_name not in ("None", "null") and \
            _looks_entity(obj_name) and obj_name not in HUB_ENTITY_NAMES:
        obj_al = resolve_or_create(
            kg, engine, obj_name, guess_entity_type(obj_name),
            url or exp_id, claim, fuzzy_match, semantic_match,
            alias_idx, created_ents) or ""
    # 别名闭包：canonical actor/object 参与事件 id——同一事件的不同语言
    # 描述收敛到同一节点（M2；无别名桥时维持原状，不猜合并）
    canon_actor = _canon_entity_id(kg, s_al)
    canon_obj = _canon_entity_id(kg, obj_al) if obj_al else ""
    ev_id = ("事件_%s%s" % (canon_actor, verb))[:40] + \
            (("于%s" % canon_obj[:12]) if canon_obj else "")
    ev_id = ev_id.replace(" ", "")
    cap = _CLAIM_CONF_CAP.get(claim, 0.62)
    w = _FACT_CONF.get("rule", 0.5)
    ea_src = {"type": "world_event",
              "action": verb[:12],           # Action
              "actor": canon_actor,          # Actor（canonical id）
              "claim": claim, "verified": False,   # 主张等级（非确定事实）
              "confidence": min(w, cap),     # Confidence
              "sources": [exp_id],           # Evidence（证据经历 id 集）
              "urls": [str(url)[:160]] if url else [],   # Source
              "excerpt": str(ev.get("excerpt") or "")[:100],
              "first_seen": time.time()}
    if ev.get("verb") != verb:
        ea_src["verb"] = verb[:12]
    if canon_obj:
        ea_src["object"] = canon_obj         # Object（canonical id）
    # 时序三分（M2）：event_time=原文明示/相对词解析（basis 标注）；
    # reported_at=阅读时刻；first_seen=系统发现。绝不拿报道时间充当
    # 事件时间——推不出就留空。
    _et = ev.get("event_time_obj") or {}
    if _et.get("date") and _et.get("basis") in ("explicit",
                                                "relative_resolved"):
        ea_src["event_time"] = _et["date"]
        ea_src["event_time_basis"] = _et["basis"]
    elif _et.get("basis") == "vague_relative":
        ea_src["event_time_basis"] = "vague_relative"
    if ev.get("date"):
        ea_src["date"] = str(ev["date"])[:24]   # LLM 提供的原文日期串
    if anchor_iso:
        ea_src["reported_at"] = anchor_iso    # 报道（阅读）时间
    n = kg.get_node(ev_id)
    if n is None:
        n = Node(id=ev_id, weight=0.5, label="declarative-semantic",
                 graph_space="semantic", confidence=min(w, cap),
                 extra_attrs=ea_src)
        if not kg.add_node(n):
            return
        stats["events"] += 1
    else:
        xa = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        srcs = set(xa.get("sources") or []) | {exp_id}
        xa["sources"] = sorted(srcs)
        n.extra_attrs = xa
        n.touch()
        stats["events_merged"] += 1
    if kg.get_edge(canon_actor, ev_id, "参与") is None:
        kg.add_edge(Edge(src=canon_actor, dst=ev_id, relation="参与",
                         weight=0.6, extra_attrs={"claim": claim}))
    # 事件→客体（双向涉及：扩散可从公司侧回到事件再回人物）
    if canon_obj and kg.get_edge(ev_id, canon_obj, "涉及") is None:
        kg.add_edge(Edge(src=ev_id, dst=canon_obj, relation="涉及",
                         weight=0.5, extra_attrs={"claim": claim}))
    # 报道该事件的经历也挂涉及边（扩散从经历侧也能点亮事件——M4）；
    # 事件节点本身只收不发非禁区，但经 参与(cognitive/episodic) 与
    # 涉及(cognitive) 双通道保持可达。
    if kg.get_node(exp_id) is not None and kg.get_edge(exp_id, ev_id,
                                                       "涉及") is None:
        kg.add_edge(Edge(src=exp_id, dst=ev_id, relation="涉及",
                         weight=0.5))


# ── 主入口 ────────────────────────────────────────────────────────
def grow_from_text(kg, engine, exp_id, text, *, urls=(), claim=CLAIM_SOURCE,
                   fuzzy_match=None, semantic_match=None, llm=None,
                   emb_fn=None, max_entities=8, max_facts=6,
                   stamp="grow_ts"):
    """一条经历文本 → 实体/事实/事件 沉淀（幂等）。

    返回 {"entities_created": n, "entities_merged": n, "facts": n,
          "facts_merged": n, "events": n, "aliases": n, "skipped": [...]}。
    零产出时不盖哨兵（抽取器升级后旧经历可重新处理——sediment 同款决策）。
    """
    exp = kg.get_node(exp_id)
    if exp is None:
        return {"error": "no exp node"}
    text = str(text or "").strip()
    stats = {"entities_created": 0, "entities_merged": 0, "facts": 0,
             "facts_merged": 0, "events": 0, "events_merged": 0,
             "aliases": 0, "skipped": []}
    if len(text) < 6:
        return stats
    url = next((str(u) for u in (urls or ()) if u), "")

    # ① 抽取：确定性模式 + 已知实体复用 + 可选 LLM
    det = extract_facts_grow(kg, text)
    known = known_entities_in(kg, text)
    llm_out = llm_extract(llm, text) if llm else {
        "entities": [], "facts": [], "events": [], "aliases": []}

    # ② 别名归并（先于实体对齐——后续 resolve 能命中 aliases/别名索引）
    alias_pairs = list(det["aliases"])
    for pa in llm_out.get("aliases") or []:
        try:
            a, b = str(pa.get("a") or "").strip(), str(pa.get("b") or "").strip()
        except AttributeError:
            a, b = "", ""
        if a and b:
            alias_pairs.append((a, b))
    alias_idx = {}
    for a, b in alias_pairs:
        # 运行内别名索引：任一侧已在图 → 另一侧解析到它
        if kg.get_node(a) is not None:
            alias_idx[_norm_alias(b)] = a
        if kg.get_node(b) is not None:
            alias_idx[_norm_alias(a)] = b
    ar = apply_aliases(kg, alias_pairs)
    stats["aliases"] = ar["bridged"] + ar["recorded"]
    for k, v in _PENDING_ALIASES.items():     # 双新暂存的可接入别名
        alias_idx.setdefault(k, v)

    # ③ 实体候选集合：已知复用 + 模式端点 + LLM 实体
    cand = {}                                  # name → ent_type
    for k in known:
        cand[k] = None                         # 已有节点：无需类型
    for f in det["facts"]:
        cand.setdefault(f["s"], f.get("person_type") or
                        guess_entity_type(f["s"]))
        cand.setdefault(f["o"], guess_entity_type(f["o"]))
    for ev in det["events"]:
        cand.setdefault(ev["subject"],
                        ev.get("person_type") or "人物")
        if ev.get("object"):
            cand.setdefault(ev["object"], guess_entity_type(ev["object"]))
    for e in (llm_out.get("entities") or [])[:max_entities]:
        try:
            nm = str(e.get("id") or e.get("name") or "").strip()
            tp = str(e.get("type") or "") or None
        except AttributeError:
            nm, tp = str(e or "").strip(), None
        if nm and _looks_entity(nm) and nm not in cand:
            cand[nm] = tp

    # ④ 实体落图（复用 or 新建）
    created_ents = []
    resolved = {}
    for nm, tp in list(cand.items())[:max_entities + 4]:
        pre_known = kg.get_node(nm) is not None
        nid = resolve_or_create(kg, engine, nm, tp, url or exp_id, claim,
                                fuzzy_match, semantic_match, alias_idx,
                                created_ents)
        if not nid:
            continue
        resolved[nm] = nid
        if pre_known:
            # 独立来源投票（browse_memory 既有机制：同源不重复抬分）
            try:
                import browse_memory as _BM
                if _BM.bump_src_vote(kg, nid, url or exp_id):
                    stats["entities_merged"] += 1
            except Exception:                  # noqa: BLE001
                pass
            with kg._lock:
                n = kg.nodes.get(nid)
                if n is not None:
                    n.activation = min(3.0, float(n.activation or 0) + 0.2)
                    n.touch()

    # ⑤ 事实边
    facts = list(det["facts"])
    for f in (llm_out.get("facts") or [])[:max_facts]:
        try:
            s, o = str(f.get("s") or "").strip(), str(f.get("o") or "").strip()
            rel = str(f.get("rel") or f.get("relation") or "").strip()
        except AttributeError:
            continue
        if s and o and rel and _looks_entity(s) and _looks_entity(o):
            facts.append({"s": s, "rel": rel, "o": o,
                          "excerpt": str(f.get("excerpt") or "")[:120],
                          "method": "llm"})
    seen_fact = set()
    for f in facts[:max_facts + 4]:
        key = (_norm_alias(f["s"]), str(f["rel"]), _norm_alias(f["o"]))
        if key in seen_fact:
            continue
        seen_fact.add(key)
        s_al = resolved.get(f["s"]) or resolve_or_create(
            kg, engine, f["s"], f.get("person_type") or
            guess_entity_type(f["s"]), url or exp_id, claim,
            fuzzy_match, semantic_match, alias_idx, created_ents)
        o_al = resolved.get(f["o"]) or resolve_or_create(
            kg, engine, f["o"], guess_entity_type(f["o"]),
            url or exp_id, claim, fuzzy_match, semantic_match,
            alias_idx, created_ents)
        if not s_al or not o_al:
            stats["skipped"].append("端点无法对齐: %s-[%s]->%s"
                                    % (f["s"], f["rel"], f["o"]))
            continue
        if s_al == o_al or s_al in HUB_ENTITY_NAMES \
                or o_al in HUB_ENTITY_NAMES:
            stats["skipped"].append("端点守卫拒绝: %s-[%s]->%s"
                                    % (s_al, f["rel"], o_al))
            continue
        _write_fact(kg, s_al, o_al, f, exp_id, url, claim, stats,
                    stats["skipped"])
        with kg._lock:
            for x in (s_al, o_al):
                n = kg.nodes.get(x)
                if n is not None:
                    n.activation = min(3.0, float(n.activation or 0) + 0.15)
                    n.touch()

    # ⑥ 事件候选（M2：锚定阅读时刻，抽事件发生时间——推不出留空）
    events = list(det["events"])
    for ev in (llm_out.get("events") or [])[:3]:
        try:
            subj = str(ev.get("subject") or "").strip()
            verb = str(ev.get("verb") or "").strip()
        except AttributeError:
            continue
        if subj and verb:
            events.append({"subject": subj, "verb": verb,
                           "object": str(ev.get("object") or "") or None,
                           "date": ev.get("date") or None,
                           "excerpt": str(ev.get("excerpt") or "")[:100],
                           "person_type": None})
    _anchor_iso = ""
    _anchor_ts = 0.0
    _exp_n = kg.get_node(exp_id)
    if _exp_n is not None:
        try:
            _anchor_dt = _dt.datetime.strptime(
                str(getattr(_exp_n, "created", ""))[:19],
                "%Y/%m/%d %H:%M:%S")
            _anchor_ts = _anchor_dt.timestamp()
            _anchor_iso = _anchor_dt.strftime("%Y-%m-%d %H:%M")
        except (ValueError, TypeError):
            pass
    _evt_time = extract_event_time(text, _anchor_ts or None)
    for ev in events[:3]:
        ev.setdefault("event_time_obj", _evt_time)
        _write_event(kg, engine, ev, exp_id, url, claim, fuzzy_match,
                     semantic_match, alias_idx, stats, created_ents,
                     stats["skipped"], anchor_iso=_anchor_iso)

    # ⑦ 经历—涉及→实体（生而不孤的来源边）
    for nid in list(dict.fromkeys(resolved.values()))[:max_entities]:
        if nid in HUB_ENTITY_NAMES or nid == exp_id:
            continue
        with kg._lock:
            if kg.get_node(exp_id) is None or kg.get_node(nid) is None:
                continue
            if kg.get_edge(exp_id, nid, "涉及") is None:
                kg.add_edge(Edge(src=exp_id, dst=nid, relation="涉及",
                                 weight=0.45))

    # ⑧ 孤儿救援（新建实体全图零边 → 嵌入最近邻弱联想）
    if emb_fn is not None:
        for nid in created_ents:
            try:
                with kg._lock:
                    if kg.get_out_edges(nid) or kg.get_in_edges(nid):
                        continue
                import browse_memory as _BM
                em = emb_fn()
                if em is None or not getattr(em, "ready", lambda: False)():
                    continue
                _BM.rescue_orphan_births(
                    kg, lambda q, _em=em: [
                        {"node_id": h.get("id") if isinstance(h, dict)
                         else h.get("node_id"),
                         "similarity": h.get("similarity")
                         or h.get("sim") or 0}
                        for h in (_em.search(q, top_k=4, min_similarity=0.45)
                                  or [])],
                    nid)
            except Exception:                  # noqa: BLE001
                logger.debug("[Grow] 孤儿救援跳过 %s" % nid, exc_info=True)

    # ⑨ 统计收口 + 哨兵（零产出不盖——sediment_facts 2026-11-13 同款决策）
    stats["entities_created"] = len(created_ents)
    produced = (stats["entities_created"] or stats["facts"]
                or stats["events"] or stats["aliases"]
                or stats["facts_merged"] or stats["events_merged"]
                or stats["entities_merged"])
    if stamp and produced:
        ea = exp.extra_attrs if isinstance(exp.extra_attrs, dict) else {}
        ea[stamp] = time.time()
        exp.extra_attrs = ea
    if produced:
        logger.info("[Grow] %s: +%d实体 %d事实 %d事件 %d别名 (merge %d/%d/%d)",
                    str(exp_id)[:40], stats["entities_created"],
                    stats["facts"], stats["events"], stats["aliases"],
                    stats["entities_merged"], stats["facts_merged"],
                    stats["events_merged"])
    return stats


def build_default_matchers(kg):
    """离线工具（回填/脚本）用的轻量匹配闭包：精确 → 别名 → 包含边界。
    生产运行时请传 app 的 fuzzy_match（engine.name_to_node 索引）与
    semantic_match（embedding 查重）——这里没有嵌入器，语义档返回 None。"""
    def _norm(s):
        return re.sub(r"\s+", "", str(s or "").strip().casefold())

    def fuzzy_match(q):
        q = str(q or "").strip()
        if not q:
            return q
        ql = _norm(q)
        if kg.get_node(q) is not None:
            return q
        with kg._lock:
            for nid, n in kg.nodes.items():
                for al in (n.extra_attrs or {}).get("aliases") or []:
                    if _norm(al) == ql:
                        return str(nid)
        if len(q) >= 3:                       # 包含匹配（比例 ≥60%）
            best, blen = None, 0
            for nid in list(kg.nodes.keys()):
                nlen = len(nid)
                if min(len(q), nlen) < 3:
                    continue
                longer, shorter = (q, nid) if nlen <= len(q) else (nid, q)
                if shorter not in longer:
                    continue
                if len(shorter) / len(longer) < 0.6:
                    continue
                if nlen > blen:
                    best, blen = nid, nlen
            if best:
                return best
        return q

    return fuzzy_match, None


def grow_batch(kg, engine, limit=30, *, claim=CLAIM_SOURCE,
               fuzzy_match=None, semantic_match=None, llm=None,
               emb_fn=None, kinds=("Activity_", "话语_")):
    """批量生长：扫无 grow 哨兵、有正文的 episodic 经历（Activity_*/话语_*）。
    话语_ 是用户原话 → claim=user_report。夜间节奏/回填共用。"""
    todo = []
    with kg._lock:
        for nid, n in kg.nodes.items():
            sid = str(nid)
            if not sid.startswith(kinds):
                continue
            if n.graph_space != "episodic":
                continue
            ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
            txt = str(ea.get("text") or ea.get("content") or "").strip()
            if ea.get("grow_ts") or not txt:
                continue
            # 话语节点是用户原话：主张等级降为用户转述
            cl = CLAIM_USER if sid.startswith("话语_") else claim
            todo.append((sid, txt, cl))
        if len(todo) > limit:
            todo = todo[:limit]
    stats = {"done": 0, "entities": 0, "facts": 0, "events": 0}
    for sid, txt, cl in todo:
        # 话语节点与 Activity 节点的主张等级不同
        r = grow_from_text(kg, engine, sid, txt, claim=cl,
                           fuzzy_match=fuzzy_match,
                           semantic_match=semantic_match, llm=llm,
                           emb_fn=emb_fn)
        stats["done"] += 1
        stats["entities"] += r.get("entities_created", 0)
        stats["facts"] += r.get("facts", 0)
        stats["events"] += r.get("events", 0)
    return stats


# ═══ 跨经历归纳（M3/M4/M5，2026-11-21 KG Growth M3）══════════════════
# 从多条**独立经历**中寻找重复出现的稳定模式，形成有证据支持的候选规律。
# 结构先于表达：先落结构化假设节点，表达随后完善。
#
# 证据等级（M4）：observation（单次观察，不建节点）→ hypothesis（≥3 独立
# 经历的候选假设，conf ≤0.55）→ abstraction（5-6 段，conf ≤0.65）→
# established（≥7 段且无反例，conf ≤0.85）。绝不因"被生成"而高置信。
#
# 防枢纽化（M5.6）：每条规律最多挂 6 段经历（涉及）+ 2 个核心实体——
# 度数有界，不会成为新的超级枢纽；激活增量 0.2 封顶 2.0。
#
# 修正（M3.7）：新证据 reinforcement 数 witnesses 重算；反例（同一小句
# 内出现两实体+否定词）记入 counter_evidence 并降置信；历史不改写。

INDUCTION_MIN_SUPPORT = 3
_AB_EDGE_CAP = 6
_AB_CONF = {"hypothesis": (0.35, 0.55), "abstraction": (0.40, 0.65),
            "established": (0.50, 0.85)}
_NEGATION_MARKS = ("无关", "没有直接关系", "并无", "否认", "并非", "没有关联",
                   "不相干", "没有任何关系", "误传", "纯属", "谣言", "不实",
                   "是假的")
_IND_EXP_LIMIT = 60          # 单次扫描的经历数上限（新近优先）


def _ab_id(a: str, b: str) -> str:
    import hashlib as _h
    return "规律_" + _h.md5(("%s|%s" % (a, b)).encode("utf-8")).hexdigest()[:10]


def _witness_sets(kg, limit=_IND_EXP_LIMIT):
    """经历 → 该经历涉及的语义实体集合（新近优先）。
    排除规律节点自身（防元归纳：规律↔其证据实体再被归纳成二阶规律）。"""
    exps = []
    with kg._lock:
        for nid, n in kg.nodes.items():
            if not str(nid).startswith(("Activity_", "话语_", "行动_chatlog_")):
                continue
            if n.graph_space != "episodic":
                continue
            if not any(e.relation == "涉及" for e in kg.get_out_edges(str(nid))):
                continue
            exps.append((str(n.created) or "", str(nid)))
    exps.sort(reverse=True)
    out = []
    for _c, eid in exps[:limit]:
        ents = set()
        for e in kg.get_out_edges(eid):
            if e.relation != "涉及":
                continue
            o = kg.nodes.get(e.dst)
            if o is None or o.graph_space != "semantic":
                continue
            if (o.extra_attrs or {}).get("type") in ("world_event",
                                                     "abstraction"):
                continue
            if str(e.dst).startswith(_NOISE_PREFIX) or \
                    str(e.dst) in HUB_ENTITY_NAMES:
                continue
            ents.add(str(e.dst))
        if 2 <= len(ents) <= 10:
            out.append((eid, ents))
    return out


def _witness_text(kg, eid: str) -> str:
    n = kg.nodes.get(eid)
    if n is None:
        return ""
    ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
    t = str(ea.get("text") or ea.get("content") or "")
    if not t and isinstance(ea.get("params"), dict):
        t = str((ea.get("params") or {}).get("text") or "")
    return t[:400]


def _pair_witnesses(kg, min_support=INDUCTION_MIN_SUPPORT, max_pairs=12):
    """稳定共现对：≥min_support 段独立经历同时涉及 a、b，且两节点之间
    **没有任何直接边**（有显式关系的不需要归纳）。按支持数降序。"""
    wit = {}
    for eid, ents in _witness_sets(kg):
        es = sorted(ents)
        for i in range(len(es)):
            for j in range(i + 1, len(es)):
                wit.setdefault((es[i], es[j]), []).append(eid)
    out = []
    for (a, b), w in sorted(wit.items(), key=lambda kv: -len(kv[1])):
        if len(w) < min_support:
            break
        if kg.get_node(a) is None or kg.get_node(b) is None:
            continue
        if any(e.relation not in ("涉及",) for e in kg.get_out_edges(a)
               if e.dst == b) or any(e.relation not in ("涉及",)
                                     for e in kg.get_out_edges(b)
                                     if e.dst == a):
            continue                     # 已有显式关系：不需要归纳假设
        out.append((a, b, w))
        if len(out) >= max_pairs:
            break
    return out


def _ab_statement(kg, a, b, w, llm=None):
    """规律表达：LLM 一句话概括（≤32字，禁夸大）；失败用模板兜底。"""
    if llm is not None:
        try:
            prompt = ("两实体在%d段相互独立的经历中反复一同出现，尚无明确"
                      "关系证据。用一句话概括这一观察（≤32字，陈述性，"
                      "不要断言因果，不要夸大）：\nA: %s\nB: %s" %
                      (len(w), a, b))
            try:
                from langchain_core.prompts import ChatPromptTemplate
                p = ChatPromptTemplate.from_messages(
                    [("system", "你是知识概括器。只输出一句话，不要解释。"),
                     ("human", "{{x}}")], template_format="mustache")
                try:
                    resp = (p | llm).invoke({"x": prompt})
                except TypeError:
                    resp = llm.invoke([
                        {"role": "system",
                         "content": "你是知识概括器。只输出一句话。"},
                        {"role": "user", "content": prompt}])
            except Exception:              # noqa: BLE001
                resp = llm.invoke([
                    {"role": "system", "content": "你是知识概括器。只输出一句话。"},
                    {"role": "user", "content": prompt}])
            s = str(getattr(resp, "content", None) or
                    (resp if isinstance(resp, str) else "")).strip()
            if 6 <= len(s) <= 48:
                return s
        except Exception:                  # noqa: BLE001
            pass
    return "「%s」和「%s」在 %d 段独立经历中反复一同出现（具体关系未确认）" \
        % (a, b, len(w))


def _ab_conf(status, support, counter):
    lo, hi = _AB_CONF.get(status, _AB_CONF["hypothesis"])
    c = lo + 0.05 * max(0, support - 3)
    if counter:
        c -= 0.10
    return round(max(lo - 0.05, min(hi, c)), 2)


def _star_candidates(kg, min_support=INDUCTION_MIN_SUPPORT, max_stars=6):
    """星型模式（M3 任务例：GPU 原理/AI训练算力/芯片竞争 → 共同要素）：
    实体 X 在 ≥min_support 段独立经历中出现，且 partners ≥3 个不同实体
    ——「X 可能是该领域共同要素」的候选假设。排除已有显式关系覆盖的
    情形与规律节点自身。"""
    wit = _witness_sets(kg)
    stats = {}       # X → {"exps": [...], "partners": set}
    for eid, ents in wit:
        for x in ents:
            st = stats.setdefault(x, {"exps": [], "partners": set()})
            st["exps"].append(eid)
            st["partners"] |= (ents - {x})
    out = []
    for x, st in sorted(stats.items(),
                        key=lambda kv: -(len(kv[1]["exps"])
                                         + len(kv[1]["partners"]))):
        if len(st["exps"]) < min_support or len(st["partners"]) < 3:
            continue
        xn = kg.nodes.get(x)
        if xn is None:
            continue
        # 已有显式关系边连到 ≥3 个 partner 的不再归纳（已是显式知识）
        linked = {e.dst for e in kg.get_out_edges(x)
                  if e.relation not in ("涉及",)}
        if len(st["partners"] - linked) < 3:
            continue
        out.append((x, st["exps"], sorted(st["partners"])))
        if len(out) >= max_stars:
            break
    return out


def induce_abstractions(kg, llm=None, max_new=5,
                        min_support=INDUCTION_MIN_SUPPORT):
    """扫描稳定共现 → hypothesis 节点（幂等：确定性 id；已有规律走
    reinforce 路径）。只落结构化候选，表达随后完善（M3.8：先结构后表达）。"""
    made, reinforced = 0, 0
    for a, b, w in _pair_witnesses(kg, min_support):
        ab = _ab_id(a, b)
        if kg.get_node(ab) is not None:
            r = reinforce_abstractions(kg, llm=llm)
            reinforced += r.get("reinforced", 0)
            continue
        counter = _find_counter(kg, a, b, w)
        status = "hypothesis"
        ea = {"type": "abstraction",
              "epistemic": status,            # observation/hypothesis/…
              "statement": _ab_statement(kg, a, b, w, llm),
              "value": _ab_statement(kg, a, b, w, llm),  # 回答层渲染用
              "pair": [a, b],
              "evidence": sorted(w)[:_AB_EDGE_CAP],
              "sources": [],                  # 见证人 URL
              "counter_evidence": counter,
              "scope": "跨经历稳定共现（未确认具体关系）",
              "confidence": _ab_conf(status, len(w), counter),
              "created": time.time(), "updated": time.time(),
              "source": "induction", "verified": False,
              "claim": "inference"}
        for eid in sorted(w)[:_AB_EDGE_CAP]:
            ea.setdefault("sources", [])
        node = Node(id=ab, weight=0.4, label="declarative-semantic",
                    graph_space="semantic",
                    confidence=ea["confidence"], extra_attrs=ea)
        if not kg.add_node(node):
            continue
        made += 1
        # M5 接线：见证经历-[涉及]->规律（有界）；规律-[涉及]->两实体
        for eid in sorted(w)[:_AB_EDGE_CAP]:
            if kg.get_node(eid) is not None and \
                    kg.get_edge(eid, ab, "涉及") is None:
                kg.add_edge(Edge(src=eid, dst=ab, relation="涉及",
                                 weight=0.4))
        for ent in (a, b):
            if kg.get_edge(ab, ent, "涉及") is None:
                kg.add_edge(Edge(src=ab, dst=ent, relation="涉及",
                                 weight=0.35))
        logger.info("[Induction] 规律 %s: %s ↔ %s（%d 段独立经历，%s）",
                    ab, a, b, len(w), status)
        if made >= max_new:
            break
    # 星型模式（M3 任务例）：同一实体跨 ≥3 段独立经历与 ≥3 个不同实体
    # 共现 → 「可能是该领域共同要素」候选假设
    for x, exps, partners in _star_candidates(kg, min_support):
        if made >= max_new:
            break
        ab = _ab_id(x, "★")
        if kg.get_node(ab) is not None:
            continue
        counter = _find_counter(kg, x, partners[0], exps)
        ea = {"type": "abstraction",
              "epistemic": "hypothesis",
              "statement": "「%s」在 %d 段独立经历中与 %s 等反复共同出现——"
                           "可能是该领域的共同要素（未确认）"
                           % (x, len(exps), "、".join(partners[:3])),
              "value": "「%s」在 %d 段独立经历中与 %s 等反复共同出现——"
                       "可能是该领域的共同要素（未确认）"
                       % (x, len(exps), "、".join(partners[:3])),
              "pair": [x, "★"],
              "partners": partners[:4],
              "evidence": sorted(exps)[:_AB_EDGE_CAP],
              "sources": [],
              "counter_evidence": counter,
              "scope": "跨经历共同要素候选（未确认）",
              "confidence": _ab_conf("hypothesis", len(exps), counter),
              "created": time.time(), "updated": time.time(),
              "source": "induction", "verified": False,
              "claim": "inference"}
        node = Node(id=ab, weight=0.4, label="declarative-semantic",
                    graph_space="semantic",
                    confidence=ea["confidence"], extra_attrs=ea)
        if not kg.add_node(node):
            continue
        made += 1
        for eid in sorted(exps)[:_AB_EDGE_CAP]:
            if kg.get_node(eid) is not None and \
                    kg.get_edge(eid, ab, "涉及") is None:
                kg.add_edge(Edge(src=eid, dst=ab, relation="涉及",
                                 weight=0.4))
        if kg.get_edge(ab, x, "涉及") is None:
            kg.add_edge(Edge(src=ab, dst=x, relation="涉及", weight=0.35))
        logger.info("[Induction] 星型规律 %s: %s ← %s（%d 段）",
                    ab, x, "、".join(partners[:3]), len(exps))
    return {"created": made, "reinforced": reinforced}


def _find_counter(kg, a, b, witnesses):
    """反例：见证文本里两实体同现且同小句出现否定词（M3.7/6C）。"""
    out = []
    for eid in witnesses:
        t = _witness_text(kg, eid)
        if a in t and b in t:
            for mk in _NEGATION_MARKS:
                if mk in t:
                    out.append({"exp": eid, "mark": mk})
                    break
    return out[:3]


def _unique_sources(kg, witnesses):
    """证据独立性（M1.2）：见证经历按来源 URL 去重——同一条新闻被重复
    浏览产生多个经历节点，只算一个独立来源；无 URL 的经历各自独立。"""
    seen_url, out = set(), 0
    for eid in witnesses:
        n = kg.nodes.get(eid)
        urls = [str(u)[:80] for u in
                ((n.extra_attrs or {}).get("urls") or [])] if n else []
        real = [u for u in urls if u]
        if real:
            if any(u in seen_url for u in real):
                continue              # 同源重复浏览：不当独立证据
            seen_url.update(real)
        out += 1
    return out


def _ab_statement_llm(kg, ea, llm):
    """表达升级（M1.3）：LLM 基于**结构化证据**改写自然语言——不创造
    事实，输出必须能追溯到 evidence 清单。失败/超长 → None（保留旧表达）。"""
    if llm is None:
        return None
    try:
        pair = ea.get("pair") or ["", ""]
        a, b = str(pair[0] or ""), str(pair[1] or "")
        star = (b == "★")
        support = len(ea.get("evidence") or [])
        partners = "、".join(str(p) for p in (ea.get("partners") or [])[:3])
        if star:
            ask = ("以下是一条从多段独立经历归纳出的候选观察（未确证）。"
                   "基于给定的共现证据，用一句自然的话概括（≤40字），"
                   "保留不确定性语气（如'似乎/可能'），不要断言因果，"
                   "不要提'节点/图谱/数据'这类系统词：\n"
                   "核心实体: %s\n反复共现对象: %s\n独立经历数: %d\n"
                   "旧表达: %s" % (a, partners, support,
                                   str(ea.get("statement") or "")[:60]))
        else:
            ask = ("以下是一条从多段独立经历归纳出的候选观察（未确证）。"
                   "基于给定的共现证据，用一句自然的话概括（≤40字），"
                   "保留不确定性语气，不要断言因果，不要提系统词：\n"
                   "实体A: %s\n实体B: %s\n独立经历数: %d\n旧表达: %s"
                   % (a, b, support, str(ea.get("statement") or "")[:60]))
        try:
            from langchain_core.prompts import ChatPromptTemplate
            p = ChatPromptTemplate.from_messages(
                [("system", "你是知识概括器。只输出一句话。"),
                 ("human", "{{x}}")], template_format="mustache")
            try:
                resp = (p | llm).invoke({"x": ask})
            except TypeError:
                resp = llm.invoke([{"role": "system",
                                    "content": "你是知识概括器。只输出一句话。"},
                                   {"role": "user", "content": ask}])
        except Exception:                  # noqa: BLE001
            resp = llm.invoke([{"role": "system",
                                "content": "你是知识概括器。只输出一句话。"},
                               {"role": "user", "content": ask}])
        s = str(getattr(resp, "content", None) or
                (resp if isinstance(resp, str) else "")).strip().strip('"')
        if 8 <= len(s) <= 60:
            return s
    except Exception:                      # noqa: BLE001
        pass
    return None


_UPGRADE_COOLDOWN = 3600.0    # 表达升级最短间隔（M1.3：证据触发，非查询触发）


def reinforce_abstractions(kg, llm=None):
    """知识成熟（M1）：证据累积 → 独立性核算 → 等级演化（含反例强度与
    来源可靠性）→ 表达升级（证据变化触发+冷却）→ 失效处理（superseded）。
    历史不改写：evidence 只增；旧表达进 statement_history。"""
    reinforced = 0
    # P0-1 修复（2026-11-29 性能审计）：_witness_sets 是 O(N+E) 全图扫描，
    # 此前在每条规律的循环体内调用 → O(A×N)（A=规律数；生产污染态
    # A≈5.3万 → 单批数十亿次节点访问，小时级挂死）。见证集与本循环的
    # 写入无关（经历→规律的"涉及"边在 _witness_sets 里按 type=abstraction
    # 被排除，循环中途新增边不影响其结果），提出循环算一次，并建
    # 实体→经历倒排索引（保持 ws 的经历顺序，wit 顺序与原实现一致）。
    _ws = _witness_sets(kg)
    _exp_of = {}        # 实体 → [经历id]（按 _ws 顺序）
    _ents_by_exp = {}   # 经历id → 实体集
    for _eid, _ents in _ws:
        _ents_by_exp[_eid] = _ents
        for _x in _ents:
            _exp_of.setdefault(_x, []).append(_eid)
    for nid, n in list(kg.nodes.items()):
        if (n.extra_attrs or {}).get("type") != "abstraction":
            continue
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        if str(ea.get("epistemic")) == "superseded":
            continue                    # 已失效规律不再演化（历史保留）
        pair = ea.get("pair") or [None, None]
        a, b = str(pair[0] or ""), str(pair[1] or "")
        if not a:
            continue
        star = (b == "★")
        wit = [eid for eid in _exp_of.get(a, ())
               if star or b in _ents_by_exp.get(eid, ())]
        counter = _find_counter(kg, a, "" if star else b, wit)
        old_ev = set(ea.get("evidence") or [])
        # 认识论治理（2026-11-29）：证据链生命周期——经历节点可能被合并/
        # 裁剪而消失，旧 evidence 里指向已不存在节点的引用是悬空证据
        # （生产实证：10 条规律中 11 条悬空引用）。支撑度只数**在图中的**
        # 见证，悬空引用随 reinforce 自然清出。
        _stale_ev = {x for x in old_ev if x not in kg.nodes}
        if _stale_ev:
            old_ev -= _stale_ev
            ea["evidence"] = sorted(old_ev)[:_AB_EDGE_CAP]
        new_w = [x for x in wit if x not in old_ev]
        support = len(wit)
        indep = _unique_sources(kg, wit)
        old_status = str(ea.get("epistemic") or "hypothesis")
        # ── 等级演化（M1.2）：不只看数量——独立性、反例强度、来源可靠性
        claim_tiers = set()
        for eid in wit[:_AB_EDGE_CAP]:
            xn = kg.nodes.get(eid)
            if xn is None:
                continue
            ct = str((xn.extra_attrs or {}).get("claim") or "")
            if ct:
                claim_tiers.add(ct)
        weak_source = claim_tiers == {"self_restatement"}   # 全部来自她复述
        if counter:
            status = old_status if old_status != "established" \
                else "abstraction"        # 反例：established 降回
        elif old_status == "established":
            status = "established"        # 已确立需要反例才降级
        elif indep >= 6 and len(counter) == 0 and not weak_source \
                and support >= 7:
            status = "established"        # 独立来源+无反例+非纯复述
        elif indep >= 4 and len(counter) <= 1 and support >= 5:
            status = "abstraction"
        else:
            status = "hypothesis"
        changed = bool(new_w) or status != old_status or \
            counter != ea.get("counter_evidence")
        if support < 1:
            continue                    # 证据归零（异常）不动历史
        # ── 失效处理（M1.4）：大量反例或置信触底 → superseded（保留历史）
        if len(counter) >= 3 or (counter and support >= 3 and
                                 _ab_conf(status, support, True) <= 0.20):
            ea["counter_evidence"] = counter
            ea["epistemic"] = "superseded"
            ea["superseded_reason"] = ("反例 %d 条（支持 %d）" %
                                       (len(counter), support))
            ea["superseded_ts"] = time.time()
            ea["confidence"] = round(min(0.20, float(ea.get("confidence")
                                                    or 0.3) - 0.05), 2)
            n.confidence = ea["confidence"]
            ea["updated"] = time.time()
            n.extra_attrs = ea
            n.touch()
            reinforced += 1
            logger.info("[Induction] superseded %s: %s", str(nid)[:24],
                        ea["superseded_reason"])
            continue
        if not changed and status == old_status:
            continue
        ea["evidence"] = sorted(set(old_ev) | set(wit))[:_AB_EDGE_CAP]
        urls = set(ea.get("sources") or [])
        for eid in wit[:_AB_EDGE_CAP]:
            xn = kg.nodes.get(eid)
            if xn is None:
                continue
            for u in (xn.extra_attrs or {}).get("urls") or []:
                urls.add(str(u)[:160])
        ea["sources"] = sorted(urls)[:_AB_EDGE_CAP]
        ea["counter_evidence"] = counter
        ea["independent_sources"] = indep     # 独立来源数（成熟度核算）
        ea["epistemic"] = status
        ea["confidence"] = _ab_conf(status, support, bool(counter))
        ea["updated"] = time.time()
        # ── 表达升级（M1.3）：证据变化触发 + 冷却；旧表达留档
        if new_w and llm is not None and \
                time.time() - float(ea.get("last_upgrade_ts") or 0) \
                >= _UPGRADE_COOLDOWN:
            _s = _ab_statement_llm(kg, ea, llm)
            if _s and _s != ea.get("statement"):
                hist = list(ea.get("statement_history") or [])
                hist.append({"statement": ea.get("statement"),
                             "ts": time.time(),
                             "evidence_count": len(old_ev)})
                ea["statement_history"] = hist[-4:]
                ea["statement"] = _s
                ea["value"] = _s
                ea["last_upgrade_ts"] = time.time()
        n.extra_attrs = ea
        n.touch()
        n.activation = min(2.0, float(n.activation or 0) + 0.2)
        for eid in new_w[:2]:
            if kg.get_edge(eid, str(nid), "涉及") is None:
                kg.add_edge(Edge(src=eid, dst=str(nid), relation="涉及",
                                 weight=0.4))
        n.confidence = ea["confidence"]     # Node 权威字段同步（C2 实测）
        reinforced += 1
        logger.info("[Induction] reinforce %s: %s 支持=%d 独立=%d 反例=%d → %s",
                    str(nid)[:24], a[:12] + "↔" + b[:12], support,
                    indep, len(counter), status)
    return {"reinforced": reinforced}


# ═══ 归纳知识进入发酵器（M3，2026-11-21 KG Growth M4）════════════════
# 思想发酵只吃 CI 节点（digestion 同款）——归纳知识经证据变化触发生成
# "induction CI"（intention 节点），随后走现有 v2 全链：
#   TF.delta 盯规律节点的知识邻域 → 新证据=真发展=续命 → 可能 formed
#   → 表达许可仍由 v2 闸门独立裁决（形成念头≠必须表达，M4 红线）。
# 门控（防"所有 hypothesis 变成思考任务"，M3 红线）：
#   · 证据变化触发：len(evidence) 与上次生成 CI 时不同才造（ea 记账）
#   · 去重：CI id = md5(ab+证据数) 确定性——同证据数幂等不重造
#   · 新鲜性：非 superseded；support ≥3
#   · 容量：活跃 induction CI ≤2（不挤占 digestion/伴随念头的注意力）
_IND_CI_ACTIVE_CAP = 2


def _ind_ci_text(kg, ea):
    """念头措辞：自然语言、零系统词、保留不确定性（M4 纪律）。
    有升级表达（statement）时直接自然引用，避免同句复读。"""
    pair = ea.get("pair") or ["", ""]
    a, b = str(pair[0] or ""), str(pair[1] or "")
    st = str(ea.get("statement") or "")
    if b == "★":
        partners = "、".join(str(p) for p in (ea.get("partners") or [])[:3])
        return ("整理这几天的经历时注意到，「%s」好像总跟%s这些事一起出现"
                "——它们之间会不会有什么关联？还没弄清楚，先记着。"
                % (a, partners)) if partners else \
            ("整理经历时发现「%s」反复出现，暂时说不上来它意味着什么。"
             % a)
    if st and a not in st:
        return ("整理这几天的经历时注意到：%s——这层联系我还没想明白，"
                "先记着。" % st)
    return ("整理经历时发现「%s」和「%s」在好几段不同的经历里都一起出现"
            "——会不会有关联？还不确定，先留着慢慢想。" % (a, b))


def ferment_abstractions(kg, llm=None):
    """证据变化触发的归纳念头（M3）。幂等：CI id 含证据数；
    ea["last_ci_evidence"] 记账。返回 {"created": n, "skipped": n}。"""
    import hashlib as _h
    created = skipped = 0
    active_ind = 0
    with kg._lock:
        for nid, n in kg.nodes.items():
            ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
            if (ea.get("type") == "communication_intention"
                    and ea.get("digestion_type") == "induction"
                    and str(ea.get("status") or "") in
                    ("ready", "expressed")):
                active_ind += 1
    made = []
    for nid, n in list(kg.nodes.items()):
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        if (n.extra_attrs or {}).get("type") != "abstraction":
            continue
        if str(ea.get("epistemic") or "") in ("superseded",):
            skipped += 1
            continue
        ev_n = len(ea.get("evidence") or [])
        if ev_n < 3 or active_ind >= _IND_CI_ACTIVE_CAP:
            skipped += 1
            continue
        if int(ea.get("last_ci_evidence") or -1) == ev_n:
            skipped += 1                 # 证据没变：不重复发酵（M3.7）
            continue
        ci_id = ("Activity_digestion_" +
                 _h.md5(("%s|%d" % (str(nid), ev_n))
                        .encode("utf-8")).hexdigest()[:10])
        if kg.get_node(ci_id) is not None:
            skipped += 1                 # 同证据数历史 CI 已存在
            continue
        now = time.time()
        text = _ind_ci_text(kg, ea)
        # basis 必须带见证经历（episodic）：v2 资格闸要求 basis 含具体
        # 材料（生产实测 19:14 defer/eligibility_no_evidence——纯规律+概
        # 念 basis 永远 defer）。见证经历有 text/urls → 表达可溯源到
        # 支持经历（M2 放行内容追溯要求）。
        # 设计对齐 2026-11-27：情景记忆的见证必须是"她经历过"的节点。
        # 用户话语/她的回答记录只是听到/说过，不算她的经历证据；旧数据里
        # 这些节点被剪枝后 evidence 悬空，过去仍会造出 basis 只有抽象节点
        # 的空 CI（实测 7343.../0cde... 被资格闸 defer 70+ 次）。
        _wit = [str(x) for x in (ea.get("evidence") or [])
                if not str(x).startswith(("话语_", "回答记录"))
                and kg.get_node(str(x)) is not None
                and kg.nodes[str(x)].graph_space == "episodic"][:2]
        if not _wit:
            # 无见证就不造念头；同时记账，避免下一拍重复尝试。
            ea["last_ci_evidence"] = ev_n
            n.extra_attrs = ea
            skipped += 1
            continue
        _partners = [str(x) for x in (ea.get("pair") or [])[::-1]
                     if kg.get_node(str(x))][:1]
        ci = Node(id=ci_id, weight=0.5, label="intention",
                  graph_space="self",
                  extra_attrs={
                      "type": "communication_intention", "kind": "communication",
                      "status": "ready", "activation": 0.9, "score": 0.9,
                      "rehearsal_base": 0.9,
                      "basis": [str(nid)] + _wit + _partners,
                      "goal": None,
                      "illocutionary_act": "assertive",
                      "dialogue_act": "information_statement",
                      "reply_goal": "share_related_knowledge",
                      "explain": {"concentration": 0.4},
                      "created": time.strftime("%Y/%m/%d %H:%M:%S"),
                      "born_ts": now, "last_change_ts": now, "born_pulse": 0,
                      "digestion_type": "induction",
                      "source_act": str(nid),
                      "source_urls": list(ea.get("sources") or [])[:2],
                      "epistemic": "inference",   # 假设——绝不冒充事实
                      "increment_note": "归纳证据 %d 段" % ev_n,
                      "text": text})
        if not kg.add_node(ci):
            skipped += 1
            continue
        # 意图家族塑造（2026-11-23）：归纳文本若含情绪/用户经历，
        # 升级为共情或延续，不再一律"分享"。
        try:
            import intent_shaping as _IS
            _IS.shape_ci(kg, ci, text=text, override=True)
        except Exception:                  # noqa: BLE001
            pass
        try:
            import thought_fermentation as _TF
            _ferm = _TF.ensure(ci.extra_attrs, now)
            _ferm["hold_until"] = now + _TF.HOLD_T
            ci.extra_attrs["hold_until"] = _ferm["hold_until"]
        except Exception:                  # noqa: BLE001
            pass
        ea["last_ci_evidence"] = ev_n
        n.extra_attrs = ea
        active_ind += 1
        created += 1
        made.append(ci_id)
        logger.info("[Induction] 发酵念头 %s: %s", ci_id[-10:], text[:48])
    return {"created": created, "skipped": skipped}


# ═══ 涌现式认知发展（M7，2026-11-21）═════════════════════════════════
# 已有认识 → 认识之间的关联 → 新问题。两个缺口，最小实现：
#
# A. 规律间元关联（M1）：两条规律共享同一批见证经历/同一枢纽实体时，
#    形成 规律间_ 候选假设节点。门控（绝不凭同时激活就关联——M1 红线）：
#    · 共享见证经历 ≥2（可解释的共同证据——不是共激活）
#    · 双方均非 superseded
#    · 幂等：确定性 id；反例/失效自动降级（base superseded → meta stale）
#
# B. 证据缺口问题（M3）：规律长期停在 hypothesis 且证据停更 → 一个
#    "它站得住吗"的 question CI（进入现有发酵/表达链）。
#    门控：证据档位幂等（last_q_evidence）——同证据数不重复提问（M3.4）；
#    活跃问题 CI ≤1（M3.1 不泛滥）；无新证据时随 TF 自然衰减（M3.5）。

import hashlib as _hl


def _meta_id(aba: str, abb: str) -> str:
    return "规律间_" + _hl.md5(("%s|%s" % (aba, abb))
                               .encode("utf-8")).hexdigest()[:10]


def link_abstractions(kg, min_shared=2, max_new=1):
    """规律间元关联（M7 M1）：共享见证经历 ≥min_shared 的两条规律 →
    候选假设节点（hypothesis 档）。失效继承：任一 base superseded →
    meta 一并标 superseded（M2 反例修正的向上传导）。"""
    created = staled = 0
    # P0-1 修复（2026-11-29 性能审计）：meta_link 自身也是 type=abstraction，
    # 此前会进入配对池与基础规律（乃至其他 meta）再次配对——规律间↔规律间
    # 递归生成，O(A²) 二次方自馈（生产实证：单批 40,960 个 meta 节点，
    # 图谱 3 小时 61MB→185MB）。meta 节点只做派生物，永不作配对基底。
    abs_list = [(str(nid), n) for nid, n in kg.nodes.items()
                if (n.extra_attrs or {}).get("type") == "abstraction"
                and (n.extra_attrs or {}).get("epistemic") != "superseded"
                and (n.extra_attrs or {}).get("subtype") != "meta_link"]
    # 失效继承（先于新建）：meta 的任一 base superseded → meta 同步失效
    for nid, n in list(kg.nodes.items()):
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        if not str(nid).startswith("规律间_") or \
                ea.get("epistemic") == "superseded":
            continue
        bases_sup = [kg.get_node(str(b)) for b in (ea.get("bases") or [])]
        if any(b is None or (b.extra_attrs or {}).get("epistemic")
               == "superseded" for b in bases_sup if b):
            ea["epistemic"] = "superseded"
            ea["superseded_reason"] = "基础规律失效，元关联随之失效"
            ea["superseded_ts"] = time.time()
            ea["confidence"] = 0.2
            n.confidence = ea["confidence"]
            n.extra_attrs = ea
            staled += 1
    if len(abs_list) < 2:
        return {"created": created, "staled": staled}
    # 共享见证矩阵
    for i in range(len(abs_list)):
        for j in range(i + 1, len(abs_list)):
            (ia, na), (ib, nb) = abs_list[i], abs_list[j]
            ea_a = na.extra_attrs or {}
            ea_b = nb.extra_attrs or {}
            w_a = set(ea_a.get("evidence") or [])
            w_b = set(ea_b.get("evidence") or [])
            shared_w = sorted(w_a & w_b)
            pa = set(str(p) for p in (ea_a.get("pair") or []))
            pb = set(str(p) for p in (ea_b.get("pair") or []))
            shared_e = sorted((pa & pb) - {"★"})
            # 可解释性门控（M1 红线）：两条规律要么共享见证经历（同一段
            # 经历同时支持两者），要么共享枢纽实体（"望远镜"同时是两条
            # 规律的要素——共同证据路径）。两者皆无 = 只是各自独立存在，
            # 不关联。
            if len(shared_w) < min_shared and not shared_e:
                continue
            if created >= max_new:
                # P0-1 修复：上限在创建**之前**判（max_new=0 必须零创建）
                return {"created": created, "staled": staled}
            meta_id = _meta_id(ia, ib)
            if kg.get_node(meta_id) is not None:
                continue                    # 幂等
            partners = sorted((pa | pb) - {"★"})[:4]
            statement = ("两条候选规律——「%s」与「%s」——出现在同一批"
                         "（%d 段）经历里：它们会不会是同一幅更大图景的"
                         "两块？还没证实。" % (
                             str(ea_a.get("statement") or ia)[:30],
                             str(ea_b.get("statement") or ib)[:30],
                             len(shared_w)))
            ea = {"type": "abstraction",
                  "subtype": "meta_link",
                  "epistemic": "hypothesis",
                  "statement": statement,
                  "value": statement,
                  "bases": [ia, ib],
                  "pair": [ia, ib],
                  "evidence": shared_w[:_AB_EDGE_CAP],
                  "partners": partners,
                  "shared_entities": shared_e[:3],
                  "counter_evidence": [],
                  "scope": "规律间关联候选（未证实）",
                  "confidence": 0.3,
                  "created": time.time(), "updated": time.time(),
                  "source": "induction", "verified": False,
                  "claim": "inference"}
            node = Node(id=meta_id, weight=0.4, label="declarative-semantic",
                        graph_space="semantic",
                        confidence=ea["confidence"], extra_attrs=ea)
            if not kg.add_node(node):
                continue
            # 双向涉及：元关联↔两条基础规律（扩散可互达；度数有界）
            for base in (ia, ib):
                if kg.get_edge(meta_id, base, "涉及") is None:
                    kg.add_edge(Edge(src=meta_id, dst=base, relation="涉及",
                                     weight=0.35))
            created += 1
            logger.info("[Meta] 规律间关联 %s: %s ↔ %s（共享 %d 段经历）",
                        meta_id[-10:], ia[-10:], ib[-10:], len(shared_w))
    return {"created": created, "staled": staled}


def _active_question_count(kg) -> int:
    """活跃问题 = 尚未消费表达机会的（ready）；expressed 的问题已说完，
    不再阻塞新证据档位的问题（M7 M3 连续性）。"""
    n = 0
    for nid, node in kg.nodes.items():
        ea = node.extra_attrs if isinstance(node.extra_attrs, dict) else {}
        if (ea.get("digestion_type") == "meta_question"
                and str(ea.get("status") or "") == "ready"):
            n += 1
    return n


def question_from_gaps(kg, stale_s=24 * 3600.0):
    """证据缺口 → 问题 CI（M7 M3）。两类缺口：
    (a) hypothesis 停滞：support≥3、无反例、updated 距今 >stale_s 且
        证据档位未提问过；
    (b) 新元关联：规律间_ 节点诞生后首问（"同一幅更大图景？"）。
    幂等：question id = md5(对象+证据数)；同档位不重复。活跃 ≤1。
    """
    made = 0
    now = time.time()
    if _active_question_count(kg) >= 1:
        return {"created": 0, "why": "活跃问题已存在"}
    # (a) 停滞 hypothesis
    for nid, n in list(kg.nodes.items()):
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        if (ea.get("type") != "abstraction"
                or ea.get("subtype") == "meta_link"
                or ea.get("epistemic") != "hypothesis"):
            continue
        ev_n = len(ea.get("evidence") or [])
        if ev_n < 3 or int(ea.get("last_q_evidence") or -1) == ev_n:
            continue
        if now - float(ea.get("updated") or 0) < stale_s:
            continue                     # 证据还在更新：不是缺口
        if ea.get("counter_evidence"):
            continue                     # 有反例的走修正路，不走提问路
        q_id = ("Activity_digestion_" +
                _hl.md5(("q|%s|%d" % (str(nid), ev_n))
                        .encode("utf-8")).hexdigest()[:10])
        if kg.get_node(q_id) is not None:
            continue
        text = ("之前注意到%s——过去了一段时间，一直没等到新的证据，"
                "也没遇到反例。这条规律到底站不站得住？先放着，等料。"
                % str(ea.get("statement") or "")[:44])
        _mk_question_ci(kg, q_id, str(nid), text, ea)
        ea["last_q_evidence"] = ev_n
        n.extra_attrs = ea
        made += 1
        break                            # 每批 ≤1
    if made:
        return {"created": made}
    # (b) 新元关联首问
    for nid, n in list(kg.nodes.items()):
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        # 认识论治理（2026-11-29）：已归档（archived）的隔离桩不再参与
        # 问题生成——对死历史提问只会制造注定 defer 的空转 CI
        if not str(nid).startswith("规律间_") or \
                ea.get("archived") or \
                ea.get("epistemic") != "hypothesis":
            continue
        if int(ea.get("last_q_evidence") or -1) >= 0:
            continue                     # 已提问过
        q_id = ("Activity_digestion_" +
                _hl.md5(("q|%s|0" % str(nid)).encode("utf-8"))
                .hexdigest()[:10])
        if kg.get_node(q_id) is not None:
            continue
        text = ("两条规律好像指向同一批经历：%s——它们会不会是同一幅"
                "更大图景的两块？这个我还说不准，记下来慢慢想。"
                % str(ea.get("statement") or "")[:44])
        _mk_question_ci(kg, q_id, str(nid), text, ea)
        ea["last_q_evidence"] = 0
        n.extra_attrs = ea
        made += 1
        break
    return {"created": made}


def _mk_question_ci(kg, q_id, source_id, text, src_ea):
    now = time.time()
    ci = Node(id=q_id, weight=0.5, label="intention", graph_space="self",
              extra_attrs={
                  "type": "communication_intention", "kind": "communication",
                  "status": "ready", "activation": 0.9, "score": 0.9,
                  "rehearsal_base": 0.9,
                  "basis": [source_id] +
                           [str(x) for x in (src_ea.get("evidence") or [])
                            if kg.get_node(str(x))][:2],
                  "goal": None, "illocutionary_act": "assertive",
                  "dialogue_act": "question",
                  "reply_goal": "information_seeking",
                  "explain": {"concentration": 0.4},
                  "created": time.strftime("%Y/%m/%d %H:%M:%S"),
                  "born_ts": now, "last_change_ts": now, "born_pulse": 0,
                  "digestion_type": "meta_question",
                  "source_act": source_id,
                  "source_urls": list(src_ea.get("sources") or [])[:2],
                  "epistemic": "inference",
                  "increment_note": "知识缺口问题",
                  "text": text})
    if not kg.add_node(ci):
        return None
    # 锁定 inquiry 家族并补"未知信息"证据（v2 闸的 inquiry 资格条件）
    try:
        import intent_shaping as _IS
        _IS.shape_ci(kg, ci, force="inquiry", override=True)
    except Exception:                      # noqa: BLE001
        pass
    try:
        import thought_fermentation as _TF
        _f = _TF.ensure(ci.extra_attrs, now)
        _f["hold_until"] = now + _TF.HOLD_T
        ci.extra_attrs["hold_until"] = _f["hold_until"]
    except Exception:                      # noqa: BLE001
        pass
    logger.info("[Meta] 问题 CI %s: %s", q_id[-10:], text[:44])
    return ci


def induction_batch(kg, llm=None):
    """归纳节拍（M7 版）：reinforce → 新候选 → 规律间关联 → 缺口问题
    → 发酵。"""
    r = reinforce_abstractions(kg, llm=llm)
    i = induce_abstractions(kg, llm=llm)
    m = link_abstractions(kg)
    q = question_from_gaps(kg)
    f = ferment_abstractions(kg)
    return {"reinforced": r.get("reinforced", 0),
            "created": i.get("created", 0),
            "meta_links": m.get("created", 0),
            "meta_staled": m.get("staled", 0),
            "questions": q.get("created", 0),
            "fermented": f.get("created", 0)}
