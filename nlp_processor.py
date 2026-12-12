# Fascinator NLP Processor - Direct LLM Mode with Speech Act Routing
import logging
from datetime import datetime
from typing import List, Dict, Any
import sys
import re
import time
import json as _json

from collections import deque
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import JsonOutputParser

# Import LLM provider for multi-backend support
try:
    from llm_provider import create_backend, LLMBackend, ollama_enabled
except ImportError:
    create_backend = None
    LLMBackend = None

# Architecture Refactor 0.1: 统一 Prompt 模板
from prompt_templates import NLP_PARSE, ANSWER_GENERATE, MEMORY_EXTRACT, CONCEPT_EXPAND

# 输入复杂度自适应（2026-09）：Level 1 轻认知走短模板 + 快速小模型
from prompt_templates import PARSE_FAST, ANSWER_SHORT, INTENTION_EXTRACT
# Cognitive Context（2026-09-20）：证据状态归一化渲染——语言层拿到的
# 永远是"executing/queued/done/failed"级别的硬事实，不许把没做完的说成做完
from cognitive_context import (classify_action_evidence, render_action_evidence,
                               EV_NONE)

# 机制名出口清洗（2026-10-17）：Drive/Network 图谱 id 与激素英文键不许
# 让模型见到——见过就可能念给用户（18:34/19:35 实锤）。prompt 定稿前
# 统一换成自然语言。认知模块缺位时原样返回（不拦语言层）。
try:
    from continuous_cognition import (
        redact_internal_state_names as _redact_names)
except Exception:                                  # noqa: BLE001
    def _redact_names(t):
        return t

# 配置日志，方便查看调试信息
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# 定义常量（模块级别保留给其他模块引用）
SPEECH_ACTS = ["断言类", "指令类", "承诺类", "表达类", "宣告类"]

SYSTEM_PROMPT = NLP_PARSE  # Architecture Refactor 0.1: 统一模板

def _capture_prompt(branch: str, system: str, user: str) -> None:
    """原始 prompt 逐字捕获（2026-10-16 观测缺口补账）：真实回合发出的
    system+user 全文落盘 logs/prompt_capture.jsonl——"她到底看到了什么"
    从此不必由模板推断。失败容忍：观测绝不反压回答。

    轮转（2026-11-04 补）：本函数原先用裸 `open(..., "a")` 追加，**绕过了
    fas_log 的 RotatingFileHandler**，于是这个文件只涨不轮——审计实测单文件
    175MB 明文 prompt。现复用 fas_log._ST 的 max_bytes/backup 两个旋钮
    （config: log_rotated_mb / log_keep_files），命名沿用仓库既有约定
    `xxx.jsonl.N`（.gitignore 里 `logs/*.jsonl.[0-9]*` 早已为它留位）。
    环境变量 FAS_PROMPT_CAPTURE=0/off 可整体关闭捕获。
    """
    try:
        import json as _j
        import os as _os
        import time as _t
        if str(_os.environ.get("FAS_PROMPT_CAPTURE", "1")).strip().lower() in (
                "0", "off", "false", "no", "关"):
            return
        max_bytes, keep = 32 * 1024 * 1024, 3
        try:
            import fas_log
            st = getattr(fas_log, "_ST", None)
            d = getattr(st, "log_dir", "logs") or "logs"
            max_bytes = int(getattr(st, "max_bytes", max_bytes) or max_bytes)
            keep = int(getattr(st, "backup", keep) or keep)
        except Exception:                                # noqa: BLE001
            d = "logs"
        _os.makedirs(d, exist_ok=True)
        path = _os.path.join(d, "prompt_capture.jsonl")
        try:                                             # 轮转：满了就滚 .1
            if _os.path.getsize(path) >= max_bytes:
                for i in range(max(1, keep) - 1, 0, -1):
                    src, dst = f"{path}.{i}", f"{path}.{i + 1}"
                    if _os.path.exists(src):
                        _os.replace(src, dst)
                _os.replace(path, f"{path}.1")
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write(_j.dumps({"ts": _t.strftime("%Y-%m-%d %H:%M:%S"),
                              "branch": branch, "system": system,
                              "user": user}, ensure_ascii=False) + "\n")
    except Exception:                                    # noqa: BLE001
        pass


_NON_TEACHING_DAS = {
    "greeting", "farewell", "thanking", "apology", "emotion_expression",
    "question", "request", "opinion", "agreement", "disagreement",
    "comfort", "congratulation", "invitation", "backchannel", "suggestion",
    "curiosity_expression", "answer",
}


def should_extract_memory(parsed: dict, skip_regular_extract: bool = False) -> bool:
    """这句话是否值得跑知识抽取（纯函数，2026-10-19）。

    语义边界：用户**提问**不等于用户断言了问题里包含的事实。
    "阿司匹林是什么药"里用户没有断言"阿司匹林是药"——纯语义疑问
    （memory_type=semantic 的 question/curiosity_expression）不走抽取，
    免得把问句预设当成知识写进图谱。疑问句里若带自身经历/处境
    （"我膝盖疼了两周了，怎么办？"→ episodic），照常抽取——抽取的是
    他陈述的部分，问的对象依然由 MEMORY_EXTRACT 的规则不落成断言边。
    其余判定维持既有分工：非教学性 dialogue_act 默认不抽取，
    除非解析给出了可入库的 memory_type。"""
    if skip_regular_extract:
        return False
    da = parsed.get("dialogue_act", "")
    mtype = parsed.get("memory_type")
    if da in ("question", "curiosity_expression") and mtype == "semantic":
        return False
    if not da:
        return mtype in ("episodic", "semantic")
    return da not in _NON_TEACHING_DAS or mtype in ("episodic", "semantic")


def _rel_time(iso, now=None):
    """entry["time"]（chat_log 的 ISO 时间戳）→ 可读相对时间标注。

    纯函数（now 可注入供测试）。缺失/非法 → None——调用方保持旧形态，
    **不得编造时间**（2026-10-24 修复：取证实锤 1 小时前的回答被渲染成
    "我刚答的"，模型据此把旧话当刚发生的事复诵）。"""
    import datetime as _dt
    s = str(iso or "").strip()
    if not s:
        return None
    try:
        t = _dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if t.tzinfo is not None:
        t = t.replace(tzinfo=None)
    now = now or _dt.datetime.now()
    d = max(0.0, (now - t).total_seconds())
    if d < 90:
        return "刚刚"
    if d < 3600:
        return "%d分钟前" % int(d // 60)
    if d < 36 * 3600:
        h = d / 3600.0
        return "约1小时前" if h < 1.5 else "约%d小时前" % int(round(h))
    return t.strftime("%m-%d %H:%M")


# 归属核验闸（2026-10-29"她编'你说过X'原话"根修）：实现已抽到共享模块
# speech_provenance（回答路径与 CC 主动表达路径共用同一条闸、同一出处池规则，
# 不两处各写一份正则）。这里只保留导入别名：_invoke_with_context 仍按
# "本轮真正喂给模型的文本"为池调用它；只处理 ≥6 字的明确用户归属引语。
from speech_provenance import (strip_unsupported_user_quotes as
                               _strip_unsupported_user_quotes,
                               build_user_evidence_pool)

def _recent_as_turns(entries: list, limit: int = 8) -> list:
    """近期对话 → 原生多轮 messages（修法：源头用模型的会话能力承接
    指代/省略/语气，2026-10-29）。与 render_recent_dialogue 同一映射规则：
    主动行=她说的(assistant)；常规轮拆成 user+assistant；"(FAS…"占位为 assistant。
    仅在 native_dialogue_context 开启时使用；调用方须同时【不再把这段对话展平进
    user_prompt】，避免同一段历史既作原生消息又作文本重复注入。"""
    out = []
    for x in (entries or [])[-limit:]:
        ui = str(x.get("user_input") or "")
        sr = str(x.get("system_response") or "")
        if x.get("proactive") or ui.startswith("(主动"):
            if (sr or ui):
                out.append({"role": "assistant", "content": (sr or ui)[:300]})
        elif ui and not ui.startswith("(FAS"):
            out.append({"role": "user", "content": ui[:500]})
            if sr:
                out.append({"role": "assistant", "content": sr[:500]})
        elif (ui or sr):
            out.append({"role": "assistant", "content": (ui or sr)[:300]})
    return out


def render_recent_dialogue(entries: list, limit: int = 6,
                           max_chars: int = 80) -> str:
    """近期对话渲染（纯函数，2026-10-19 事项A）：L1/L2 共用同一形态。

    修复前每行只取一侧：常规问答轮只渲染用户提问行，**她自己的被动答话
    文本从不入她的上下文**——上一轮"我刚说了什么"她只能从用户的半句里猜。
    现在常规问答轮渲染成对（用户问 + FAS 答）。三条不变式防副作用：
    ①主动行本就以她的文本为行体，不再叠加"答话行"（防主动表达重复注入）；
    ②"(FAS…"占位行保持旧单行形态；③行体截断与角色标签规则逐字沿用。
    2026-10-24 增补：条目带 time 字段时逐行标注真实相对时间
    （chat_log 一直有此字段且持久化跨重启，此前渲染从未使用——旧回答
    因此被当成"我刚答的"）；无 time/非法 time 的条目保持旧标签，
    时间未知就不标，不虚构。"""
    lines = []
    # P5.22 L3：claim 账消费——上一轮发言里"未引用证据"的第一人称
    # 叙述句，回流时显式标注。旧行无 claims 字段=无标注（保守：
    # 既不背书也不否定，只是不再让无据叙述以"已核实"的面目续写）。
    def _claims_note(x):
        ng = [c for c in (x.get("claims") or [])
              if isinstance(c, dict) and c.get("ungrounded")]
        return ("（注：其中" + "、".join(
            "“" + str(c.get("s") or "")[:20] + "…" + "”"
            for c in ng[:2]) + "当时没引用证据，是随口叙述——"
            "别当核实过的事实接着说）") if ng else ""
    for x in entries[-limit:]:
        ui = str(x.get("user_input") or "")
        sr = str(x.get("system_response") or "")
        t = _rel_time(x.get("time"))
        if x.get("proactive") or ui.startswith("(主动"):
            lines.append("FAS（我主动说的" + (f"，{t}" if t else "") + "）："
                         + (sr or ui)[:max_chars] + _claims_note(x))
        elif ui and not ui.startswith("(FAS"):
            lines.append((f"用户（{t}说）：" if t else "用户：") + ui[:max_chars])
            if sr:
                lines.append((f"FAS（{t}答的）：" if t else "FAS（我刚答的）：")
                             + sr[:max_chars] + _claims_note(x))
        else:
            lines.append("FAS：" + (ui or sr)[:max_chars])
    return "\n".join(lines)


RECONSTRUCT_PROMPT = ChatPromptTemplate.from_messages([
    ("system", SYSTEM_PROMPT),
    ("human", "【当前日期】{{current_date}}\n\n请分析以下文本：\n\n{{text}}")
], template_format="mustache")

ANSWER_SYSTEM_PROMPT = ANSWER_GENERATE  # Architecture Refactor 0.1: 统一模板（合并知识+社交）

SOCIAL_ANSWER_SYSTEM_PROMPT = ANSWER_GENERATE  # 已合并到 ANSWER_GENERATE，保留变量名向后兼容


def _qwen_model() -> str:
    """qwen 系实际模型名的单一读取点（config.qwen_model，默认历史值）。
    经模块级 config 读取（NLPProcessor 不持 config 引用）；懒 import 防环。"""
    try:
        import config as _c
        return str(_c.DEFAULT_CONFIG.get("qwen_model", "qwen-flash"))
    except Exception:
        return "qwen-flash"


class NLPProcessor:
    MEMORY_TYPE_ACTIVATION_CHAIN = {
        "episodic": ["情境记忆", "事件记录", "经历存储"],
        "semantic": ["语义记忆", "事实存储", "概念关联"],
    }

    def __init__(self, model=None,
                 provider: str = None, api_key: str = None):
        self._provider_name = provider or "qwen"
        self._api_key = api_key

        # 智能默认模型：未指定时按 provider 选择
        if model:
            self.model = model
        elif self._provider_name == "deepseek":
            self.model = "deepseek-v4-flash"
        elif self._provider_name in ("mimo", "xiaomi"):
            self.model = "mimo-v2.6-flash"
        elif self._provider_name in ("qwen", "qianwen", "tongyi"):
            self.model = _qwen_model()
        else:
            self.model = "qwen2.5:7b-instruct-q5_k_m"
        # 对话回答模型（2026-09-22 全档统一 mimo-v2.6-flash，不再有 pro/便宜档之分）
        self._chat_model = (
            "mimo-v2.6-flash" if self._provider_name in ("mimo", "xiaomi")
            else self.model if self._provider_name in ("qwen", "qianwen", "tongyi")
            else self.model)
        self._apply_fast_parse()

        logger.info(f"[NLP] 初始化开始 (provider={self._provider_name}, model={self.model})")

        # 无界结构上限（2026-11-29 性能审计）：每回合 +2 条永不裁剪的旧
        # list → 有界环（/api/nlp/logs 只看近期，语义不变）
        self.logs = deque(maxlen=300)
        self.chain = None

        # Initialize LLM backend
        self._init_backend()

        self.chain = RECONSTRUCT_PROMPT | self.llm | JsonOutputParser()

        # Chat LLM for answer generation (non-JSON)
        self._init_chat_backend()

        # Level 1 轻认知后端：快速小模型 + JSON 输出（复杂度自适应 2026-09）。
        # 单独于主解析链：短输入不值得动用整条长 prompt 管线。
        self._init_fast_backend()

        logger.info(f"[NLP] 初始化完成 (provider={self._provider_name}, model={self.model_name()})")

    def _fast_model_name(self) -> str:
        """Level 1 模型：与主链同一思考模型（2026-09-22 全场景统一
        mimo-v2.6-flash）；快是靠短 prompt + 短输入，不是靠换非推理档。"""
        if self._provider_name in ("mimo", "xiaomi"):
            return "mimo-v2.6-flash"
        if self._provider_name == "deepseek":
            return "deepseek-v4-flash"
        if self._provider_name in ("qwen", "qianwen", "tongyi"):
            return _qwen_model()
        return self.model

    def _init_fast_backend(self):
        """Level 1 后端：短 prompt + 快速模型 + JSON 模式。"""
        fm = self._fast_model_name()
        try:
            if self._provider_name == "deepseek":
                from llm_provider import DeepSeekBackend
                self._fast_backend = DeepSeekBackend(
                    model=fm, api_key=self._api_key,
                    temperature=0.1, max_tokens=1024, json_mode=True)
            elif self._provider_name in ("mimo", "xiaomi"):
                from llm_provider import MiMoBackend
                self._fast_backend = MiMoBackend(
                    model=fm, api_key=self._api_key,
                    temperature=0.1, max_tokens=4096, json_mode=True)
            elif self._provider_name in ("qwen", "qianwen", "tongyi"):
                from llm_provider import QwenBackend
                self._fast_backend = QwenBackend(
                    model=fm, api_key=self._api_key,
                    temperature=0.1, max_tokens=4096, json_mode=True)
            elif self._provider_name == "ollama":
                from ollama_backend import OllamaBackend
                self._fast_backend = OllamaBackend(
                    model=fm, temperature=0.1, format="json", num_predict=512)
            else:
                self._fast_backend = None
        except Exception as e:
            logger.warning(f"[NLP] Level1 快速后端初始化失败（降级为主链）: {e}")
            self._fast_backend = None

    def _init_backend(self):
        """Initialize the primary LLM backend. Stores raw LangChain model for chains."""
        if self._provider_name == "deepseek":
            from llm_provider import DeepSeekBackend
            self._backend = DeepSeekBackend(
                model=self.model, api_key=self._api_key,
                # 4096 会触发 finish_reason=length：deepseek-v4-flash 的
                # 推理阶段消耗同一份 token 预算，推理一长输出就为空。
                temperature=0.1, max_tokens=8192, json_mode=True)
            self._expand_backend = DeepSeekBackend(
                model=self.model, api_key=self._api_key,
                temperature=0.35, max_tokens=8192, json_mode=True)
        elif self._provider_name in ("qwen", "qianwen", "tongyi"):
            from llm_provider import QwenBackend
            # 2026-10-29：千问档从 qwen3.8-flash（思考线，会把思维链漏进正文）
            # 切到 qwen-flash（纯指令、非思考）。大预算沿用无害，仅不再产 reasoning。
            self._backend = QwenBackend(
                model=self.model, api_key=self._api_key,
                temperature=0.1, max_tokens=16384, json_mode=True)
            self._expand_backend = QwenBackend(
                model=self.model, api_key=self._api_key,
                temperature=0.35, max_tokens=16384, json_mode=True)
        elif self._provider_name in ("mimo", "xiaomi"):
            from llm_provider import MiMoBackend
            # mimo-v2.6-flash 是思考模型：max_completion_tokens 把「思考 token +
            # 可见输出」合并计算（API 上限 ~131k）。抽取/expand 的推理可能很长，
            # 预算给到 16384，避免思考挤占 JSON 输出（历史 8192 对重推理偏紧）。
            self._backend = MiMoBackend(
                model=self.model, api_key=self._api_key,
                temperature=0.1, max_tokens=16384, json_mode=True)
            self._expand_backend = MiMoBackend(
                model=self.model, api_key=self._api_key,
                temperature=0.35, max_tokens=16384, json_mode=True)
        elif self._provider_name == "ollama":
            if not ollama_enabled():
                raise ValueError("Ollama 未启用（config.py enable_ollama=false）")
            from ollama_backend import OllamaBackend  # 按需导入
            self._backend = OllamaBackend(
                model=self.model, temperature=0.1, format="json",
                num_predict=1024, top_p=0.9)
            self._expand_backend = OllamaBackend(
                model=self.model, temperature=0.35, format="json",
                num_predict=1536, top_p=0.9)
        # Raw LangChain models for Runnable chains
        self.llm = getattr(self._backend, '_lc_model', self._backend._llm)
        self.llm_expand = getattr(self._expand_backend, '_lc_model', self._expand_backend._llm)

    def _init_chat_backend(self):
        """Initialize chat backend for answer generation."""
        if self._provider_name == "deepseek":
            from llm_provider import DeepSeekBackend
            self._chat_backend = DeepSeekBackend(
                model=self.model, api_key=self._api_key,
                temperature=0.7, max_tokens=512)
        elif self._provider_name in ("qwen", "qianwen", "tongyi"):
            from llm_provider import QwenBackend
            self._chat_backend = QwenBackend(
                model=self._chat_model, api_key=self._api_key,
                temperature=0.7, max_tokens=4096)
        elif self._provider_name in ("mimo", "xiaomi"):
            from llm_provider import MiMoBackend
            # 对话回答同样走 mimo-v2.6-flash（全场景统一思考模型）。思考 token
            # 与回复共享预算，2048（旧便宜档取值）偏紧 → 4096。
            self._chat_backend = MiMoBackend(
                model=self._chat_model, api_key=self._api_key,
                temperature=0.7, max_tokens=4096)
        elif self._provider_name == "ollama":
            if not ollama_enabled():
                raise ValueError("Ollama 未启用（config.py enable_ollama=false）")
            from ollama_backend import OllamaBackend  # 按需导入
            self._chat_backend = OllamaBackend(
                model=self.model, temperature=0.7, num_predict=512,
                top_p=0.95, format=None)
        # Raw LangChain model for chain usage
        self.chat_llm = getattr(self._chat_backend, '_lc_model', self._chat_backend._llm)

    # ── 温度调制（2026-09-20 网络调制层接线）────────────────
    # 回合内由 app 调 set_answer_temperature（llm.temperature_answer /
    # llm.temperature_expand 参数：DMN 高→升温放开发散，CEN 高→降温收紧）。
    # None = 用后端构造时的静态温度（未接调制的场合行为不变）。

    def set_answer_temperature(self, answer_temp=None, expand_temp=None):
        self._chat_temp = answer_temp
        self._expand_temp = expand_temp

    def _chat(self):
        t = getattr(self, "_chat_temp", None)
        if t is None:
            return self.chat_llm
        try:
            # 用后端官方克隆接口（bind kwargs 会漏进自建 backend 的
            # _raw_invoke 签名；with_temperature 克隆后 _lc_model 按新温度重建）
            b = self._chat_backend.with_temperature(float(t))
            return getattr(b, "_lc_model", b._llm)
        except Exception:
            return self.chat_llm

    def _expand(self):
        t = getattr(self, "_expand_temp", None)
        if t is None:
            return self.llm_expand
        try:
            b = self._expand_backend.with_temperature(float(t))
            return getattr(b, "_lc_model", b._llm)
        except Exception:
            return self.llm_expand

    def switch_provider(self, provider: str, api_key: str = None, model: str = None):
        """Hot-switch the LLM provider at runtime. Always persists model choice."""
        if provider == "ollama" and not ollama_enabled():
            raise ValueError("Ollama 未启用（config.py enable_ollama=false）")
        self._provider_name = provider
        if api_key is not None:
            self._api_key = api_key
        # Always update model: use provided model, or sensible default for this provider
        if model:
            self.model = model
        elif provider == "deepseek":
            self.model = "deepseek-v4-flash"
        elif provider in ("mimo", "xiaomi"):
            self.model = "mimo-v2.6-flash"
        elif provider in ("qwen", "qianwen", "tongyi"):
            self.model = _qwen_model()
        elif provider == "ollama":
            self.model = "qwen2.5:7b-instruct-q5_k_m"
        self._chat_model = (
            "mimo-v2.6-flash" if provider in ("mimo", "xiaomi")
            else self.model if provider in ("qwen", "qianwen", "tongyi")
            else self.model)
        self._apply_fast_parse()
        self._init_backend()
        self._init_chat_backend()
        self._init_fast_backend()
        # self.llm is now the raw LangChain model from _init_backend
        self.chain = RECONSTRUCT_PROMPT | self.llm | JsonOutputParser()
        logger.info(f"[NLP] Switched to provider={provider}, model={self.model_name()}")

    def _apply_fast_parse(self):
        """延迟优化开关（2026-09-19 设）：历史上 true 时把解析/抽取降到非推理档。

        2026-09-22：全场景统一思考模型 mimo-v2.6-flash——两档同名，本开关
        不再切换模型（保留仅为配置兼容）；实测旧 pro 档单次解析 14~73 秒、
        非推理档延迟约减半的结论只属于 v2.5 时代。只影响 mimo 提供者。
        """
        if self._provider_name in ("mimo", "xiaomi"):
            try:
                import config as _cfg
                if getattr(_cfg.DEFAULT_CONFIG, "get", lambda k, d=None: None)(
                        "nlp_fast_parse", False):
                    self.model = "mimo-v2.6-flash"
                    logger.info("[NLP] fast_parse：全场景统一 mimo-v2.6-flash（思考模型），此开关不再换档")
            except Exception:
                pass

    def model_name(self) -> str:
        """Get current model name — always returns self.model for consistency."""
        return self.model

    def process(self, text: str) -> Dict[str, Any]:
        start = datetime.now()
        logger.info(f"[NLP] 输入: {text}")

        # 默认返回结构
        parsed = {
            "nodes": [],
            "edges": [],
            "assertion_type": "semantic"
        }

        try:
            clean_text = text.strip()

            if not clean_text:
                logger.warning("[NLP] 输入为空，返回默认结构")
                return parsed

            logger.info(f"[LLM] 请求模型 {self.model}")
            import fas_log
            with fas_log.llm_purpose("dialogue_decomposition"):
                current_date = datetime.now().strftime("%Y年%m月%d日 %A")
                raw_result = self.chain.invoke({
                    "text": clean_text,
                    "current_date": current_date,
                })
            logger.info("[LLM] 完成")

            parsed = self._sanitize_result(raw_result)

        except Exception as e:
            logger.warning(f"[NLP] 首次解析失败: {e}，重试中...")
            # O8（2026-11-29 性能审计）：重试加 1.5s 退避——旧实现失败后
            # 立即原样重发，把 120s 超时链放大 2 倍且对瞬时限流无缓解。
            time.sleep(1.5)
            try:
                current_date = datetime.now().strftime("%Y年%m月%d日 %A")
                raw_result = self.chain.invoke({
                    "text": clean_text,
                    "current_date": current_date,
                })
                parsed = self._sanitize_result(raw_result)
                logger.info("[NLP] 重试成功")
            except Exception as e2:
                logger.exception(f"[NLP] 重试仍失败: {e2}")

        end = datetime.now()
        duration = end - start

        self.logs.append({
            "time": start.strftime("%Y-%m-%d %H:%M:%S"),
            "input": text,
            "result": parsed,
            "duration": str(duration)
        })

        logger.info(f"[NLP] 完成耗时: {duration}")
        return parsed

    # ── Level 1 轻认知解析（复杂度自适应 2026-09）──────────

    def _fast_chain(self):
        """Level 1 JSON 链。快速后端不可用时降级为主链（同一条认知管线的
        慢档，功能不缺失，只是慢）。"""
        if self._fast_backend is not None:
            lc = getattr(self._fast_backend, "_lc_model",
                         getattr(self._fast_backend, "_llm", None))
            if lc is not None:
                from langchain_core.output_parsers import JsonOutputParser as _JOP
                fast_prompt = ChatPromptTemplate.from_messages([
                    ("system", PARSE_FAST),
                    ("human", "{{input}}"),
                ], template_format="mustache")
                return fast_prompt | lc | _JOP()
        return self.chain

    def process_fast(self, text: str) -> Dict[str, Any]:
        """Level 1：短输入/低复杂度 → 短 prompt + 快速模型 + 一次调用。

        输出仍是认知产物（speech_act / intent / target / urgency /
        needs_reply / needs_action + 少量节点），由 app 接线进同一条
        感知 → 图激活 → 行为竞争管路。不是旁路，是变轻的认知。
        """
        start = datetime.now()
        t = str(text or "").strip()
        parsed = {
            "nodes": [], "edges": [],
            "illocutionary_act": "assertive",
            "dialogue_act": "information_statement",
            "response_expectation": "low",
            "suggested_reply_goals": ["acknowledge"],
            "memory_type": "episodic",
            "level": 1,
        }
        try:
            raw = self._fast_chain().invoke({"input": t})
            parsed = self._sanitize_fast_result(raw)
        except Exception as e:
            logger.warning(f"[NLP] Level1 快速解析失败: {e}")
        self.logs.append({
            "time": start.strftime("%Y-%m-%d %H:%M:%S"),
            "input": f"[L1] {text}",
            "result": parsed,
            "duration": str(datetime.now() - start),
        })
        logger.info(f"[NLP] Level1 解析完成: intent={parsed.get('intent')} "
                    f"({datetime.now() - start})")
        return parsed

    def _sanitize_fast_result(self, raw: Any) -> Dict[str, Any]:
        """Level 1 输出 → 与主解析兼容的结构（下游代码零分支）。"""
        result = {
            "nodes": [], "edges": [],
            "illocutionary_act": "assertive",
            "dialogue_act": "information_statement",
            "response_expectation": "medium",
            "suggested_reply_goals": ["acknowledge"],
            "memory_type": "episodic",
            "level": 1,
        }
        if not isinstance(raw, dict):
            logger.warning("[NLP] L1 快速解析输出不是 JSON 对象")
            result["intent"] = None
            return result
        intent = str(raw.get("intent") or "none").strip().lower()
        result["intent"] = intent if intent and intent != "none" else None
        result["target"] = raw.get("target") or None
        try:
            result["count"] = int(raw["count"]) if raw.get("count") else None
        except (TypeError, ValueError):
            result["count"] = None
        try:
            result["urgency"] = max(0.0, min(1.0, float(raw.get("urgency", 0.5))))
        except (TypeError, ValueError):
            result["urgency"] = 0.5
        result["needs_reply"] = bool(raw.get("needs_reply", True))
        result["needs_action"] = bool(raw.get("needs_action", False))

        ill = str(raw.get("speech_act") or "").strip()
        result["illocutionary_act"] = {
            "指令": "directive", "断言": "assertive", "承诺": "commissive",
            "表达": "expressive", "宣告": "declaration"}.get(ill, "assertive")
        da = str(raw.get("dialogue_act") or "").strip().lower()
        VALID_DA = {"greeting", "question", "answer", "sharing", "request",
                    "suggestion", "opinion", "agreement", "disagreement",
                    "thanking", "apology", "comfort", "congratulation",
                    "invitation", "farewell", "backchannel",
                    "information_statement", "emotion_expression",
                    "curiosity_expression"}
        result["dialogue_act"] = da if da in VALID_DA else "information_statement"
        exp = str(raw.get("response_expectation") or "medium").lower()
        result["response_expectation"] = exp if exp in ("high", "medium", "low", "none") else "medium"
        nodes = []
        for n in (raw.get("nodes") or []):
            if isinstance(n, str) and n.strip():
                n = n.strip()
                n = {"我": "用户", "我的": "用户", "你": "Fascinator",
                     "你的": "Fascinator"}.get(n, n)
                nodes.append(n)
        result["nodes"] = list(dict.fromkeys(nodes))[:4]
        mem = str(raw.get("memory_type") or "episodic").lower()
        result["memory_type"] = mem if mem in ("episodic", "semantic") else "episodic"
        if result["illocutionary_act"] == "expressive":
            result["assertion_type"] = "social"
        elif result["memory_type"] == "episodic":
            result["assertion_type"] = "episodic"
        else:
            result["assertion_type"] = "semantic"
        if result["needs_action"] and result["intent"]:
            result["suggested_reply_goals"] = ["acknowledge"]
        return result

    # ── Level 2 多意图抽取（复杂指令的目标分解）──────────

    def extract_intentions(self, text: str) -> Dict[str, Any]:
        """Level 2：复杂输入的意图分解（高层目标，不是操作序列）。

        返回 {intentions: [{type,target,params,note}], ...}。
        产物进入 Action 层的目标队列，由行动系统逐步执行。
        """
        prompt_tpl = ChatPromptTemplate.from_messages([
            ("system", INTENTION_EXTRACT),
            ("human", "{{input}}"),
        ], template_format="mustache")
        try:
            chain = prompt_tpl | self.llm | JsonOutputParser()
            raw = chain.invoke({"input": str(text or "").strip()})
        except Exception as e:
            logger.warning(f"[NLP] 意图分解失败: {e}")
            return {"intentions": []}
        out = {"intentions": [], "nodes": [],
               "dialogue_act": "", "response_expectation": "medium"}
        if not isinstance(raw, dict):
            return out
        VALID_TYPES = {
            "go_to", "explore_direction", "follow_user", "come_here",
            "stop_action", "mine_block", "gather_resource", "collect_food",
            "eat_food", "craft_item", "smelt_item", "equip_tool",
            "attack_entity", "retreat", "seek_safety", "place_block",
            "build_shelter", "place_light", "sleep", "inspect_target",
            "remember_location", "return_home", "give_item", "wait",
            "converse",
        }
        for it in (raw.get("intentions") or []):
            if not isinstance(it, dict):
                continue
            typ = str(it.get("type") or "").strip()
            if typ not in VALID_TYPES:
                continue
            out["intentions"].append({
                "type": typ,
                "target": it.get("target") or None,
                "params": it.get("params") or {},
                "note": it.get("note") or None,
            })
        out["nodes"] = [str(n) for n in (raw.get("nodes") or []) if str(n).strip()][:8]
        da = str(raw.get("dialogue_act") or "").strip().lower()
        if da:
            out["dialogue_act"] = da
        exp = str(raw.get("response_expectation") or "medium").lower()
        if exp in ("high", "medium", "low", "none"):
            out["response_expectation"] = exp
        logger.info(f"[NLP] 意图分解: {len(out['intentions'])} 个意图 "
                    f"{[i['type'] for i in out['intentions']]}")
        return out

    # ── Level 1 短回应生成 ────────────────────────────────

    def _epistemic(self, user_prompt: str) -> str:
        """POC3-13 认识论标注钩子（app 注入 cc 旁路方法；缺席/异常=原样，默认关逐字节等价）。
        与 grounding_filter 同注入惯例：认知核不依赖语言层，测试不注入即不启用。"""
        _fn = getattr(self, "epistemic_annotate", None)
        if not _fn:
            return user_prompt
        try:
            return _fn(user_prompt) or user_prompt
        except Exception:                        # noqa: BLE001
            return user_prompt

    def _epistemic_repair(self, out: str) -> str:
        """POC3-13/D 输出尾修复（委派 cc；缺席/异常=原样，宁全勿残）。"""
        _fn = getattr(self, "epistemic_repair_output", None)
        if not _fn:
            return out
        try:
            return _fn(out) or out
        except Exception:                        # noqa: BLE001
            return out

    def answer_short(self, text: str, action_result: dict = None,
                     cognitive_context: dict = None,
                     native_dialogue: bool = False) -> str:
        """Level 1 短回应：动作已开始 → 一两句应答（先行动，后回复）。

        cognitive_context 是 Context Compiler 的 L1 编译产物：
        decision（应答姿态/长度约束）+ evidence（动作真实状态——
        executing/queued 不许说成完成）+ mood/最近对话底色。
        action_result 既接受归一化证据（带 status），也兼容旧式结果字典。
        """
        from cognitive_context import (classify_action_evidence,
                                        render_action_evidence, EV_NONE)
        cog = cognitive_context or {}
        blocks = []
        # 结构化推理邻域（2026-11-12）：图谱分类闭包/因果链/默认-例外的
        # 推论路径（reasoning.py 渲染），让两跳外的蕴含也能进回答——
        # 推论行自带 ** 标记与路径，模型不会把它们当成直接观察。
        _rbl = str(cog.get("reasoning_block") or "")
        if _rbl:
            blocks.append(_rbl)
        # P5.17 S2：主体事实与认识状态（与 L2/主动同源，派生自现有真源）
        _sf = cog.get("self_facts")
        if _sf:
            blocks.append(_sf)
        _led1 = str(cog.get("evidence_ledger") or "")
        if _led1:
            blocks.append(_led1)
        ev = action_result or {}
        if ev and not ev.get("status"):
            ev = classify_action_evidence(ev, source="turn:l1")
        if ev and ev.get("status") and ev["status"] != EV_NONE:
            line = render_action_evidence(ev)
            if line:
                blocks.append(line)
        # 决定（语言层不许翻案：是否回应/是否提问/长度——裁决已定）
        dec = cog.get("decision") or {}
        if dec:
            dl = []
            if dec.get("ask_question") is False:
                dl.append("本轮不向用户提问")
            if dec.get("length_constraint"):
                dl.append(f"长度：{dec['length_constraint']}")
            if dl:
                blocks.append("【交流决定】" + "；".join(dl) + "（已裁决，遵守）")
        _ot = cog.get("outline") or {}
        if _ot.get("move"):
            _ol = [f"姿态={_ot.get('move')}"
                   + (f"；长度={_ot['length']}" if _ot.get("length") else "")]
            for _m in (_ot.get("must") or [])[:4]:
                _ol.append("必须交代：" + _m)
            for _n in (_ot.get("must_not") or [])[:3]:
                _ol.append("禁止：" + _n)
            blocks.append("【发言提纲】" + "；".join(_ol) +
                          "（你只决定措辞，不改变计划）")
        _sa1 = cog.get("speech_act") or {}
        if _sa1.get("concept"):
            blocks.append(f"【言外行为】本轮话语在图谱中被归类为「{_sa1['concept']}」"
                          f"（这是认知投影，回应姿态仍按已裁决的决定）")
        cons = [c for c in (cog.get("constraints") or []) if isinstance(c, str)]
        if any("场合约束" in c for c in cons):
            blocks.append("场合：游戏内一句话聊天，回复短、单行、无 Markdown。")
        mood = cog.get("mood")
        if mood:
            blocks.append(f"【当前心情】{mood}")
        recent = cog.get("recent_dialogue") or []
        if recent and not native_dialogue:
            # 走原生多轮时这段交给消息数组承载，不再展平进文本（避免重复注入）
            # 2026-10-16 捕获实锤：主动话语的 user_input 是"(主动)"占位，
            # 旧渲染把它标成"用户："——她看到自己说过的话被标成你说的。
            # L1 窗口保持更短（3 条×60 字），行形态与 L2 共用纯函数。
            dlg = render_recent_dialogue(recent, 3, 60)
            blocks.append(f"【近期对话】\n{dlg}")
        # 认知状态切片（2026-10-16 补漏：L1 也是用户看到的第一人称回应，
        # 被问"在想什么"同样必须有念头内容在场，否则只会空转）
        _cstate = str(cog.get("cognitive_state") or "")
        if _cstate:
            blocks.append("【我此刻心里正在想的事（内容实况；据它如实回答，"
                          "没有就说没有，不许编造；这些是你内心的活动，"
                          "不要原样念给用户）】\n" + _cstate[:1400])
        user_prompt = _redact_names("\n\n".join(
            blocks + [f"【用户的话】\n{text}", "请回应："]))
        user_prompt = self._epistemic(user_prompt)
        try:
            ans = self._invoke_with_context(
                ANSWER_SHORT, user_prompt, recent, native_dialogue, "answer_l1")
            out = (ans or "").strip()
            if out:
                out = self._epistemic_repair(out)
            if out in ("空字符串", '""', "''", "无"):
                out = ""
            # 失败/空产出返回 None 而非 ""（2026-10-22 吞消息修复）：
            # 上层以 `is None` 判"转正常回答重生成"，空串会绕过全部失败
            # 分支、把空 answer 原样投出去（22:23"秦皇岛"实锤被无视）。
            return out or None
        except Exception as e:
            logger.warning(f"[NLP] 短回应生成失败: {e}")
            return None

    def _sanitize_result(self, raw_data: Any) -> Dict[str, Any]:
        result = {
            "nodes": [],
            "edges": [],
            "illocutionary_act": "assertive",
            "dialogue_act": "information_statement",
            "response_expectation": "low",
            "suggested_reply_goals": ["acknowledge"],
            "memory_type": "semantic",
        }

        if not isinstance(raw_data, dict):
            logger.warning("[Sanitize] LLM 输出不是字典格式")
            return result

        DROP = {"他","她","它","他们","她们","他的","她的","它的","他们的"}
        SELF_MAP = {"我":"用户","我的":"用户","你":"Fascinator","你的":"Fascinator"}

        raw_nodes = raw_data.get("nodes", [])
        if isinstance(raw_nodes, list):
            clean = []
            for node in raw_nodes:
                if not node or not isinstance(node, (str, int)):
                    continue
                n = str(node).strip()
                if not n:
                    continue
                if n in DROP:
                    continue
                n = SELF_MAP.get(n, n)
                clean.append(n)
            result["nodes"] = list(dict.fromkeys(clean))

        raw_edges = raw_data.get("edges", [])
        valid_edges = []

        for edge in raw_edges:
            if not isinstance(edge, dict):
                continue

            src = str(edge.get("src", "")).strip()
            dst = str(edge.get("dst", "")).strip()
            rel_type = str(edge.get("type", "")).strip()
            weight = edge.get("weight", 0.0)

            src = SELF_MAP.get(src, src)
            dst = SELF_MAP.get(dst, dst)
            if not src or not dst or src == dst or src in DROP or dst in DROP:
                continue

            if not rel_type:
                rel_type = "关联"
            # 关系归一（架构对齐 2026-09-19）：自由文本关系在抽取层收敛到规范词
            import graph_schema as _gs
            rel_type = _gs.normalize_relation(rel_type)

            try:
                weight = float(weight)
                weight = max(-1.0, min(1.0, weight))
            except (ValueError, TypeError):
                weight = 0.0

            valid_edges.append({
                "src": src,
                "dst": dst,
                "type": rel_type,
                "relation": rel_type,
                "weight": weight
            })

        result["edges"] = valid_edges

        # ── Layer 1: Illocutionary Act ──
        VALID_ILLOCUTIONARY = {"assertive", "directive", "commissive", "expressive", "declaration"}
        ill = str(raw_data.get("illocutionary_act", "")).strip().lower()
        if ill in VALID_ILLOCUTIONARY:
            result["illocutionary_act"] = ill

        # ── Layer 2: Dialogue Act ──
        VALID_DIALOGUE = {
            "greeting", "question", "answer", "sharing", "request",
            "suggestion", "opinion", "agreement", "disagreement",
            "thanking", "apology", "comfort", "congratulation",
            "invitation", "farewell", "backchannel",
            "information_statement", "emotion_expression", "curiosity_expression",
        }
        da = str(raw_data.get("dialogue_act", "")).strip().lower()
        if da in VALID_DIALOGUE:
            result["dialogue_act"] = da

        # ── Layer 3: Response Expectation ──
        VALID_EXPECTATION = {"high", "medium", "low", "none"}
        re_val = str(raw_data.get("response_expectation", "")).strip().lower()
        if re_val in VALID_EXPECTATION:
            result["response_expectation"] = re_val

        # ── Layer 4: Reply Goals ──
        VALID_GOALS = {
            "acknowledge", "continue_conversation", "ask_followup",
            "answer", "explain", "comfort", "congratulate", "encourage",
            "express_curiosity", "clarify", "correct", "accept", "reject",
            "end_conversation",
        }
        raw_goals = raw_data.get("suggested_reply_goals", [])
        if isinstance(raw_goals, list):
            result["suggested_reply_goals"] = [
                g for g in raw_goals
                if isinstance(g, str) and str(g).strip().lower() in VALID_GOALS
            ]
        if not result["suggested_reply_goals"]:
            result["suggested_reply_goals"] = ["acknowledge"]

        # ── Memory Type ──
        raw_mem = str(raw_data.get("memory_type", "")).strip().lower()
        if raw_mem in ("episodic", "semantic"):
            result["memory_type"] = raw_mem
        else:
            # 兜底：有"用户"节点 → episodic；否则 semantic
            node_set = set(result["nodes"])
            result["memory_type"] = "episodic" if "用户" in node_set else "semantic"

        # ── Backward compat: assertion_type ──
        # Derived from the new layers for code that still checks assertion_type
        da = result["dialogue_act"]
        ill = result["illocutionary_act"]
        if ill == "expressive" and da in ("greeting", "farewell", "thanking", "apology", "emotion_expression"):
            result["assertion_type"] = "social"
        elif result["memory_type"] == "episodic":
            result["assertion_type"] = "episodic"
        else:
            result["assertion_type"] = "semantic"

        return result

    COORD_PATTERNS = [
        re.compile(r'点击\s*\(\s*(-?\d+)\s*[,，]\s*(-?\d+)\s*\)'),
        re.compile(r'[Cc]lick\s*\(\s*(-?\d+)\s*[,，]\s*(-?\d+)\s*\)'),
        re.compile(r'[Xx]\s*[=＝]\s*(-?\d+)\s*[,，]?\s*[Yy]\s*[=＝]\s*(-?\d+)'),
        re.compile(r'坐标\s*[（(]\s*(-?\d+)\s*[,，]\s*(-?\d+)\s*[）)]'),
        re.compile(r'点击\s+(-?\d+)\s+(-?\d+)'),
        re.compile(r'屏幕\s+(-?\d+)\s+(-?\d+)'),
    ]

    def extract_coordinates(self, text: str) -> dict:
        for pat in self.COORD_PATTERNS:
            m = pat.search(text)
            if m:
                x = int(m.group(1))
                y = int(m.group(2))
                logger.info(f"[Coord] 检测到坐标: X={x}, Y={y}")
                return {"action": "点击", "x": x, "y": y}
        return {}


    def extract_assertion_graph(self, text: str, context_nodes: list = None,
                                focus_events: list = None,
                                now: "datetime" = None) -> dict:
        logger.info("[Memory] 开始从断言抽取知识图谱")

        # Architecture Refactor 0.1: 使用统一 MEMORY_EXTRACT 模板
        # 运行时上下文注入到用户消息中，系统提示使用统一模板
        context_str = ""
        if context_nodes:
            context_str = "\n".join(
                f"- {getattr(n, 'id', str(n))}" for n in context_nodes[:15]
            )
            context_str = f"\n【当前图谱中已激活的上下文节点】\n{context_str}\n"
        # 论文 §3.3：自认知子图维护的"当前焦点事件"注入提取上下文，
        # 让延续陈述（如"没走"≈"出发日"）无需扩散命中也能识别 parent_event
        if focus_events:
            focus_str = "、".join(str(x) for x in focus_events[:4])
            context_str += (
                f"\n【进行中的事件（若当前陈述是其中某事件的延续，parent_event 填该事件名）】"
                f"{focus_str}\n"
            )

        # 注入当前日期：事件框架需要将"今天/明天"解析为具体日期锚点。
        # now 可覆盖：历史轮次重放时必须用那一轮的真实日期，否则一周的事会被
        # 全部锚到今天——情景记忆的时间轴就废了（恢复场景，见 chat_log_replay.py）
        current_date = (now or datetime.now()).strftime("%Y年%m月%d日 %A")
        prompt_text = (
            context_str
            + f"\n【当前日期】{current_date}\n"
            + "\n【用户的陈述句】\n" + text
        )

        # Architecture Refactor 0.1: 使用统一 MEMORY_EXTRACT 模板
        # template_format="mustache" 避免 JSON 示例中的 {} 被 f-string 解析
        prompt_tpl = ChatPromptTemplate.from_messages([
            ("system", MEMORY_EXTRACT),
            ("human", "{{input}}")
        ], template_format="mustache")
        chain = prompt_tpl | self.llm | JsonOutputParser()

        # ── LLM 调用重试：JSON 解析失败时重试一次 ──
        result = None
        for _attempt in range(2):
            try:
                result = chain.invoke({"input": prompt_text})
                if isinstance(result, dict):
                    break
                logger.warning(f"[Memory] LLM 返回非字典格式 (attempt {_attempt+1})")
            except Exception as _retry_e:
                if _attempt == 0:
                    # O8（2026-11-29 性能审计）：重试退避 2s（同解析路径）
                    time.sleep(2.0)
                    logger.warning(f"[Memory] 首次提取失败: {_retry_e}，重试中...")
                else:
                    logger.exception(f"[Memory] 重试仍失败: {_retry_e}")
                    return {"nodes": [], "edges": [], "error": str(_retry_e)}

        if not isinstance(result, dict):
            return {"nodes": [], "edges": [], "error": "LLM 返回格式异常"}

        try:
            PRONOUNS = {"我","我的","你","你的","他","她","它","我们","你们","他们","她们","他的","她的","它的","他们的"}
            VERB_FRAGMENTS = {"是","了","的","在","和","与","或","到","对","从","把","被","让","给","为","以","就","也","都","还","着","过"}

            nodes = []
            for n in result.get("nodes", []):
                if isinstance(n, str):
                    n = n.strip()
                    if n == "我" or n == "我的":
                        n = "用户"
                    elif n in ("你","你的"):
                        n = "Fascinator"
                    elif n in PRONOUNS or n in VERB_FRAGMENTS:
                        continue
                    if n:
                        nodes.append({"id": n, "node_type": "概念"})
                elif isinstance(n, dict):
                    nid = str(n.get("id", n.get("name", ""))).strip()
                    if nid == "我" or nid == "我的":
                        nid = "用户"
                    elif nid in ("你","你的"):
                        nid = "Fascinator"
                    elif nid in PRONOUNS or nid in VERB_FRAGMENTS:
                        continue
                    if nid:
                        nodes.append({
                            "id": nid,
                            "node_type": str(n.get("node_type", "概念"))
                        })

            edges = []
            for e in result.get("edges", []):
                if not isinstance(e, dict):
                    continue
                src = str(e.get("src", e.get("from", ""))).strip()
                dst = str(e.get("dst", e.get("to", ""))).strip()
                if not src or not dst or src == dst:
                    continue
                if src == "我" or src == "我的":
                    src = "用户"
                if dst == "我" or dst == "我的":
                    dst = "用户"
                # Map second-person to Fascinator, discard ambiguous third-person
                if src in ("你","你的"):
                    src = "Fascinator"
                elif src in ("他","她","它","我们","你们","他们","她们","他的","她的","它的","他们的"):
                    continue
                if dst in ("你","你的"):
                    dst = "Fascinator"
                elif dst in ("他","她","它","我们","你们","他们","她们","他的","她的","它的","他们的"):
                    continue
                if src in VERB_FRAGMENTS or dst in VERB_FRAGMENTS:
                    continue
                w = e.get("weight", 0.7)
                try:
                    w = max(0.1, min(1.0, float(w)))
                except Exception:
                    w = 0.7
                # 关系归一（架构对齐 2026-09-19）：LLM 的自由文本关系在抽取层
                # 就收敛到规范原子关系（graph_schema 词表），不再原样进图。
                import graph_schema as _gs
                _rel = _gs.normalize_relation(
                    str(e.get("type", e.get("relation", "关联"))).strip())
                edges.append({
                    "src": src, "dst": dst,
                    "type": _rel,
                    "weight": w,
                    "reason": str(e.get("reason", ""))[:200]
                })

            logger.info(f"[Memory] 提取节点: {len(nodes)}, 边: {len(edges)}")

            assertion_type = result.get("assertion_type", "")
            if assertion_type not in ("episodic", "semantic", "social"):
                has_user = any(n.get("id") == "用户" for n in nodes)
                assertion_type = "episodic" if has_user else "semantic"

            # ── 事件框架（论文 §3.2）：episodic 记忆以事件节点为枢纽 ──
            # 架构对齐（2026-09-19）：禁止 X—Y—Z 命名式事件节点（把谓词+槽位
            # 烤进 id）。命中即拆解：事件节点用谓词短语，槽位（方面/实体）转为
            # 对象/地点 论元边——槽位由结构表达，不由节点名表达。
            event_info = None
            if isinstance(result.get("event"), dict):
                import graph_schema as _gs
                ev = result["event"]
                ev_summary = str(ev.get("summary", "")).strip()
                ev_time = str(ev.get("event_time", "")).strip()
                parent = str(ev.get("parent_event", "")).strip()
                # LLM 偶发输出字符串 "None"/"null" 而非 JSON null，统一归一为空
                if parent.lower() in ("none", "null", "无", "无父事件"):
                    parent = ""
                slot_edges = []
                if ev_summary and _gs.COMPOUND_NODE_RE.match(ev_summary):
                    parts = [p.strip() for p in ev_summary.split("—") if p.strip()]
                    if len(parts) >= 3 and len(parts[0]) >= 2:
                        aspect, entity = parts[1], "—".join(parts[2:])
                        logger.info(
                            f"[Memory] 事件命名式拆解: {ev_summary} → "
                            f"事件[{parts[0]}] + {aspect}[{entity}]")
                        ev_summary = parts[0]
                        # 槽位边：实体本身也进 nodes（原子实体），关系按方面归类
                        if entity:
                            nodes.append({"id": entity, "node_type":
                                          "地点" if aspect in ("地点", "位置") else "对象"})
                            slot_edges.append({
                                "src": parts[0], "dst": entity,
                                "type": "位于" if aspect in ("地点", "位置") else "涉及",
                                "weight": 0.8,
                                "reason": f"事件命名式拆解槽位: {aspect}",
                            })
                    # 部件过短拆不出语义 → 保留原 id（守卫不毁语义）
                if ev_summary:
                    event_info = {
                        "summary": ev_summary,
                        "event_time": ev_time,
                        "parent_event": parent or None,
                    }
                    # LLM 若漏了事件节点，补进 nodes，保证边端点存在
                    if not any(n.get("id") == ev_summary for n in nodes):
                        nodes.append({"id": ev_summary, "node_type": "事件"})
                    edges.extend(slot_edges)
                    logger.info(
                        f"[Memory] 事件框架: '{ev_summary}' "
                        f"time={ev_time or '?'} parent={parent or '-'}"
                    )

            return {
                "nodes": nodes,
                "edges": edges,
                "assertion_type": assertion_type,
                "event": event_info,
            }

        except Exception as e:
            logger.exception(f"[Memory] 节点/边处理异常: {e}")
            return {"nodes": [], "edges": [], "error": str(e)}

    @staticmethod
    def split_narrative(text: str, chunk_size: int = 600) -> list:
        """长叙事按句子边界切分为 ≤chunk_size 的段。"""
        import re as _re
        sents = _re.split(r'(?<=[。！？!?\n])', text.strip())
        chunks, cur = [], ''
        for s in sents:
            if not s.strip():
                continue
            if len(cur) + len(s) > chunk_size and cur:
                chunks.append(cur)
                cur = s
            else:
                cur += s
        if cur.strip():
            chunks.append(cur)
        return chunks

    def extract_narrative(self, text: str) -> dict:
        """叙事分段抽取：长文本按段调用 NARRATIVE_EXTRACT，合并事件序列。"""
        from langchain_core.prompts import ChatPromptTemplate
        from prompt_templates import build_prompt
        chunks = self.split_narrative(text)
        story, characters, events = None, [], []
        system = build_prompt("narrative_extract")
        for ci, chunk in enumerate(chunks):
            try:
                prompt = ChatPromptTemplate.from_messages(
                    [("system", system),
                     ("human", "【第 {{idx}} 段（共 {{total}} 段）】\n{{chunk}}")],
                    template_format="mustache")
                import fas_log
                with fas_log.llm_purpose("narrative_extract"):
                    resp = (prompt | self.chat_llm).invoke(
                        {"idx": str(ci + 1), "total": str(len(chunks)), "chunk": chunk})
                raw = resp.content if hasattr(resp, 'content') else str(resp)
                if raw.startswith("```"):
                    raw = "\n".join(raw.split("\n")[1:-1])
                data = _json.loads(raw.strip())
                if not isinstance(data, dict):
                    continue
            except Exception as e:
                logger.warning(f"[Narrative] 段 {ci+1} 抽取失败: {e}")
                continue
            if data.get("story") and not story:
                story = data["story"]
            for c in data.get("characters") or []:
                if c and c not in characters:
                    characters.append(c)
            for ev in data.get("events") or []:
                if isinstance(ev, dict) and ev.get("title"):
                    ev["_chunk"] = ci
                    events.append(ev)
        return {"story": story, "characters": characters, "events": events,
                "chunks": len(chunks)}

    def _invoke_with_context(self, system_prompt: str, user_prompt: str,
                             recent: list, native: bool, capture_branch: str):
        """回答调用统一出口：native=True 走原生多轮（system + 近期真实轮次 +
        末条 human=认知块+本轮输入），False 走经典单条 system+human（逐字旧路径）。"""
        _capture_prompt(capture_branch, system_prompt, user_prompt)
        # 出处池 = 模型这一轮真正看到的全部文本（system+认知块+本轮+近期轮次）。
        # 用于"引用原话须有出处"出口闸：她写的“你说X”，X 若不在此池内=凭空杜撰。
        pool = system_prompt + "\n" + user_prompt
        # 出处池只算“用户真的说过”的原生 user 轮；绝不把 Haru 自己历史回复
        # 当证据（否则她上轮编的“你说过X”会被下轮当成X的出处→自我验证死循环）。
        if native and recent:
            pool += "\n".join(str(t.get("user_input", "")) for t in recent)
        if native and recent:
            msgs = [{"role": "system", "content": system_prompt}]
            msgs += _recent_as_turns(recent)
            msgs += [{"role": "user", "content": user_prompt}]
            resp = self._chat().invoke(msgs)
        else:
            tpl = ChatPromptTemplate.from_messages([
                ("system", system_prompt), ("human", "{input}")])
            resp = (tpl | self._chat()).invoke({"input": user_prompt})
        ans = resp.content if hasattr(resp, "content") else str(resp)
        ans = _strip_unsupported_user_quotes(ans, pool, capture_branch)
        # 经历/归因逐句核验（P5.13 装配层注入；未注入=不启用）。回答不静默：
        # 只把无据的那几句摘掉，剩下的原样答——用户问了就必须答。
        _gf = getattr(self, "grounding_filter", None)
        if _gf:
            try:
                ans = _gf(ans)
            except Exception as _ge:                    # noqa: BLE001
                logger.debug("[NLP] 经历核验钩子异常（原样返回）: %r", _ge)
        return ans

    def answer_question(self, original_text: str, topk_nodes: list, topk_edges: list = None,
                        context_type: str = None, cognitive_context: dict = None,
                        mode: str = None, attention_context: dict = None,
                        native_dialogue: bool = False) -> str:
        logger.info("[Answer] 开始生成回答")
        try:
            if cognitive_context is None:
                cognitive_context = {}

            topk_node_ids = set()
            topk_str = ""
            _has_quotable = 0
            for i, n in enumerate(topk_nodes[:15]):
                act_val = getattr(n, 'activation', 0.0)
                nid = getattr(n, 'id', str(n))
                lbl = getattr(n, 'label', '')
                # 能力节点自带"我能做什么"的说明——读成能力本身，而不是一个裸标签
                _extra = getattr(n, 'extra_attrs', {}) or {}
                _cap = _extra.get("description", "") if _extra.get("self_capability") else ""
                _cap_str = f" ｜ 我能做的事: {_cap}" if _cap else ""
                # 状态节点的**值**必须一起给：只给"Haru的位置"这个标签，语言层
                # 只能猜坐标（实测她答成"我在Haru这里，和你一起"）。通用规则：
                # 凡是带 extra_attrs.value 的节点都渲染成「槽位 = 值」。
                _val = _extra.get("value")
                _val_str = f" = {_val}" if _val not in (None, "") else ""
                # ── 出处标签（provenance）·根因2 修复 2026-10-29 ──
                # 让语言模型知道每条记忆"能不能当作『用户说过』"：只有逐字的
                # 用户话语 / 社交证据原话才是依据；curiosity_auto 推断、摘要、
                # 无 text 的裸概念、Haru 自己生成的，都不能被说成"你说过X"。
                _src = str(_extra.get("source", "") or "")
                _txt = (str(_extra.get("text", "") or "")
                        or str(_extra.get("attr_evidence", "") or ""))
                if _src == "social_import":
                    _prov = "用户社交记录·原话可引"
                elif str(nid).startswith("话语_"):
                    _prov = "用户原话·可引"
                elif _src in ("curiosity_auto", "curiosity", "summary",
                              "auto", "claude_prior", "induction") or \
                        (not _src and not _txt):
                    _prov = "系统推断/摘要·不可当用户原话"
                else:
                    _prov = "记忆(非逐字·勿当原话引用)"
                _quote = ""
                if _prov in ("用户原话·可引", "用户社交记录·原话可引") and _txt.strip():
                    _quote = f" 原话:{_txt.strip()[:120]}"
                    _has_quotable += 1
                # 交际状态标记（2026-10-31 P2）：这条命题对用户处于什么
                # 接地阶段——帮她不重复解释、不假装用户不知道、不把异议
                # 当已解决。只标注，不约束被动回答。
                try:
                    import comm_state as _cst
                    _cgtag = _cst.cg_tag(n)
                except Exception:                    # noqa: BLE001
                    _cgtag = ""
                topk_str += (f"{i+1}. {nid}{_val_str} (激活度:{act_val:.4f}, "
                             f"标签:{lbl}, 出处:{_prov}){_quote}{_cgtag}{_cap_str}\n")
                topk_node_ids.add(nid)
            # 证据缺席必须显式说：检索里一条"可引"用户原话都没有时，"我说过X吗"
            # 的正确答案就是"没印象"——留白会被语言模型拿诱导问句自由补全成
            # 一段假记忆（2026-10-29 实测：概念删干净后她编出了火球/瞬移/护盾70%）。
            if topk_nodes[:15] and not _has_quotable:
                topk_str += ("（注：以上没有一条是可引的用户原话。若 ta 问"
                             "\u201c我说过X吗/你还记得我说过啥\u201d，如实说没印象、"
                             "没找到记录；绝不顺着问句编 ta 说过的内容。）\n")
            elif _has_quotable:
                # 细节边界（2026-10-29 残留①：真原话+假语气的复合杜撰）：可引的
                # 只有逐字原话本身；ta 的语气/动机/场景/行为没有逐字记录=不存在。
                topk_str += ("（边界：只有上面标\u201c原话:\u201d的字面内容可以引用；"
                             "ta 当时的语气、心情、动机、场景、没说过的措辞都没有记录，"
                             "不得补写。)\n")

            topk_edge_str = ""
            if topk_edges:
                knowledge_edges = [
                    e for e in topk_edges
                    if (getattr(e, 'src', e.get('src', '') if isinstance(e, dict) else '') in topk_node_ids
                        and getattr(e, 'dst', e.get('dst', '') if isinstance(e, dict) else '') in topk_node_ids)
                ]
                if knowledge_edges:
                    topk_edge_str = "\n【Top-K 节点间关系边】\n"
                    for i, e in enumerate(knowledge_edges[:20]):
                        src = getattr(e, 'src', e.get('src', '') if isinstance(e, dict) else '')
                        dst = getattr(e, 'dst', e.get('dst', '') if isinstance(e, dict) else '')
                        rel = getattr(e, 'relation', e.get('relation', '') if isinstance(e, dict) else '')
                        w = getattr(e, 'weight', e.get('weight', 0) if isinstance(e, dict) else 0)
                        act = getattr(e, 'activation', e.get('activation', 0) if isinstance(e, dict) else 0)
                        # 主张等级标注（M1 2026-11-21）：未核实声称必须让语言
                        # 层看见——实测缺标注时模型把来源声称当确定事实回答，
                        # 甚至编造第三方（"昆仑集团收购"幻觉案）。零 extra_attrs
                        # 的旧边零变化。
                        _xa = getattr(e, 'extra_attrs', {}) or {}
                        _mark = ""
                        if _xa.get("fact") or _xa.get("claim"):
                            _claim = str(_xa.get("claim") or "")
                            _tier = {"source_claim": "未核实声称（只能转述"
                                     "说'新闻这么讲'，绝不能当事实断定）",
                                     "user_report": "用户转述",
                                     "self_restatement": "系统复述（未核实）"
                                     }.get(_claim,
                                           "已核实" if _xa.get("verified")
                                           else "未核实")
                            _mark = f" ｜ 主张:{_tier}"
                        _exc = str(_xa.get("excerpt") or "")[:60]
                        if _exc:
                            _mark += f" ｜ 原文:{_exc}"
                        topk_edge_str += (f"{i+1}. {src} -[{rel}]-> {dst} "
                                          f"(边权:{w:.2f}, 激活:{act:.2f})"
                                          f"{_mark}\n")

            # ── 时序认知块（M2 2026-11-21）：事件时间进回答上下文 ──
            # 只用 topk 事件节点自带的结构化时间（event_time=发生时间，
            # reported_at=报道时间），两者区分；缺时间如实标"未知"——
            # 语言层从此能回答"最近/以前/何时"类问题而不混淆先后。
            _temporal_hint = any(k in str(original_text or "") for k in (
                "现在", "最近", "目前", "当前", "以前", "之前", "历史",
                "变化", "什么时候", "何时", "先后", "接着", "后来"))
            _ev_nodes = [n for n in topk_nodes[:15]
                         if (getattr(n, "extra_attrs", {}) or {})
                         .get("type") == "world_event"]
            if _temporal_hint and _ev_nodes:
                _tl_lines = []

                def _ev_time_key(_n):
                    _a = getattr(_n, "extra_attrs", {}) or {}
                    return str(_a.get("event_time")
                               or _a.get("reported_at") or "9999")

                _ev_sorted = sorted(_ev_nodes, key=_ev_time_key)
                for _ev in _ev_sorted[:6]:
                    _ea = getattr(_ev, "extra_attrs", {}) or {}
                    _et = str(_ea.get("event_time") or "未知")
                    _ra = str(_ea.get("reported_at") or "未知")
                    _basis = str(_ea.get("event_time_basis") or "")
                    _et_s = _et + ("（原文标注）" if _basis == "explicit"
                                   else "（按阅读时点解析）"
                                   if _basis == "relative_resolved"
                                   else "（未知——证据里没有明确日期）"
                                   if _et == "未知" else "")
                    _claim_t = {"source_claim": "来源声称·未核实",
                                "user_report": "用户转述",
                                "self_restatement": "系统复述"}.get(
                        str(_ea.get("claim") or ""), "未核实")
                    _tl_lines.append(
                        f"- {_ea.get('actor', '')}"
                        f"{_ea.get('action', '')}"
                        f"{('于' + str(_ea.get('object'))) if _ea.get('object') else ''}"
                        f"｜发生时间:{_et_s}｜报道(看到)时间:{_ra[:16]}"
                        f"｜主张:{_claim_t}")
                if _tl_lines:
                    topk_edge_str += ("\n【事件时间线】（发生时间≠报道时间；"
                                      "标注'未知'的是证据里没有日期，不要编）\n"
                                      + "\n".join(_tl_lines) + "\n")

            # ── 构建认知上下文块 ──
            # P5.22 L2：证据清单尾部注入（app 已按开关装配；缺键=零变化）
            _led = str(cognitive_context.get("evidence_ledger") or "")
            _rblk = str(cognitive_context.get("reasoning_block") or "")
            cog_str = f"""【交流认知分析】
言外行为: {cognitive_context.get('illocutionary_act', 'assertive')}
对话行为: {cognitive_context.get('dialogue_act', 'information_statement')}
回应期待: {cognitive_context.get('response_expectation', 'medium')}
建议目标: {', '.join(cognitive_context.get('suggested_reply_goals', ['acknowledge']))}
"""
            if _led:
                cog_str = cog_str + chr(10) + _led
            if _rblk:
                # 推理邻域块（reasoning.py）：分类/因果/默认-例外的推论路径
                cog_str = cog_str + chr(10) + _rblk

            # ── MODE（LLM 参与模式）与注意力上下文 ──
            # （Bug 修复 2026-09-19：此块原来在 cog_str 定义之前执行 `cog_str +=`，
            #  mode 或 attention_context 非空时必然 UnboundLocalError。移到定义后。）
            # A1 接线（2026-09-30,CON-1/CON-2）：历史上门控参数只认形参，而
            #  生产调用经 compile_for_language 只在 cognitive_context 里带
            #  attention_context/mode 键（4477 构建 → L2 编译 399 行）→ 形参
            #  恒空 → 本块永不渲染，七分区上下文与 demand 三层结构成死数据。
            #  现在：形参缺失时回退读 cognitive_context；config 门
            #  nlp_render_cognitive_context=False 整块跳过（精确回滚）。
            if mode or attention_context or cognitive_context.get("attention_context") \
                    or cognitive_context.get("mode"):
                try:
                    import config as _cfg
                    _render_cc = bool(getattr(_cfg.DEFAULT_CONFIG, "get",
                                              lambda k, d=None: None)(
                        "nlp_render_cognitive_context", True))
                except Exception:
                    _render_cc = True
                if _render_cc:
                    mode = mode or cognitive_context.get("mode") or "language"
                    attention_context = attention_context or \
                        cognitive_context.get("attention_context") or {}
                    mode_line = f"模式: {mode or 'language'}"
                    att_lines = []
                    att_keys = ("active_core", "recent_episodic", "self",
                                "emotion", "goal", "relevant_semantic",
                                "unknowns")
                    for k in att_keys:
                        v = attention_context.get(k)
                        if v:
                            if isinstance(v, (list, tuple)):
                                if k == "active_core":
                                    # 带激活度的核心激活（active_core 项是
                                    # {"id","act"} dict）——激活是有量纲的
                                    # 运行时状态量，与 topk 同一呈现风格；
                                    # 其余分区只给名（机制不外显原则）
                                    att_lines.append(
                                        f"{k}: " + ", ".join(
                                            (f"{x.get('id')}({x.get('act')})"
                                             if isinstance(x, dict)
                                             else str(x)) for x in v[:8]))
                                else:
                                    att_lines.append(f"{k}: " + ", ".join(
                                        (x if isinstance(x, str)
                                         else x.get("id", "")) for x in v[:8]))
                            else:
                                att_lines.append(f"{k}: {v}")
                    att_block = "\n".join(att_lines)
                    cog_str += (
                        "\n【认知状态】（图谱运行时状态；你的回答需基于此"
                        "作为语言实现）\n"
                        + mode_line + "\n" + att_block + "\n"
                    )
                    # 认知状态切片（2026-10-16）：上面是数值读数，这里是
                    # 念头本身的内容。被问"在想什么/在干嘛"据它如实回答；
                    # 思路流的性质是她的心理活动，不是外部事实。
                    _cstate = str(cognitive_context.get("cognitive_state") or "")
                    if _cstate:
                        cog_str += ("\n【我此刻心里正在想的事（这是内容的实况；"
                                    "据它如实回答，没有就说没有，不许编造；"
                                    "这些词是你内心的活动，不要原样念给用户）】\n"
                                    + _cstate[:1600] + "\n")
                    # ── 认知资源路由：demand/gap 三层结构（analyze_
                    # cognitive_demand 的产物,量化路由依据）。意识层消费
                    # 的是定性观感而非数值——这里只有 top 维度名,不暴露
                    # 强度数值（机制不外显原则）。
                    _cd = cognitive_context.get("cognitive_demand") or {}
                    _cg = cognitive_context.get("cognitive_gap") or {}
                    _cr = cognitive_context.get("cognitive_resource") or {}
                    _dim_zh = {"memory": "记忆", "knowledge": "知识",
                               "reasoning": "推理", "emotion": "情绪",
                               "social": "社交", "action": "行动",
                               "curiosity": "好奇", "self_model": "自我",
                               "language": "语言"}
                    if _cd or _cg:
                        _dtop = sorted(
                            ((k, v) for k, v in _cd.items()
                             if isinstance(v, (int, float)) and v >= 0.3),
                            key=lambda kv: -float(kv[1]))[:3]
                        _gtop = sorted(
                            ((k, v) for k, v in _cg.items()
                             if isinstance(v, (int, float)) and v >= 0.3),
                            key=lambda kv: -float(kv[1]))[:2]
                        _route_lines = []
                        if _dtop:
                            _route_lines.append(
                                "认知资源需求: " + "、".join(
                                    _dim_zh.get(k, k) for k, _ in _dtop))
                        if _gtop:
                            _route_lines.append(
                                "缺口: " + "、".join(
                                    _dim_zh.get(k, k) for k, _ in _gtop))
                        if _cr.get("llm_reasoning", 0) >= 0.55:
                            _route_lines.append("资源定档: 高阶推理")
                        elif _cr.get("llm_interpret", 0) >= 0.45:
                            _route_lines.append("资源定档: LLM 解释")
                        elif _cr.get("llm_language", 0) >= 0.4:
                            _route_lines.append("资源定档: 语言实现")
                        elif _cr:
                            _route_lines.append("资源定档: 图谱自足")
                        if _route_lines:
                            cog_str += (
                                "\n【认知资源路由】（认知层先行分析,投影"
                                "参考——回答仍以实际交流情境为准,不被它"
                                "锁死）\n" + "\n".join(_route_lines) + "\n"
                            )

            # ── 言外行为的图谱投影（speech_act_graph：本轮话语在认知场
            # 点亮了什么——状态呈现，不是"指令→必须行动"的硬映射）──
            _sa = cognitive_context.get("speech_act_landscape") or {}
            if _sa.get("concept"):
                _co = "、".join(
                    f"{c.get('id')}(激活 {c.get('act')})"
                    for c in (_sa.get("coactivated") or [])[:6])
                cog_str += f"""
【言外行为·图谱】本轮话语在图谱中的言外行为=「{_sa['concept']}」
（概念激活 {_sa.get('activation')}）；由它扩散共激活：{_co or '暂无明显共激活'}。
这是当前认知状态的投影——回应姿态由全部激活共同参与竞争后决定，
概念被点亮不等于必须照做。
"""

            # ── 发言提纲（认知层定型的说话计划；措辞自由、内容边界不自由）──
            _ot = cognitive_context.get("outline") or {}
            if _ot.get("move"):
                _ol = [f"- 姿态：{_ot.get('move')}"
                       + (f"；意图：{_ot.get('intent')}" if _ot.get("intent") else "")
                       + (f"；长度：{_ot['length']}" if _ot.get("length") else "")]
                for _m in (_ot.get("must") or [])[:5]:
                    _ol.append(f"- 必须交代：{_m}")
                for _n in (_ot.get("must_not") or [])[:4]:
                    _ol.append(f"- 禁止：{_n}")
                _ol.append("- 语气：以当前心情为自然依据（禁止报告内部机制）")
                cog_str += chr(10) + "【发言提纲】（这轮话的计划已由认知层定型；你只决定措辞）" + chr(10) + chr(10).join(_ol) + chr(10)

            # ── Reflection Evolution R3: 行为倾向注入 ──
            # §十六 机制不外显：只给中文行为名与定性强度词，不暴露
            # strength/activation 数值、不出现"disposition/倾向边权"等术语——
            # 倾向的影响靠图激活实现，这里是让她"自然地更倾向这么做"，
            # 而不是"根据我的 disposition 我应该…"。
            tendencies = cognitive_context.get("behavior_tendencies") or []
            if tendencies:
                _bhv_zh = {"respond": "回应", "ask": "追问", "acknowledge": "确认",
                           "elaborate": "详述", "empathize": "共情", "share": "分享",
                           "continue": "延续话题", "end": "收尾", "silence": "安静",
                           "explore": "主动探索"}

                def _qual(t):
                    s = float(t.get("strength") or 0)
                    if t.get("status") == "stable" and s >= 0.6:
                        return "是她比较自然的做法"
                    if s >= 0.4:
                        return "她最近常这么做"
                    return "她可以顺手这么做"

                def _t_name(t):
                    # 图谱行动概念名优先（提议出的新行动有中文名），
                    # 其次 LEGACY 中文表，最后原样
                    return (t.get("label")
                            or _bhv_zh.get(t.get("behavior"),
                                           t.get("behavior")))
                tend_lines = "、".join(
                    f"{_t_name(t)}"
                    f"（{_qual(t)}）" for t in tendencies)
                cog_str += f"""
【她此刻的自然倾向】（从经历中形成，自然地体现，不要复述或解释这个倾向本身）
{tend_lines}
"""

            # ── 网络搜索动作结果注入（网络搜索节点执行产物）──
            web_results = cognitive_context.get("web_results") or []
            if web_results:
                web_lines = "\n".join(
                    f"{i+1}. {r.get('title','')}\n   {r.get('snippet','')[:200]}\n   来源: {r.get('url','')[:100]}"
                    for i, r in enumerate(web_results[:5]))
                cog_str += f"""
【网络搜索结果】（来自互联网的实时信息，非图谱记忆；只有用户明确在问外部信息时才可引用——闲聊/感受/回忆类问题不得用它作答；引用时须与图谱知识区分）
{web_lines}
"""

            # ── 文件操作动作结果注入（文件操作节点执行产物）──
            fa = cognitive_context.get("file_action")
            if fa:
                if fa.get("ok"):
                    _fa_verb = "覆盖写入" if fa.get("overwritten") else "创建"
                    cog_str += f"""
【动作执行结果】你刚刚完成了文件操作：已{_fa_verb}文件 {fa.get('path')}（{fa.get('size', 0)} 字符）。请在回答中用第一人称自然告知用户完成情况。
"""
                else:
                    cog_str += f"""
【动作执行结果】你尝试执行文件操作但失败了：{fa.get('error', '未知原因')}。请在回答中诚实告知用户失败与原因。
"""

            # ── 屏幕感知结果注入（看屏幕节点执行产物）──
            eye_result = cognitive_context.get("eye_result")
            if eye_result:
                items = eye_result.get("items") or []
                eye_lines = "\n".join(
                    f"- 「{it.get('text','')[:60]}」 位于屏幕 ({it['center'][0]},{it['center'][1]})"
                    for it in items[:12])
                cog_str += f"""
【你刚看到的屏幕内容】（你的眼睛刚截屏识别，共 {eye_result.get('count', 0)} 条文字；回答时用第一人称描述你看到了什么）
{eye_lines}
"""

            # ── 回应约束（交流决策层生成，图谱/行为信号）──
            rc = cognitive_context.get("response_constraints") or []
            if rc:
                rc_map = {
                    "no_question": "不要向用户提问——当前没有真实的信息需求；用共鸣/确认/联想回应分享",
                    "ack_only": "只需简短确认（例如：好。两个字级别），不展开，不开启新话题",
                    "no_new_topic": "不要开启或提议任何新话题",
                    "minimal_len": "回应一两句话以内即可",
                }
                rc_lines = "\n".join(f"- {rc_map.get(c, c)}" for c in rc)
                cog_str += f"""
【回应约束】（来自你的交流决策，必须遵守）
{rc_lines}
"""

            # ── 时间轴事实（2026-10-30）：真实行动记录，回答"什么时候/
            #    上次干嘛"唯一的时间锚。没有这段，语言层只能拿节点"生于"
            #    日期猜时间（"前天/第三幕"编造实锤）──
            # P5.17 S2：主体事实与认识状态（与 L1/主动同源，派生自现有真源）
            _sf = cognitive_context.get("self_facts")
            if _sf:
                cog_str += "\n" + str(_sf) + "\n"
            _facts = cognitive_context.get("recent_facts") or []
            if _facts:
                cog_str += f"""
【最近真实行动】（来自时间轴，时间是真实的；说"我/用户做了X、何时做的"
只能引用这里或【近期对话】里存在的行——没列出的不要编时间、不要补细节）
{chr(10).join(f"- {ln}" for ln in _facts)}
"""

            # ── 近期对话（语境/指代依据；含 FAS 主动发言+被动答话，
            #    渲染走共用纯函数 render_recent_dialogue）──
            recent = cognitive_context.get("recent_dialogue") or []
            recent = [x for x in recent if x.get("user_input") or x.get("system_response")]
            if recent and not native_dialogue:
                # 展平进文本仅在【未走原生多轮】时做；走原生时这段历史改由
                # 消息数组承载，避免同一对话既原生又文本重复注入。
                # 主动话语的"(主动)"占位不得标成"用户："（2026-10-16 捕获实锤）
                dlg_lines = render_recent_dialogue(recent, 6, 80)
                cog_str += f"""
【近期对话】（每行标注真实发生时间；'你这话/刚才'等指代只适用于标注"刚刚"的行）
{dlg_lines}
"""

            # ── Minecraft 动作结果注入（状态感知：pending/queued 不得说成完成）──
            _act_ev = cognitive_context.get("action_evidence") or {}
            if not _act_ev.get("status") or _act_ev.get("status") == EV_NONE:
                _raw_act = cognitive_context.get("mc_action")
                _act_ev = (classify_action_evidence(_raw_act, source="turn:mc_action")
                           if _raw_act else {})
            if _act_ev.get("status") and _act_ev["status"] != EV_NONE:
                _line = render_action_evidence(_act_ev)
                if _line:
                    cog_str += chr(10) + _line + chr(10)

            # ── Minecraft 会话动作（端口请求/连接结果/取消）──
            mc_sess = cognitive_context.get("mc_session") or {}
            if mc_sess.get("request_message"):
                cog_str += f"""
【动作执行结果】你想进入 Minecraft 世界，请向用户请求局域网端口号：
"{mc_sess['request_message']}"
（自然地说出来，等待用户提供端口）
"""
            elif mc_sess.get("cancelled"):
                cog_str += """
【动作执行结果】用户决定暂不进入，自然地确认即可（如"好，那先不进了"），不追问。
"""
            elif mc_sess:
                _sess_ev = cognitive_context.get("session_evidence") or {}
                if not _sess_ev.get("status"):
                    _sess_ev = classify_action_evidence(mc_sess, source="turn:mc_session")
                _line = render_action_evidence(_sess_ev, default_desc="进入 Minecraft 世界")
                if _line:
                    cog_str += chr(10) + _line + chr(10)

            # ── 语音朗读结果（念没念成都如实措辞，不得假称出声过）──
            _ve = cognitive_context.get("voice_evidence") or {}
            _vline = render_action_evidence(_ve, default_desc="语音朗读")
            if _vline:
                cog_str += chr(10) + _vline + chr(10)

            # ── 交流决定（decision 分区：已经形成的裁决，语言层不许翻案）──
            _dec = cognitive_context.get("decision") or {}
            if _dec:
                _dl = [f"裁决={_dec.get('response_mode')}",
                       f"应回应={'是' if _dec.get('should_respond', True) else '否'}",
                       f"提问={'是' if _dec.get('ask_question') else '否'}"]
                if _dec.get("length_constraint"):
                    _dl.append(f"长度={_dec['length_constraint']}")
                _ai = _dec.get("action_intent")
                if _ai and _ai.get("action_type"):
                    _dl.append(f"行动意图={_ai['action_type']}({_ai.get('outcome') or '已受理'})")
                cog_str += f"""
【交流决定】（认知层已经做出的裁决，回答必须与之一致；是否回应、是否提问、
行动与结果都以这里为准，不要自行改变）
{'；'.join(_dl)}
"""

            # ── 世界状态（她在具身环境里的真实状态；未接入时不渲染）──
            # 与【当前心情】同级：都是"她此刻的状态"，不是知识、也不是能力清单。
            # 位置/状态类问题必须以此为准——不许猜。
            _ws = cognitive_context.get("world_state") or {}
            if _ws:
                _ws_lines = chr(10).join(f"- {k} = {v}" for k, v in _ws.items())
                cog_str += f"""
【世界状态】（你在游戏世界里的真实状态，来自感知；被问到位置/血量/手持物/附近有什么时，必须用这里的数值回答，不许猜测或含糊）
{_ws_lines}
"""

            # ── 当前心情（瞬态内部状态→语气依据，禁止报告机制）──
            mood = cognitive_context.get("mood")
            if mood:
                cog_str += f"""
【当前心情】{mood}——语气的自然依据，不直接向用户报告
"""

            # 自我能力不在这里渲染：能力是图谱节点（self_capability），
            # 随语义召回与扩散进入 Top-K，已由上方节点列表呈现。

            # ── 认知触发事件（触发器产物，llm_mode>=1 才到这里）──
            # 只呈现"发生了什么"和可用的动作结果；是否提及、怎么处理由你决定。
            _cog_events = cognitive_context.get("cognitive_events") or []
            if _cog_events:
                lines = []
                for ev in _cog_events[:3]:
                    _desc = (f"{ev.get('monitor_name') or ev.get('monitor_id')} "
                             f"{ev.get('previous')} → {ev.get('current')}")
                    _act = (ev.get("action_result") or {}).get("type")
                    _act_ok = (ev.get("action_result") or {}).get("ok")
                    lines.append(f"- {_desc}；触发动作: {_act}（{'完成' if _act_ok else '未完成'}）")
                cog_str += f"""
【认知触发】（你的状态检测器刚刚捕到的变化，已按触发规则处理；是否向用户提及由你决定）
{chr(10).join(lines)}
"""

            # ── 社交表达场景 ──
            is_social = (
                context_type == "social"
                or cognitive_context.get("illocutionary_act") == "expressive"
            )
            if is_social:
                # A 修复：社交路径同样注入图谱记忆——共情归共情，
                # 但输入含事实内容时（如"害怕离合器"），模型需要知识依据，
                # 否则只能靠参数知识裸猜（C2 事件根因）。
                _mem_block = ""
                if topk_str.strip():
                    _mem_block = f"""
【相关记忆】（以情感回应为主，事实以记忆为依据）
{topk_str}
{topk_edge_str}"""
                user_prompt = _redact_names(f"""{cog_str}{_mem_block}
【用户原始输入】
{original_text}

请根据以上认知分析自然回应：""")
                user_prompt = self._epistemic(user_prompt)

                answer_text = self._invoke_with_context(
                    SOCIAL_ANSWER_SYSTEM_PROMPT, user_prompt, recent,
                    native_dialogue, "answer_social")
                logger.info(f"[Answer] (社交) 生成完成: {answer_text[:120]}...")
                return self._epistemic_repair(answer_text.strip())

            # ── 知识/经历回应 ──
            user_prompt = _redact_names(f"""{cog_str}
【相关记忆】
{topk_str}
{topk_edge_str}
【用户原始输入】
{original_text}

请根据以上认知分析及你的记忆回应：""")
            user_prompt = self._epistemic(user_prompt)

            answer_text = self._invoke_with_context(
                ANSWER_SYSTEM_PROMPT, user_prompt, recent,
                native_dialogue, "answer")
            logger.info(f"[Answer] 生成完成: {answer_text[:120]}...")
            answer_text = self._epistemic_repair(answer_text.strip())
            return answer_text.strip()

        except Exception as e:
            logger.exception(f"[Answer异常] {e}")
            return f"[回答生成失败: {e}]"

    def _sanitize_expand_result(self, raw_data: Any) -> Dict[str, Any]:
        # graph_schema 沿用函数内延迟导入（避免模块加载期依赖），但只在函数
        # 入口导一次：原先两个循环体里各写一遍 `import graph_schema as _gs_rel`，
        # pyflakes 报 "import '_gs_rel' shadowed by loop variable"，且每个边都要
        # 走一次 import 语句。2026-11-04 收口到此处。
        import graph_schema as _gs_rel
        result = {
            "nodes": [],
            "edges": [],
            "node_meta": [],
            "edge_meta": []
        }

        if not isinstance(raw_data, dict):
            return result

        raw_nodes = raw_data.get("nodes", [])
        if isinstance(raw_nodes, list):
            nodes = []
            for x in raw_nodes:
                if isinstance(x, dict):
                    v = x.get("id", x.get("name", x.get("node", "")))
                else:
                    v = x
                v = str(v).strip()
                if v:
                    nodes.append(v)
            result["nodes"] = nodes
        result["nodes"] = [x for x in result["nodes"] if x]
        result["nodes"] = list(dict.fromkeys(result["nodes"]))

        raw_edges = raw_data.get("edges", [])
        if isinstance(raw_edges, list):
            edges = []
            for e in raw_edges:
                if not isinstance(e, dict):
                    continue
                src = str(e.get("src", e.get("from", e.get("source", "")))).strip()
                dst = str(e.get("dst", e.get("to", e.get("target", "")))).strip()
                rel = str(e.get("type", e.get("relation", e.get("predicate", "关联")))).strip() or "关联"
                rel = _gs_rel.normalize_relation(rel)
                w = e.get("weight", 0.5)
                try:
                    w = float(w)
                    w = max(0.0, min(1.0, w))
                except Exception:
                    w = 0.5
                item = {
                    "src": src,
                    "dst": dst,
                    "type": rel,
                    "relation": rel,
                    "weight": w
                }
                conf = e.get("confidence", None)
                if conf is not None:
                    try:
                        item["confidence"] = max(0.0, min(1.0, float(conf)))
                    except (ValueError, TypeError):
                        pass
                reason = e.get("reason", None)
                if reason is not None:
                    item["reason"] = str(reason)[:300]
                if src and dst and src != dst:
                    edges.append(item)
            result["edges"] = edges

        node_meta = raw_data.get("node_meta", raw_data.get("nodes_meta", []))
        if isinstance(node_meta, list):
            nm = []
            for it in node_meta:
                if not isinstance(it, dict):
                    continue
                nid = str(it.get("id", it.get("node", ""))).strip()
                if not nid:
                    continue
                item = {"id": nid}
                conf = it.get("confidence", None)
                if conf is not None:
                    try:
                        item["confidence"] = max(0.0, min(1.0, float(conf)))
                    except (ValueError, TypeError):
                        pass
                reason = it.get("reason", None)
                if reason is not None:
                    item["reason"] = str(reason)[:300]
                nm.append(item)
            result["node_meta"] = nm

        edge_meta = raw_data.get("edge_meta", [])
        if isinstance(edge_meta, list):
            em = []
            for it in edge_meta:
                if not isinstance(it, dict):
                    continue
                src = str(it.get("src", "")).strip()
                dst = str(it.get("dst", "")).strip()
                rel = str(it.get("type", it.get("relation", ""))).strip()
                rel = _gs_rel.normalize_relation(rel) if rel else rel
                if not (src and dst and rel):
                    continue
                item = {"src": src, "dst": dst, "type": rel, "relation": rel}
                conf = it.get("confidence", None)
                if conf is not None:
                    try:
                        item["confidence"] = max(0.0, min(1.0, float(conf)))
                    except (ValueError, TypeError):
                        pass
                reason = it.get("reason", None)
                if reason is not None:
                    item["reason"] = str(reason)[:300]
                em.append(item)
            result["edge_meta"] = em

        return result

    def expand_concept(self, word: str, context: str = "") -> dict:
        """
        【学习模块专属方法】利用大模型围绕指定核心词推理生成高质量的邻居实体与关系链路。
        context 为可选的附加说明，帮助 LLM 消歧（如'这是一款Steam生存游戏'），
        但不影响图谱中节点的名字。
        """
        # Architecture Refactor 0.1: 使用统一 CONCEPT_EXPAND 模板
        system_prompt = CONCEPT_EXPAND
        # 构建带可选上下文的用户消息
        if context:
            user_msg = f'请围绕核心词汇进行高质量关联知识扩充：{word}\n\n【附加说明】{context}'
        else:
            user_msg = f'请围绕核心词汇进行高质量关联知识扩充：{word}'

        prompt = ChatPromptTemplate.from_messages([
            ('system', system_prompt),
            ('user', '{{input}}')
        ], template_format="mustache")

        try:
            chain = prompt | self._expand() | JsonOutputParser()
            raw = chain.invoke({'input': user_msg})
            return self._sanitize_expand_result(raw)
        except Exception as e:
            logger.error(f'LLM 扩充概念失败: {e}')
            return {'nodes': [], 'edges': []}

    def get_logs(self):
        return self.logs

    def ask(self, task: str, user_input: str) -> str:
        """Architecture Refactor 0.1: 通用 LLM 问答接口。

        供 self_graph、curiosity_engine 等模块使用，通过统一 Prompt 模板
        调用 LLM，避免各模块自行拼接 prompt。
        """
        from prompt_templates import build_prompt
        from langchain_core.prompts import ChatPromptTemplate

        system_prompt = build_prompt(task)
        if not system_prompt:
            logger.warning(f"[Ask] 未知任务模板: {task}，回退到纯文本模式")
            system_prompt = "你是 Fascinator 认知图谱系统。请简洁回答。"

        prompt = ChatPromptTemplate.from_messages([
            ("system", system_prompt),
            ("human", "{{input}}")
        ], template_format="mustache")
        chain = prompt | self.chat_llm
        response = chain.invoke({"input": user_input})
        answer_text = response.content if hasattr(response, 'content') else str(response)
        return answer_text.strip()

# =========================
# Main 函数用于测试
# =========================
def main():
    print("🚀 初始化 NLP 处理器...")
    nlp = NLPProcessor(model="qwen2.5:7b-instruct-q5_k_m")

    print("💡 输入句子进行测试 (输入 'quit' 退出):")

    while True:
        try:
            text = input("\n📝 请输入: ").strip()

            if text.lower() in ['quit', 'exit', 'q']:
                print("👋 再见！")
                break

            if not text:
                continue

            result = nlp.process(text)

            print("\n" + "=" * 50)
            print("🧠 解析结果:")
            print(f"🗣️  言语行为: {result['speech_act']}")

            if result['nodes']:
                print(f"📌 节点 ({len(result['nodes'])}):")
                for node in result['nodes']:
                    print(f"   - {node}")
            else:
                print("📌 节点: 无")

            if result['edges']:
                print(f"🔗 边 ({len(result['edges'])}):")
                for edge in result['edges']:
                    print(f"   {edge['src']} --[{edge['type']} ({edge['weight']})]--> {edge['dst']}")
            else:
                print("🔗 边: 无")
            print("=" * 50)

        except KeyboardInterrupt:
            print("\n\n👋 检测到退出信号，再见！")
            break
        except Exception as e:
            logger.error(f" 发生错误: {e}")
            continue


if __name__ == "__main__":
    main()



