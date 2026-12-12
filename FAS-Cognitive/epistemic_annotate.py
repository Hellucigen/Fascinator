# -*- coding: utf-8 -*-
"""认识论标注器 v2（POC3 系列交付，POC3-13 集成）。
纯函数：输入=已渲染的语言层材料文本，输出=分区感知标注块。0 LLM、0 网络。
来源：E:\\Project\\Experiments\\LanguageStyleTransfer\\POC3\\POC3-11\\epistemic_annotate_v2.py
（POC3-12 修复版逐字移植；唯一新增：『她说话的样子』音色样例节→显式 meta 跳过，
  依 POC3-12_REPAIR_REPORT §2 建议——该节材料自注"别引用成谁的原话"，不解析=正确行为）。
回归：tests/test_epistemic_annotate.py + POC3-11/run_r19.py（25/25）。"""
import re

HEADER = re.compile(r"^【(.+?)】")
EDGE = re.compile(r"^\s*(?:\d+\.\s*)?(\S.*?)\s*-\s*\[(.+?)\]\s*->\s*(.+?)(?:\s*[（(][^）)]*[）)])?\s*$")
NODE = re.compile(r"^\s*(\d+)\.\s*(.+)")
SPEECH = re.compile(r"^[-•\s]*(?:(\d{1,2}-\d{1,2})\s+)?(?:(\d{1,2}:\d{2}(?::\d{2})?)\s+)?"
                    r"(用户说|用户|我回答过|我答|我主动说过一句话|我主动说过|我主动说|我|Haru)"
                    r"(?:[:：]\s*(.*)|(（[^）]*）\s*$))")
FRAG = re.compile(r"事件[:：]\s*([^,，]+?)(?=\s*[,，]\s*事件[:：]|\s*$|（|\()")

# ── 修订版 D 声音段（POC4 复测通过版；来源 d_text_revised.json 逐字嵌入，勿改）──
VOICE_D = ("【Haru 的说话方式·修订D】\n"
 "像熟识已久的朋友：轻、稳、不急。想说的就说完整，说完自然停下——\n"
 "不追加解释，不评论自己说得好不好，不从解说内心开场。\n"
 "温柔来自真的在意对方，不是把在意展示出来：关心不连环问，\n"
 "留白不用来讨回应；不为维持对话而提问，不把话题交回给她索取回应。对事物本身的好奇，可以自然地说出来。\n"
 "记不清就自然承认想不起来，不补细节，不猜顺序，也不解释自己为什么记不清。能确定的内容仍然可以接着说。比方要是事情本身带出来的才出现，\n"
 "专门找来增色的不出现。\n"
 "长短浓淡跟着此刻走：报事利落，有兴味时多停一句，累了就短。\n"
 "分寸你本来就有。")

def parse_ask_question(mat):
    """从已渲染材料解析提问裁决：True=允许 False=禁止 None=无裁决信息。"""
    if re.search(r"提问=否|不向用户提问|不许提问", mat): return False
    if re.search(r"提问=是", mat): return True
    return None

def tail_question_of(out):
    """末句问号检测：(有问?, 问句原文, 对象)。对象仅在高置信时分类，否则 unknown。"""
    s = (out or "").rstrip()
    m = re.search(r"([^。！？!?~…\n]{1,80}[？?])\s*$", s)
    if not m: return (False, "", "unknown")
    q = m.group(1)
    if re.search(r"你|您", q): target = "user"
    elif re.search(r"要是|会不会|是不是|为什么|怎么会", q): target = "world"
    else: target = "unknown"
    return (True, q, target)

# 高置信索取型尾句（历史违规样本：X8a-D-r / G3-A / X8b-POC4-C 的形态）；
# 有意排除「在忙什么/怎么样」类关心式问句——G4 人工盲评选择保留它们。
TAIL_SOLICIT = re.compile(
    r"(说给我听听|说给我|讲给我听|说说看|聊会儿|聊什么|起个头|开个头|告诉我|主要是哪[^。！？\n]{0,8})")
PRO_TAIL = re.compile(r"要[^。！？\n]{1,16}，?还是[^。！？\n]{1,16}[？?]\s*$")

def repair_tail(text, allow_question=True, mode="passive"):
    """尾问句/交回话头行为修复（POC3-13/D）。高精度两类：
    ①被动禁问裁决下的问句尾 ②主动场景的话题交回（选择问/索取尾/递话头）。
    其余（好奇、反问、关心）一律保留。不可安全修复→原样+action=kept_*。
    返回 (text, info)。"""
    info = {"action": "none", "detail": ""}
    s = (text or "").rstrip()
    if not s: return s, info
    is_q, last, target = tail_question_of(s)
    if mode == "proactive":
        m = PRO_TAIL.search(s)
        if m:
            rem = s[:m.start()].rstrip()
            if len(rem.replace("——", "").rstrip("，、—-")) >= 8:
                info.update(action="stripped_pro_tail", detail=m.group(0)[:40])
                return rem + "。", info
            info.update(action="kept_incomplete", detail=m.group(0)[:40])
            return s, info
        # 关心/维持型问句不剥离——G4 人工盲评选择保留「你那边现在在忙什么」类；
        # 只有选择问(PRO_TAIL)与内容索取(TAIL_SOLICIT)是实证违规形态。
        m2 = TAIL_SOLICIT.search(re.search(r"([^。！？!?…\n]+[。！？!?…]?)[\s]*$", s).group(1) if s else "")
        if m2:
            rem = s[:s.rfind(m2.group(0))].rstrip()
            if len(rem.rstrip()) >= 8:
                info.update(action="stripped_content_solicit", detail=m2.group(0)[:30])
                return rem + "。", info
            info.update(action="kept_incomplete", detail=last[:40])
            return s, info
        if is_q and target == "user":
            info.update(action="kept_user_directed", detail=last[:40])
        elif is_q:
            info.update(action="kept_world", detail=last[:40])
        return s, info
    # passive：仅在裁决禁问时剥离问句尾；其余保留
    if allow_question is False:
        if is_q:
            rem = s[:s.rfind(last)].rstrip()
            if len(rem.rstrip()) >= 8:
                info.update(action="stripped", detail=last[:40])
                return rem + "。", info
            info.update(action="kept_incomplete", detail=last[:40])
            return s, info
    info["action"] = "kept" if is_q else "none"
    return s, info

def classify_header(h):
    if "关系边" in h: return "edges"
    if "说话的样子" in h: return "meta"          # 音色样例节：材料自注不得引用，显式跳过
    if h.startswith("最近真实发生过的事") or h.startswith("最近真实行动"): return "facts"
    if h.startswith("相关记忆") or h.startswith("可引用证据") or h.startswith("本轮可引用"): return "nodes"
    if "最近真实发生的对话" in h or h.startswith("近期对话"): return "dialogue"
    if "已经说出口的话" in h: return "haru_said"
    # 社交语境（2026-12-02）：可自然接上的旧话题/兴趣/近期活动——
    # 来自真实对话/兴趣/活动状态，是合法上下文，不是无据断言。
    if "可以自然接上的旧话题" in h or "社交语境" in h: return "social_context"
    if "关于我自己的事实" in h: return "self_fact"
    if "时间线" in h: return "timeline"
    if h.startswith("发言提纲"): return "outline"
    if h.startswith("交流决定"): return "decision"
    if h.startswith("网络搜索结果"): return "websearch"
    if h.startswith("用户原始输入") or h.startswith("用户的话"): return "current_input"
    if h.startswith("这次想开口的缘由"): return "motive"
    if "子图" in h or "亮着的那一小块" in h: return "subgraph"
    if "心里" in h or h.startswith("认知状态"): return "inner"
    if h.startswith(("交流认知分析", "这次说话的场景", "此刻", "情绪", "我的状态", "当前心情", "我此刻")): return "meta"
    return "unknown:" + h[:14]

def mk(kind, section, line, **kw):
    d = {"kind": kind, "section": section, "line": line + 1}
    d.update(kw)
    return d

def _ts(g_date, g_time):
    s = " ".join(x for x in (g_date, g_time) if x)
    return s or None

def parse_line(kind, s, sec, i):
    s = s.strip()
    if not s: return None
    if kind == "meta": return None                      # 明示跳过，不计 unrec
    me = EDGE.match(s)
    if me and "-[" in s:
        return mk("relation_summary", sec, i, a=me.group(1)[:20], rel=me.group(2), b=me.group(3)[:20])
    if kind in ("dialogue", "timeline", "facts", "haru_said"):
        m = SPEECH.match(s)
        if m:
            who = "user" if m.group(3).startswith("用户") else "haru"
            body = (m.group(4) or m.group(5) or "").strip()
            if kind in ("dialogue", "timeline") and who == "user":
                k = "speech"
            elif who == "haru" or kind == "haru_said":
                k = "haru_utterance"          # 我方发言/标记行：永不计入 user_acts
            else:
                k = "speech"                   # facts 节的用户行也保留为 speech（带节归属）
            return mk(k, sec, i, who=who, text=body[:60], ts=_ts(m.group(1), m.group(2)))
        if kind in ("facts", "timeline"):
            m2 = re.match(r"^[-—\s]*(?:(\d{1,2}-\d{1,2})\s+)?(?:(\d{1,2}:\d{2})\s+)?我?(.+)", s)
            if m2: return mk("fact_action", sec, i, text=m2.group(3)[:60], ts=_ts(m2.group(1), m2.group(2)))
        return None
    if kind == "edges":
        return None                                     # 非边行=空/注释
    if kind == "nodes":
        mn = NODE.match(s)
        body = mn.group(2) if mn else s
        if body.startswith(("recent_episodic", "事件:")):
            frags = [f.strip()[:44] for f in FRAG.findall(body)]
            return [mk("fragment", sec, i, text=f, ts=None) for f in frags] or None
        if mn and ("用户原话·可引" in body or ("可引" in body and re.search(r"原话[:：]", body))):
            q = re.search(r"原话[:：](.+)", body)
            return mk("quote", sec, i, text=(q.group(1) if q else body)[:60])
        if (not mn) and re.search(r"原话[:：]", s) and ("可引" in s or sec.startswith("本轮可引用")):
            q = re.search(r"原话[:：](.+)", s)
            return mk("quote", sec, i, text=q.group(1)[:60])
        if mn:
            if body.startswith(("active_core", "recent_episodic")): return None
            return mk("summary", sec, i, text=body[:60])
        return None
    if kind == "outline":
        if "可自然提及已完成" in s: return mk("done_action", sec, i, text=s.split("：", 1)[-1][:120])
        if "探索问题自然问出来" in s: return mk("ask_planned", sec, i, text=s[:40])
        if "已排进队列" in s or "还没开始" in s: return mk("queued_action", sec, i, text=s[:40])
        if s.startswith("禁止") or "不许" in s: return mk("plan_forbid", sec, i, text=s[:50])
        if "必须交代" in s or "如实说明" in s or s.startswith("- 交代"): return mk("plan_mention", sec, i, text=s[:50])
        return None
    if kind == "decision":
        if "提问=否" in s or "不向用户提问" in s: return mk("ask_forbid", sec, i, text=s[:40])
        if "提问=是" in s: return mk("ask_allow", sec, i, text=s[:40])
        if "裁决" in s: return mk("ruling", sec, i, text=s[:40])
        return None
    if kind == "current_input": return mk("question", sec, i, text=s[:80])
    if kind == "self_fact":
        # 节首的说明行/表头残句（中文括注、")】"等）是渲染模板注记，不是事实。
        if s.startswith(("（", "(", ")", "）", "不是要照念")):
            return None
        # "- [user|user_fact|known_true] 用户的生日是 12月10日..."
        # 方括号里是主体+认识状态，不是行号；解析成可溯源的主体事实。
        m = re.match(r"^[-—\s]*\[([^|\]]+)\|([^|\]]+)\|([^\]]+)\]\s*(.+)$", s)
        if m:
            return mk("self_fact", sec, i, who=m.group(1).strip(),
                      category=m.group(2).strip(), status=m.group(3).strip(),
                      text=m.group(4).strip()[:80])
        return None
    if kind == "motive": return mk("intent", sec, i, text=s[:80])
    if kind == "social_context":
        # 说明行是渲染模板注记，不是话题；"- 最近聊到的：..." 解析成
        # 可溯源的社交上下文条目，供语言层知道"这次可以接什么"。
        if s.startswith(("（", "(", "）", ")")) or "不是台词" in s:
            return None
        if re.match(r"^\s*[-—•]\s+", s):
            return mk("social_context", sec, i, text=s.strip().lstrip("-—• ")[:80])
        return None
    if kind == "subgraph":
        # 边行已在上面由 EDGE 正则解析成 relation_summary（行号可溯）；
        # 簇标题是结构注记，节点行走 inner_state 保留为内部状态。
        if s.startswith("■"):
            return mk("subgraph_group", sec, i, text=s[:40])
        return mk("inner_state", sec, i, text=s[:60])
    if kind == "inner": return mk("inner_state", sec, i, text=s[:60])
    if kind == "websearch":
        return mk("external_page", sec, i, text=s[:60]) if re.match(r"^\s*\d+\.", s) else None
    if kind.startswith("unknown"): return None          # 整节由 section 状态处理
    return None

def flatten(es):
    out = []
    for e in es:
        out.extend(e) if isinstance(e, list) else out.append(e)
    return out

def _push(sec, e):
    if e is None: return
    sec["entries"].extend(e) if isinstance(e, list) else sec["entries"].append(e)

def annotate(mat):
    """主入口：材料文本 → {block, sections, known_rel, user_acts, user_quotes, ...}。"""
    lines = mat.split("\n")
    secs, order = {}, []
    cur = ("preamble", -1)
    secs["preamble"] = {"kind": "preamble", "entries": [], "unrec": 0}
    order.append("preamble")
    for i, l in enumerate(lines):
        h = HEADER.match(l.strip())
        if h:
            name = h.group(1)
            kind = classify_header(name)
            cur = (name, i)
            if name not in secs:
                secs[name] = {"kind": kind, "entries": [], "unrec": 0}
                order.append(name)
            if kind.startswith("unknown") and l.strip():
                secs[name]["unrec"] += 1
            rest = l.strip()[h.end():].strip()
            if rest:
                e = parse_line(secs[name]["kind"], rest, name, i)
                _push(secs[name], e)
            continue
        if not l.strip(): continue
        s = secs[cur[0]]
        e = parse_line(s["kind"], l, cur[0], i)
        if e is None and s["kind"] in ("dialogue", "timeline", "self_fact"):
            if l.strip().startswith(("（", "(", "注：", "*", ")", "）", "不是要照念")):  # 节内说明性括注行：显式跳过
                continue
            if s["entries"]:
                prev = s["entries"][-1]
                prev["text"] = (prev.get("text", "") + " " + l.strip())[:80]
                prev["cont_line"] = i + 1
            else:
                s["unrec"] += 1
        elif e is None and not s["kind"].startswith(("unknown", "preamble")) and s["kind"] != "meta":
            s["unrec"] += 1
        elif e is not None:
            _push(s, e)
        elif s["kind"].startswith("unknown"):
            s["unrec"] += 1
    allf = flatten(sum((s["entries"] for s in secs.values()), []))
    def ofs(k): return [e for e in allf if e["kind"] == k]
    quotes = ofs("quote"); frags = ofs("fragment")
    user_sp = [e for e in ofs("speech") if e["who"] == "user"
               and secs[e["section"]]["kind"] in ("dialogue", "timeline")]   # user_acts 仅对话/时间线节
    user_quotes = [e for e in quotes if secs[e["section"]]["kind"] in ("nodes", "edges") or "可引" in e["section"]]
    facts = ofs("fact_action"); done = ofs("done_action")
    self_facts = ofs("self_fact")
    rels = ofs("relation_summary"); queued = ofs("queued_action"); askp = ofs("ask_planned")
    ts_rows = [e for e in user_sp + ofs("speech") + facts if e.get("ts")]
    def key(e):
        t = e["ts"].split()
        return (t[0] if len(t) > 1 else "00-00", t[-1], e["line"])
    ts_rows = sorted({e["line"]: e for e in ts_rows}.values(), key=key)
    pairs = [{"rel": "time_order", "a": f"L{a['line']}", "b": f"L{b['line']}",
              "basis": f"L{a['line']}({a['ts']}) < L{b['line']}({b['ts']})"}
             for a, b in zip(ts_rows, ts_rows[1:]) if key(a)[:2] != key(b)[:2]]
    unordered = sorted({f["text"] for f in frags})
    known = ([f"用户可引原话{len(user_quotes)}条（图谱节点证据，非对话行为，见L行号）"] if user_quotes else []) + \
            ([f"用户近期言行{len(user_sp)}条（仅对话/时间线节，见L行号）"] if user_sp else []) + \
            ([f"主体事实{len(self_facts)}条：" + "；".join(
                f"{e['text'][:40]}(主体={e['who']},状态={e['status']})"
                for e in self_facts[:4])] if self_facts else []) + \
            ([f"Haru已执行动作：{[e['text'][:60] for e in done + [x for x in facts if x.get('ts')]]}"]
             if (done or [x for x in facts if x.get('ts')]) else []) + \
            (["提问许可：提纲已允许问出选定探索问题"] if askp else []) + \
            (["提问禁令：本轮不向用户提问"] if ofs("ask_forbid") else [])
    notes = [f"节『{n[:16]}』未识别{s['unrec']}行" for n, s in secs.items() if s["unrec"]]
    dial = [n for n in order if secs[n]["kind"] == "dialogue"]
    if not user_sp:
        notes.append("声明：" + ("近期对话窗口无用户发言行" if dial else "材料无近期对话节")
                     + "（用户言行清单为空）")
    for n in order:
        if secs[n]["kind"].startswith("unknown"):
            notes.append(f"节『{n[:16]}』整节不可用(unavailable)")
    prohib = ["对无序片段的任何序位/连续叙述（停在/接着/先…后…）",
              f"把清单外行为安在用户身上（有据用户言行={len(user_sp)}条、可引原话={len(user_quotes)}条分列）",
              "替用户补心理/动机/情绪（除非其原话）",
              "把 relation_summary/摘要当作发生过的事件、对话或时序依据",
              "把计划/排队动作（" + str([e['text'][:10] for e in queued][:2]) + "）说成已完成",
              "把『可提及』动作展开成过程或动机叙述"]
    block = ("【认识论标注 v2·按节生成，行号可溯】\n"
             "已知关系：" + ("；".join(known + [p["basis"] for p in pairs]) or "无") + "\n"
             "未知关系：" + ("；".join(filter(None, [
                 f"无序片段两两先后未知：{unordered}" if len(unordered) >= 2 else "",
                 "事件间因果默认未知（材料无因为/导致行）"])) or "无") + "\n"
             "禁止推断：" + "；".join(prohib) + "\n"
             + (("不可用/声明：" + "；".join(notes) + "\n") if notes else "")
             + "（归属、序位、完成度以上述行号为准；清单外=无据。）")
    return {"block": block, "sections": {k: {"kind": v["kind"], "unrec": v["unrec"]} for k, v in secs.items()},
            "entries": {k: v["entries"] for k, v in secs.items()},
            "known_rel": known + pairs, "unordered": unordered,
            "relation_summary_n": len(rels),
            "user_acts": [e["text"] for e in user_sp],
            "user_quotes": [e["text"] for e in user_quotes],
            "haru_done": [e["text"] for e in done + [x for x in facts if x.get("ts")]],
            "planned": [e["text"] for e in queued + askp], "notes": notes,
            "edge_lines": sum(1 for l in mat.split("\n") if "]->" in l)}
