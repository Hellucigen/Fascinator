# dump_conversation_logic.py — 生成"整个对话逻辑 + 各 prompt 原文"人工审核文档
#
# 为什么用脚本生成而不是手写：prompt 原文必须与运行时**逐字一致**。手写转述
# 会漂（模板是拼接出来的：FAS_IDENTITY + 术语 + 任务 + 证据规则 + 输出格式）。
# 本脚本直接读运行时的真值：
#   · prompt_templates 的全部模板常量（解析后的最终字符串）
#   · logs/prompt_capture.jsonl 里**最近一次真实发出**的 system+user 全文
#     （这才是模型真正看到的东西，含所有条件注入段）
#   · continuous_cognition 的接地闸配置现值
# 运行：E:/Miniforge.envs/Fascinator/python.exe -X utf8 scripts/dump_conversation_logic.py
import io
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "FAS-Cognitive"))
OUT = os.path.join(_ROOT, "docs", "P513_CONVERSATION_LOGIC_AND_PROMPTS_2026-11-02.md")

NARRATIVE = r"""# Haru 现在的整个对话逻辑 + 各 Prompt 原文（P5.13，2026-11-02）

> 用途：人工审核。本文分四部分——① 对话全链路（入站被动 / 出站主动）；
> ② 出口闸门有序清单（含本次新增的经历/归因硬闸）；③ 全部 system prompt
> 模板**原文**（运行时解析后的最终字符串，非手写转述）；④ 最近一次真实
> 发给模型的 system+user **逐字全文**（含所有条件注入段落）。
>
> 生成方式：`scripts/dump_conversation_logic.py`。③④ 由脚本从运行真值导出，
> 与磁盘上的代码/日志一致；①② 是逻辑说明，行号已逐条 grep 复核。

---

## 一、对话全链路

### 1. 入站（他对你说话 → 你回答）

| # | 环节 | 位置 | 说明 |
|---|---|---|---|
| 1 | QQ 私聊消息落到 NapCat | 外部：`E:\Project\qq-bot-runtime\start_napcat_v4.ps1` | NapCat 的 httpServer=`fas-api :3000`，httpClients 里 `fas-events → http://127.0.0.1:5000/api/qq/events` |
| 2 | OneBot 事件推给 FAS | [app.py:8461](file:///E:/Project/FAS-Companion/app.py#L8461) `POST /api/qq/events` | 只收私聊；自己发的消息标 `kind="self"` |
| 3 | 入队 | [FAS-Cognitive/qq_channel.py:109-141](file:///E:/Project/FAS-Companion/FAS-Cognitive/qq_channel.py#L109) `QQChannel.on_event()` | 进 `_inbox` deque；`fetch()` 排空 |
| 4 | 合批与优先级 | [FAS-Cognitive/conversation_channel.py:164-343](file:///E:/Project/FAS-Companion/FAS-Cognitive/conversation_channel.py#L164) | 防抖合并（连发并一条）、self 回环过滤、陈旧消息丢弃 |
| 5 | 回合执行 | `ChannelHub._run_turn()` → `turn_runner` | 回合制，不并发抢答 |
| 6 | 回到主管道 | [app.py:2504](file:///E:/Project/FAS-Companion/app.py#L2504) `_channel_turn_runner()` → [app.py:4340](file:///E:/Project/FAS-Companion/app.py#L4340) `process_nlp()` | Flask test_client 内部自调，走与网页同一套主管道；期间 `cc.set_busy(True)` 让主动认知静默 |
| 7 | 交流决策（**零 LLM**） | [app.py:6182](file:///E:/Project/FAS-Companion/app.py#L6182) `dialogue_decide(...)` | 四分支：respond / silence / explore_ask / explore_search。要不要说话、要不要提问由认知层裁决，语言模型不许翻案 |
| 8 | 认知材料 | [app.py:6384-6390](file:///E:/Project/FAS-Companion/app.py#L6384) `render_cognitive_state(..., life_events=cc._life_events())` | 被动切片；**`said_recent=None`**——主动防复述账本不约束被动回答（被动回声由 12/13 步的运行期闸兜底） |
| 9 | 语境编译 | [app.py:6417-6466](file:///E:/Project/FAS-Companion/app.py#L6417) `build_cognitive_context(...)` → [app.py:6552](file:///E:/Project/FAS-Companion/app.py#L6552) `compile_for_language(path="L1")` | 结构化分区（心情/世界状态/证据/提纲/约束） |
| 10 | L1 短答 | [app.py:6562](file:///E:/Project/FAS-Companion/app.py#L6562) `nlp.answer_short(...)`，purpose=`response_generation_L1` | 装配见 [nlp_processor.py:671-751](file:///E:/Project/FAS-Companion/nlp_processor.py#L671) |
| 11 | L1 回声检测 | [app.py:6568-6609](file:///E:/Project/FAS-Companion/app.py#L6568) | 发现自己刚说过同样的话 → 升级 L2 重答 |
| 12 | L2 长答 | [app.py:6712](file:///E:/Project/FAS-Companion/app.py#L6712) `compile_for_language(path="L2")` → [app.py:6730](file:///E:/Project/FAS-Companion/app.py#L6730) `nlp.answer_question(...)`，purpose=`response_generation` | 装配见 [nlp_processor.py:1183-1658](file:///E:/Project/FAS-Companion/nlp_processor.py#L1183) |
| 13 | L2 回声闸 + 重答一次 | [app.py:6750-6796](file:///E:/Project/FAS-Companion/app.py#L6750) | 复答时追加一句硬约束："这句回复你上一轮已经原样说过——不要复述旧话，直接回答此刻问的问题" |
| 14 | 出口闸（被动） | [nlp_processor.py:1180](file:///E:/Project/FAS-Companion/nlp_processor.py#L1180) `_strip_unsupported_user_quotes` → [nlp_processor.py:1181-1188](file:///E:/Project/FAS-Companion/nlp_processor.py#L1181) `grounding_filter`（本次新增） | ①没有出处的"你说X"整句摘除；②无据的"我做过X/我没做过X/你提过X"逐句摘除（**回答路径不静默，只摘句**） |
| 15 | 送达 | `ChannelHub._deliver()` → [FAS-Cognitive/qq_channel.py:158-220](file:///E:/Project/FAS-Companion/FAS-Cognitive/qq_channel.py#L158) `QQChannel.send()` | 去 Markdown、QQ 上限 300 字、好友白名单把关、120s 同文物理去重，最后 `/send_private_msg` |
| 16 | 记账 | `chat_log` + 说话台账 + 时间轴 | 供下一轮的真实材料（第 8 步的 `raw_dialog` / `life_events`） |

补充：图片/语音等混合输入在 [app.py:4386-4404](file:///E:/Project/FAS-Companion/app.py#L4386) 走视觉/音频转写后以文字注入 `【用户附带的图片内容（视觉理解）】`；`explore_ask` 分支 [app.py:6481-6510](file:///E:/Project/FAS-Companion/app.py#L6481) 走好奇提问模板；`explore_search` 分支 [app.py:6515-6537](file:///E:/Project/FAS-Companion/app.py#L6515) 先检索再答。

### 2. 出站（没人说话，你自己想开口）

源头是持续认知循环 `ContinuousCognition`（tick=2.5s，pulse_every=4）。**全链路只有 1 次 LLM 调用**，发生在 `_express` 里；"要不要说"由程序判定，不问模型。

| # | 环节 | 位置 |
|---|---|---|
| 1 | 念头形成/竞争（同 basis 孪生抑制 P-c） | [FAS-Cognitive/continuous_cognition.py:940-1052](file:///E:/Project/FAS-Companion/FAS-Cognitive/continuous_cognition.py#L940) `_recently_settled_twin`（600s 窗、Jaccard≥0.6、承诺豁免） |
| 2 | 候选筛选 | `continuous_cognition.py:1130` `_expression_candidates()` |
| 3 | 价值评估 v1 | `continuous_cognition.py:1281-1409` `_evaluate_expression()`（冷却、兴趣让位、闸门、承诺） |
| 4 | 判定 v2（express/defer/suppress） | `continuous_cognition.py:2015-2138` `_evaluate_expression_v2()`：纯枢纽前置 P-a → 小时限速 → 近窗重复 → 无新命题 → 询问无据 → 资格 → 欠账优先 |
| 5 | 表达 | `continuous_cognition.py:2805+` `_express(ci)`，purpose=`proactive_expression`（唯一一次调用） |
| 6 | 投递 | 成功 → `status=expressed` + `_queue`（网页）+ `channels[].deliver(Utterance(origin="proactive"))`（QQ 镜像/桌面）→ `_propose_communicate` 登记为动作 |
| 7 | 回执 | `note_delivery()`：真送达才 `delivered` 并结算承诺；失败进 `say_failed/pending_retry`，下拍重试 |

QQ 镜像边界：`qq_channel.py:26-36` `mirror_should_deliver()` **只允许 `origin="proactive"`** 进 QQ，被动回答不从这条路径重复发（防双发）。

---

## 二、出口闸门有序清单（`_express` 内从先到后）

| 序 | 闸 | 命中后果 | 位置 |
|---|---|---|---|
| 1 | 预算闸 | 本拍不评估 | `continuous_cognition.py:2807-2811` |
| 2 | 材料指纹去重（P-b，pre-LLM） | 同材料弃权窗内不重烧 | `continuous_cognition.py:2836-2845` |
| 3 | 同指纹连败指数退避 + 供应商熔断 | 暂停主动通道（**不碰用户发起的对话**） | `continuous_cognition.py:2846-2858`、`llm_provider.py:195-210` |
| 4 | LLM 调用失败/空产出 | 登记失败账（≠弃权），CI 保留 | `continuous_cognition.py:2877-2905` |
| 5 | 截断/残句闸 | 弃权；同材料≥3 次才终态废弃 | `continuous_cognition.py:2907-2930` |
| 6 | 回声闸（对已说出口的话） | 弃权；逐字命中才结算承诺欠账 | `continuous_cognition.py:2933-2977` |
| 7 | NO_SPEAK 哨兵 | 终态废弃（来源无具体话题） | `continuous_cognition.py:2978-2995` |
| 8 | 感知声明硬校验（模态分家） | 废弃 + `hallucination_flag=perception_claim_no_evidence` | `continuous_cognition.py:2996-3015` |
| 9 | **经历/归因硬校验（本次新增）** | 弃权（不投递、不盖 expressed、CI 保留）；同念头累计 `grounding_miss_max=3` 次才废弃并记 flag | `continuous_cognition.py:3012-3052`，判据 `_grounding_hit` / `_grounding_sentence_hit` |
| 10 | 念头级语义去重/反刍闸 | 弃权 + 冷却 | `continuous_cognition.py:3050-3079` |
| 11 | 输出洗名 `redact_internal_state_names` | 机制名不进用户眼睛 | `continuous_cognition.py:3107`、`3891-3902` |
| 12 | 出处闸 `strip_unsupported_user_quotes` | 无出处引语摘除 | `continuous_cognition.py:3112-3132` |

第 9 闸的三条判据（全部按语言面，零主题特判、零新 LLM 调用）：

- **归因**：`你…提过/说过/讲到…` 句里的引号内容必须在用户原话里字面存在（否则 `user_quote_not_spoken`）；无引号且回溯窗内用户没说过话 → `user_spoke_never`；否则要求与用户原话的话题字面复用率 ≥ `grounding_overlap`（否则 `user_attribution_unmatched`）。
- **正向经历**（`V+了/过/完`）：句内每个 ≥3 字母的外文词都必须在真实行动记录里出现；引号宾语必须在行动或用户材料里；**具体**（带数量/时长/引号）的完成句还必须有单条真实记录的字面复用率达标 → 否则 `experience_unrecorded`。愿望/假设（要是/如果/下次/打算…）、内部经历（脑子里/回忆/梦里…）、无具体所指的泛化句一律放行。
- **负向经历**（`没玩过X/什么都没做`）：只有当真实记录里**确有**可对应条目时才判矛盾 → `experience_denied_but_recorded`。账本没登记时既不判"做过"也不判"没做过"（与事实底段措辞一致：未记录 ≠ 没发生）。

真实行动记录的来源（这是本次修复的另一半——以前"她今天到底看过什么"在账本里是空的）：
时间轴 ACTION 事件 + `living_ledger` 台账标题 + 图谱 `activity_experience`（脑内活动，40min 窗）+ **`action_history.jsonl` 非对话执行行（成功与失败都列，失败标注"（没成功）"）** + **`activities_state.json` 各活动最近对象（含浏览去重后不入图的那类标题）**。后两者由装配层注入路径（[app.py:2338-2350](file:///E:/Project/FAS-Companion/app.py#L2338)），浏览标题的落盘补记在 [activities.py:648-665](file:///E:/Project/FAS-Companion/activities.py#L648)。

---

## 三、Prompt 模板原文（运行时解析后的最终字符串）

以下由脚本从 `prompt_templates.py` 直接取值打印，`FAS_IDENTITY`/`TERMINOLOGY`/`_EVIDENCE_TIME_RULES`/`_PLAIN_TALK_RULES`/`_EXPERIENCE_GROUNDING`/`OUTPUT_*` 都是被拼接的共享片段，组合关系见每节标题下的说明。

"""

GATE_CFG = r"""

---

## 四、真实发出的 prompt 全文（最近一次捕获）

`logs/prompt_capture.jsonl` 逐条记录每次真实调用的 `branch/system/user`。下面取
每个分支**最近一次**的全文——这就是她此刻看到的全部材料（含所有条件注入段）。
"""


def dump_templates():
    import prompt_templates as pt
    keys = [
        ("FAS_IDENTITY", "共享身份声明——除 PROACTIVE_EXPRESS 外所有模板的开头"),
        ("TERMINOLOGY", "统一术语表"),
        ("COGNITIVE_CLASSIFICATION", "认知分类体系（言外行为/对话行为/回应期待/记忆分类）"),
        ("OUTPUT_JSON", "输出格式约束（JSON）"),
        ("OUTPUT_TEXT", "输出格式约束（纯文本）"),
        ("_EVIDENCE_TIME_RULES", "共享片段：时间与证据边界（拼入 ANSWER_SHORT、ANSWER_GENERATE）"),
        ("_PLAIN_TALK_RULES", "共享片段：就事论事语风（拼入 ANSWER_GENERATE、PROACTIVE_EXPRESS）"),
        ("_EXPERIENCE_GROUNDING", "共享片段：经历归属（拼入 PROACTIVE_EXPRESS）"),
        ("NLP_PARSE", "被动回合·图谱解析 system（=FAS_IDENTITY+TERMINOLOGY+任务+分类+OUTPUT_JSON）"),
        ("PARSE_FAST", "短输入的轻量解析 system"),
        ("INTENTION_EXTRACT", "复杂指令的意图分解 system"),
        ("ANSWER_SHORT", "被动回合·L1 短答 system（=FAS_IDENTITY+任务+_EVIDENCE_TIME_RULES+OUTPUT_TEXT）"),
        ("ANSWER_GENERATE", "被动回合·L2 回答 system（=FAS_IDENTITY+任务+_PLAIN_TALK_RULES+_EVIDENCE_TIME_RULES+OUTPUT_TEXT）"),
        ("PROACTIVE_EXPRESS", "主动说话·唯一 system（persona 定义在此；+_PLAIN_TALK_RULES+_EXPERIENCE_GROUNDING+OUTPUT_TEXT）"),
        ("THOUGHT", "内部自由思考 system"),
        ("CURIOSITY_QUESTION", "好奇提问 system"),
        ("NARRATIVE_EXTRACT", "叙事/自传记忆抽取 system"),
        ("MEMORY_EXTRACT", "记忆抽取 system"),
        ("CONCEPT_EXPAND", "概念扩充 system"),
        ("REFLECTION_SUMMARY", "反思总结 system（已注册，生产未见调用点——待人工确认）"),
        ("REFLECTION_ANALYSIS", "反思分析 system"),
        ("FILE_ACTION_EXTRACT", "文件动作抽取 system"),
        ("GOAL_PARSE", "任务循环目标解析 system（英文）"),
        ("READER_EXTRACT", "读书抽取 system（英文）"),
        ("ACTION_RESOLVE", "动作消歧 system"),
    ]
    out = []
    for name, note in keys:
        val = getattr(pt, name, None)
        if not isinstance(val, str):
            out.append(f"\n### {name}\n\n（本版本无该常量，跳过）\n")
            continue
        out.append(f"\n### `{name}` — {note}\n\n```\n{val}\n```\n")
    return "".join(out)


def dump_render_pieces():
    import continuous_cognition as CC
    buf = io.StringIO()
    buf.write("\n### 主动材料渲染器 `render_cognitive_state` 的分区（原文）\n\n")
    buf.write("分区标题与边界措辞写在函数体里，脚本按源文件逐字摘出：\n")
    src = open(os.path.join(_ROOT, "FAS-Cognitive", "continuous_cognition.py"),
               encoding="utf-8").read()
    i0 = src.find('    out = []\n    _facts_header')
    i1 = src.find('\n    _marker = "\\n……（预算截断')
    if i0 >= 0 and i1 > i0:
        buf.write("\n```python\n" + src[i0:i1].rstrip() + "\n```\n")
    buf.write("\n### 说话场景 `SCENES`（build_proactive_user 的定调句，原文）\n\n```python\nSCENES = "
              + repr(CC.SCENES) + "\n```\n")
    buf.write("\n### 节点性质注解 `_STATE_KIND_NOTE`（材料里每条节点都顶着真名，原文）\n\n```python\n"
              + "\n".join(f'  "{k}": {v!r},' for k, v in CC._STATE_KIND_NOTE.items())
              + "\n```\n")
    buf.write("\n### 机制名洗白表（prompt 前置与出口各洗一次，模型从没见过原始名）\n\n```python\n"
              + "_INTERNAL_STATE_NAT = " + repr(CC._INTERNAL_STATE_NAT)
              + "\n_HORMONE_NAT = " + repr(CC._HORMONE_NAT) + "\n```\n")
    buf.write("\n### 主动缘由自然语言表 `_GOAL_NAT`（reply_goal → 人话）\n\n```python\n"
              + repr(CC.ContinuousCognition._GOAL_NAT) + "\n```\n")
    return buf.getvalue()


def dump_build_proactive_user():
    import inspect
    import continuous_cognition as CC
    src = inspect.getsource(CC.ContinuousCognition.build_proactive_user)
    return ("\n### `build_proactive_user()` — 主动 user prompt 的装配本体（源码原文）\n\n"
            "```python\n" + src + "\n```\n")


def dump_cfg():
    src = open(os.path.join(_ROOT, "FAS-Cognitive", "continuous_cognition.py"),
               encoding="utf-8").read()
    lines = [ln.strip() for ln in src.splitlines()
             if "cfg.setdefault(\"grounding" in ln
             or "cfg.setdefault(\"expression_" in ln]
    return ("\n### 本闸相关配置默认值（可被 `data/config_overlay.json` 覆盖）\n\n```python\n"
            + "\n".join(lines) + "\n```\n")


def dump_captures():
    path = os.path.join(_ROOT, "logs", "prompt_capture.jsonl")
    if not os.path.exists(path):
        return "\n（未找到 logs/prompt_capture.jsonl）\n"
    last = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            b = str(r.get("branch") or "?")
            last[b] = r
    buf = io.StringIO()
    order = [b for b in ("proactive", "answer_l1", "answer", "answer_social")
             if b in last] + [b for b in sorted(last) if b not in
                              ("proactive", "answer_l1", "answer", "answer_social")]
    for b in order:
        r = last[b]
        buf.write(f"\n### branch=`{b}`｜ts={r.get('ts')}｜system {len(str(r.get('system')))} 字｜user {len(str(r.get('user')))} 字\n\n")
        buf.write("```\n【SYSTEM】\n" + str(r.get("system") or "") + "\n```\n")
        buf.write("```\n【USER】\n" + str(r.get("user") or "") + "\n```\n")
    return buf.getvalue()


def main():
    parts = [NARRATIVE, dump_templates(), dump_render_pieces(),
             dump_build_proactive_user(), dump_cfg(), GATE_CFG,
             dump_captures()]
    text = "".join(parts)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    print("WROTE", OUT, len(text), "chars")


if __name__ == "__main__":
    main()
