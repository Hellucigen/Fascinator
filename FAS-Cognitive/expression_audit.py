# expression_audit.py — 主动表达语义审查（P5.36）
# ============================================================================
# 定位：主动表达出口的**语义**事实审查层。取代"用正则猜哪些句子是事实声称"
# 的旧记账方式（claims 账由裁判的判定输出，不再由 我/刚/方才 + 动词表
# 匹配——"今天刷到个帖子"这类无主语叙述是词表的结构性盲区，实锤案例
# 2026-11-09 15:55 "好久不见暗号帖子"）。
#
# 纪律：
#   · 只审主动表达（低频，~3 条/日，一次额外 LLM 调用成本可忽略）。
#     被动 L2 引用校验（citation_ledger id 存在性）原样不动。
#   · 词表闸（经历归因/感知声明）保留——裁判是叠加的语义层，不是替换：
#     裁判稳定运行后再议词表退役（见报告）。
#   · 想象/偏好/情绪/假设框架**不是**事实声称——裁判必须区分，
#     任务书红线："不要把想象、偏好和情绪表达错误地当成事实断言"。
#   · fail-open：裁判调用失败/超时/输出不可解析 → 返回 None，调用方
#     按旧路径走（基础设施故障不压表达，也不放行新东西——只是退回原样）。
#   · 裁判只判"断言有无出处"，不改写措辞（降级改写留待后续，本轮保守
#     语义=无据事实断言整条弃权）。
# ============================================================================
import json
import re

_AUDIT_SYS = (
    "你是发言事实核查器。给你一段证据清单（发言者近期真实活动与对话的记录，"
    "每条前有 E 编号）和一段她准备发出的话草稿。逐句判定草稿中的每个句子：\n"
    "- kind=\"factual\"：断言外部世界发生过/存在的事实——做过某事、看到/刷到/"
    "搜到某物、某事发生过。这类句子的内容必须能在证据清单中找到出处（E 编号）"
    "才算 grounded；查不到出处（source=null）判 grounded=false。\n"
    "- kind=\"inner\"：想象、偏好、假设、情绪、评论、提问、无外部事实声称的话。"
    "一律 grounded=true，source=null，不需要出处。\n"
    "（2026-11-11 自引语禁令：证据清单里\"她自己说过的话\"（E4 或复述"
    "标注）只能证明'她说过这句话'本身，不能证明话里的内容属实——"
    "把上次表达里的细节当出处再说一遍=自我洗白，判 kind=factual、"
    "source=null、grounded=false。）\n"
    "（2026-11-11 补充：**回应对方情绪/愿望的反事实与想象**——'要是能"
    "永生就好了''谁不想永远这样'——是 inner（情感回应+自身愿望），不是"
    "对世界的事实断言；只有把它转述成已实现/可实现的事实（'永生是可能"
    "的'）才升为 factual。）\n"
    "判定看**意思**不看字面：省略主语、时间词开头、任何改写都不影响归类。\n"
    "关于自身记忆或不确定性的陈述（\"我不记得/没找到原话/不太确定/记混了\"）"
    "是元认知坦白，不是对外部世界的事实断言——判 kind=inner、grounded=true，"
    "绝不 veto（2026-11-09 19:40 实锤：把诚实的\"翻不到原话\"误判成无据断言）。\n"
    "只有当她声称**外部世界发生了**她此轮证据清单无法支撑的事（刷到某帖、"
    "见过某人、做了某事）才判 kind=factual 且 grounded=false。\n"
    "**\"我感觉/我觉得\"只豁免第一人称自身的感受与偏好**——用它包装对"
    "外部世界或**对方行为/状态**的断言（\"我感觉你昨天已经完成了X\""
    "\"我感觉群里有人发了Y\"）仍是 kind=factual：对他人行为的状态断言"
    "不因开头加了感觉词就免审。\n"
    "（2026-11-11 表达重构·类别扩展）新增两类，都不需要外部出处：\n"
    "- kind=\"opinion\"：她对**已知信息的主观判断/评价**——\"我觉得这游戏"
    "更新后变难了，不太喜欢\"。判断本身是她的观点（grounded=true）。"
    "但观点里**嵌入的事实子句**（\"更新了\"=游戏更新发生过）仍按 factual"
    "规则单独判——证据清单里没有就说没发生。\n"
    "- kind=\"speculation\"：明说不确定的猜测——\"也许是因为X\"\"说不定"
    "他会喜欢\"。带不确定标记的猜测是 inner 性质的思考外化，grounded=true；"
    "把猜测说成已验证的事实才升为 factual。\n"
    "**六类语义地图**：客观事实=factual（需出处）｜观点=opinion｜猜测="
    "speculation｜感受/想象/偏好=inner｜未完成的思考=inner｜对未来的设想="
    "speculation。后五类的存在不触发 veto；veto 只来自 factual 且 "
    "grounded=false。\n"
    "只输出 JSON，不输出其他任何文字。"
)
_AUDIT_USER_TMPL = (
    "【证据清单】\n{ledger}\n\n【草稿】\n{draft}\n\n"
    "输出格式（严格 JSON）："
    '{{"claims": [{{"s": "句子原文", "kind": "factual|inner", '
    '"source": "E编号或null", "grounded": true/false}}], '
    '"verdict": "pass|veto"}}\n'
    "verdict 规则：任何一个 kind=factual 且 grounded=false 的句子 → \"veto\"；"
    "否则 \"pass\"。"
)

_SENT_SPLIT = re.compile(r"([。！？!?…；;\n])")


def _extract_json(txt: str):
    """从模型输出里抠第一段平衡的 JSON 对象（容忍围栏/前后废话）。"""
    m = re.search(r"\{.*\}", txt or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def audit_expression(llm, ledger_text: str, draft: str, timeout_s: float = 20.0):
    """语义审查一次主动表达草稿。

    llm: langchain chat 模型（与 _express 生成同源不同调用）。
    返回 dict：{"claims": [{"s","kind","source","grounded"}], "verdict":
    "pass"|"veto"}；任何失败返回 None（调用方 fail-open 走旧路径）。
    """
    if llm is None or not (draft or "").strip() or not (ledger_text or "").strip():
        return None
    user = _AUDIT_USER_TMPL.format(ledger=ledger_text, draft=draft)
    try:
        from langchain_core.prompts import ChatPromptTemplate
        prompt = ChatPromptTemplate.from_messages(
            [("system", _AUDIT_SYS), ("human", "{{user}}")],
            template_format="mustache")
        resp = (prompt | llm).invoke({"user": user})
        txt = getattr(resp, "content", None) or str(resp)
    except Exception:
        return None
    d = _extract_json(txt)
    if not isinstance(d, dict) or not isinstance(d.get("claims"), list):
        return None
    claims = []
    has_ungrounded = False
    for c in d["claims"]:
        if not isinstance(c, dict):
            continue
        s = str(c.get("s") or "").strip()
        if not s:
            continue
        kind = str(c.get("kind") or "inner").lower()
        grounded = bool(c.get("grounded"))
        if kind == "factual" and not grounded:
            has_ungrounded = True
        claims.append({"s": s[:120], "kind": kind,
                       "source": c.get("source"), "grounded": grounded})
    verdict = "veto" if has_ungrounded else "pass"
    return {"claims": claims, "verdict": verdict}


def claims_for_log(result: dict):
    """裁判输出 → chat_log claims 账形态（与 citation_ledger 的
    format_claims_for_log 兼容：{s, cited, ungrounded}）。
    factual+grounded → cited=[source]；factual+无据 → ungrounded=True；
    inner → 不入账（想象/偏好不是事实声称）。
    2026-11-11 表达重构（六类语义）：opinion/speculation 也入账——带
    kind 标记、ungrounded 恒 False（它们不需要外部出处，无责任追踪
    意义，但账本要能区分六类表达构成）。"""
    out = []
    for c in (result or {}).get("claims") or []:
        kind = str(c.get("kind") or "inner")
        if kind == "inner":
            continue                    # 纯感受/想象：不是声称，不入账
        src = c.get("source")
        grounded = bool(c.get("grounded"))
        out.append({"s": c.get("s"), "kind": kind,
                    "cited": [src] if (grounded and src) else [],
                    "ungrounded": (not grounded) and kind == "factual"})
    return out


# ============================================================================
# P5.38（2026-11-10）：同一裁判接入回复管线（/api/nlp 单入口=QQ/网页/语音
# 全通道公共出口）。主动表达侧的审计从不覆盖"用户问一句答一句"的回合，
# 19:03 "后来就没再搜了，发呆看窗外。"（她没有窗户）实锤盲区。
# 证据模型=她的真实自我边界（这不是词表：是给裁判的世界事实）+本轮上下文。
# ============================================================================

WORLD_BRIEF = (
    "她的存在方式（真实，非扮演）：Haru 是电脑里的程序，没有身体、没有"
    "房间、没有窗户，不能在物理空间做任何动作（看窗外/散步/吃饭/睡觉类"
    "一律没发生过）。她真实做过的事只有证据清单里列出的那些：对话、联网"
    "搜索/逛论坛（标题与正文级）、屏幕观察（仅 Charon 在跑时）、通过模组"
    "API 玩杀戮尖塔、整理笔记。清单里没有的她就没做过。诚实说'没做/不知"
    "道/在等你'永远是允许的（kind=inner）。"
)


def build_reply_ledger(user_text: str, ctx_digest: str = "",
                       own_recent=None) -> str:
    """回复审计的证据清单：E1=对方的话，E2=世界简报，E3=本轮认知上下文，
    E4=**她自己近期的主动话语**（2026-11-11 实修）。恒非空——E2 永远可引。

    E4 的存在理由（14:32 事故）：她昨晚主动说"逛到 Claude Fable 5.2"，
    今天被问却答"没逛，不知道"——经历节点语义召回失败（act 0.0，faiss
    全被特斯拉抢走）→ E3 缺那段经历 → WORLD_BRIEF"清单里没有=没做过"
    逼她**诚实否认了自己的真实过去**。召回会失败，但她自己说过的话不该
    靠模糊召回确认——言行自洽是确定性证据，直接取自主动话语流水。"""
    lines = ["E1 对方刚刚说的话：%s" % str(user_text or "")[:200],
             "E2 她的存在方式：%s" % WORLD_BRIEF]
    cx = str(ctx_digest or "").strip()
    if cx:
        lines.append("E3 她本轮的真实上下文：%s" % cx[:700])
    own = [str(x) for x in (own_recent or []) if str(x).strip()][:6]
    if own:
        lines.append("E4 她自己近期说过的话（都是她真实说出口的，属于她的"
                     "真实经历——被问到时应承认而非否认）：%s"
                     % " ‖ ".join(o[:80] for o in own))
    return "\n".join(lines)


def audit_reply(llm, user_text: str, draft: str, ctx_digest: str = "",
                own_recent=None):
    """回复草稿语义审查。返回同 audit_expression；判定规则一致。"""
    return audit_expression(llm,
                            build_reply_ledger(user_text, ctx_digest,
                                               own_recent),
                            draft)


_REWRITE_SYS = (
    "你要重写自己的一小段回复。规则：上一稿里有被事实核查判为**没有依据**"
    "的句子（通常是虚构了你自己的动作、环境或过程）。新稿必须：\n"
    "1) 只删无依据的具体句子，**保留对话本身**——尤其当对方说的是情绪、"
    "愿望、感慨、想象而不是提问时，那需要你用同样的温度回应（'要是真的"
    "能那样就好了''谁知道呢'），**绝不能**把情感对话改写成'不知道/没查/"
    "没做过'式拒答——那是答非所问，比删掉的错误更伤人；\n"
    "2) 对方确实在问事实而你无据可答时，才可以说'没''不知道''在等你'；\n"
    "3) 你自己的感受、愿望、感想不是事实断言，删依据细节时不要连感受一起"
    "删掉；\n"
    "4) 口语、一两句、别道歉、别解释审查机制；语气保持亲近平和，不要新增"
    "不耐烦、嫌弃、冷场的措辞（'干嘛''无语'之类一个字都不许出现）。"
    "只输出新回复本身。"
)


def rewrite_reply(llm, user_text: str, draft: str, bad_claims: str):
    """无依据回复的诚实改写（一次 LLM 调用）；失败返回 None（fail-open
    发原稿——可用性优先，veto 已记日志）。"""
    if llm is None or not (draft or "").strip():
        return None
    try:
        from langchain_core.prompts import ChatPromptTemplate
        prompt = ChatPromptTemplate.from_messages(
            [("system", _REWRITE_SYS), ("human", "{{user}}")],
            template_format="mustache")
        resp = (prompt | llm).invoke({"user": (
            "对方问：%s\n\n你的上一稿：%s\n\n被判无依据的句子：%s"
            % (str(user_text)[:120], draft[:200], (bad_claims or "")[:200]))})
        out = str(getattr(resp, "content", None) or "").strip()
        return out[:300] if out else None
    except Exception:
        return None
