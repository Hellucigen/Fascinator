# llm_provider.py — Multi-provider LLM backend for Fascinator
# ============================================================================
# Providers: MiMo / DeepSeek (cloud); Ollama 分离至 ollama_backend.py（按需启用）.
# All backends expose a consistent interface: invoke(prompt) -> str
# ============================================================================

import os
import logging
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)

# 运行时 config 共享引用（app.py 启动注入）：思考开关等参数热切即生效。
_RUNTIME_CONFIG: dict = {}


def configure(config: dict):
    global _RUNTIME_CONFIG
    _RUNTIME_CONFIG = config if isinstance(config, dict) else {}


class LLMBackend(ABC):
    """Abstract LLM backend interface."""

    @abstractmethod
    def invoke(self, prompt) -> str:
        """Invoke the LLM with a LangChain prompt and return raw output."""
        pass

    @abstractmethod
    def bind(self, **kwargs):
        """Return a copy of this backend with bound kwargs (for JSON mode etc)."""
        pass

    @property
    @abstractmethod
    def model_name(self) -> str:
        pass


# ── P5.12 主动通道熔断（2026-11-02）────────────────────────────────────
# 只治"确定性失败的无界重试"：同一供应商连续失败到阈值 → **只暂停主动发起
# 的 LLM 调用**（purpose 以 "proactive" 开头），用户-initiated 的对话永不走
# 这道闸。暂停期过后放行**一次探测**（不是重试风暴）：探测成功即闭合，
# 失败则按指数退避重开（封顶 circuit_max_s）。状态仅内存、按供应商计，
# 不给每条 CI 各自计数器。
_CIRCUIT = {}                # label -> {"fails","open_until","backoff_s","probing"}
CIRCUIT_FAIL_THRESHOLD = int(os.environ.get("FAS_CIRCUIT_FAILS", "3"))
CIRCUIT_BASE_S = float(os.environ.get("FAS_CIRCUIT_BASE_S", "60"))
CIRCUIT_MAX_S = float(os.environ.get("FAS_CIRCUIT_MAX_S", "900"))


class ProactivePausedError(RuntimeError):
    """主动表达被熔断闸拦下（未发起网络请求，不计入失败数）。"""


def _circuit_state(label: str) -> dict:
    st = _CIRCUIT.get(label)
    if st is None:
        st = _CIRCUIT[label] = {"fails": 0, "open_until": 0.0,
                                "backoff_s": CIRCUIT_BASE_S, "probing": False}
    return st


def proactive_circuit_gate(label: str, now=None):
    """主动调用前的闸。返回 None=放行；返回 dict=暂停（含状态明细）。

    暂停到期 → 放行一次探测（probing=True 占据该窗口，直到结果记账闭合/重开）。
    """
    import time as _t
    now = _t.time() if now is None else now
    st = _circuit_state(label)
    if st["open_until"] <= 0:
        return None
    if now < st["open_until"]:
        return dict(st, paused_s=round(st["open_until"] - now, 1))
    if st["probing"]:
        # 上一次探测还没有结果（并发/未记账）→ 继续暂停，不叠加请求
        return dict(st, paused_s=round(st["open_until"] + 5 - now, 1))
    st["probing"] = True
    return None


def proactive_circuit_note(label: str, *, ok: bool):
    """调用结果记账：成功→闭合清零；失败→累计并按需开闸（指数退避）。"""
    import time as _t
    import fas_log as _fl
    st = _circuit_state(label)
    was_open = st["open_until"] > 0
    if ok:
        if was_open or st["fails"]:
            _fl.emit(_fl.LLM, "WARNING", "llm_circuit_closed",
                     f"{label} llm_circuit_closed 主动通道恢复",
                     provider=label, fails_cleared=st["fails"])
        st.update(fails=0, open_until=0.0, backoff_s=CIRCUIT_BASE_S,
                  probing=False)
        return
    st["probing"] = False
    st["fails"] += 1
    if st["fails"] >= CIRCUIT_FAIL_THRESHOLD:
        st["backoff_s"] = min(CIRCUIT_MAX_S,
                              st["backoff_s"] if st["open_until"] == 0
                              else st["backoff_s"] * 2)
        st["open_until"] = _t.time() + st["backoff_s"]
        _fl.emit(_fl.LLM, "ERROR", "llm_circuit_opened",
                 f"{label} llm_circuit_opened 主动通道暂停 {st['backoff_s']:.0f}s",
                 provider=label, fail_streak=st["fails"],
                 pause_s=round(st["backoff_s"], 1))


# ── O8 被动通道熔断（2026-11-29 性能审计）────────────────────────────
# 任务书要求为被动对话补熔断与退避。设计约束（与 P5.12 红线兼容）：
#  · 只计**供应商级故障**（_failoverable 一类：连接/超时/429/5xx/401/403）
#    ——请求本身的问题（400/404/代码错误）绝不计；
#  · 阈值更宽（5 连败 vs 主动 3）、暂停更短（60s 起，封顶 600s）：
#    被动对话是用户在等，开闸后快速失败走既有降级路径，绝不 8 分钟挂回合；
#  · 到期放行一次探测，成功闭合（与主动语义一致）；状态仅内存按供应商计。
_PASSIVE_CIRCUIT = {}
PASSIVE_CIRCUIT_FAILS = int(os.environ.get("FAS_PASSIVE_CIRCUIT_FAILS", "5"))
PASSIVE_CIRCUIT_BASE_S = float(os.environ.get(
    "FAS_PASSIVE_CIRCUIT_BASE_S", "60"))
PASSIVE_CIRCUIT_MAX_S = float(os.environ.get(
    "FAS_PASSIVE_CIRCUIT_MAX_S", "600"))


class PassivePausedError(RuntimeError):
    """被动对话被供应商级熔断拦下（未发起网络请求）——上层走既有降级路径。"""


def _passive_state(label: str) -> dict:
    st = _PASSIVE_CIRCUIT.get(label)
    if st is None:
        st = _PASSIVE_CIRCUIT[label] = {
            "fails": 0, "open_until": 0.0,
            "backoff_s": PASSIVE_CIRCUIT_BASE_S, "probing": False}
    return st


def passive_circuit_gate(label: str, now=None):
    """被动调用前的闸。返回 None=放行；返回 dict=暂停（含状态明细）。"""
    import time as _t
    now = _t.time() if now is None else now
    st = _passive_state(label)
    if st["open_until"] <= 0:
        return None
    if now < st["open_until"]:
        return dict(st, paused_s=round(st["open_until"] - now, 1))
    if st["probing"]:
        return dict(st, paused_s=round(st["open_until"] + 5 - now, 1))
    st["probing"] = True
    return None


def passive_circuit_note(label: str, *, ok: bool):
    """被动熔断记账：成功→闭合清零；供应商级失败→累计并按需开闸。"""
    import time as _t
    import fas_log as _fl
    st = _passive_state(label)
    was_open = st["open_until"] > 0
    if ok:
        if was_open or st["fails"]:
            _fl.emit(_fl.LLM, "WARNING", "llm_passive_circuit_closed",
                     f"{label} llm_passive_circuit_closed 被动通道恢复",
                     provider=label, fails_cleared=st["fails"])
        st.update(fails=0, open_until=0.0,
                  backoff_s=PASSIVE_CIRCUIT_BASE_S, probing=False)
        return
    st["probing"] = False
    st["fails"] += 1
    if st["fails"] >= PASSIVE_CIRCUIT_FAILS:
        st["backoff_s"] = min(PASSIVE_CIRCUIT_MAX_S,
                              st["backoff_s"] if st["open_until"] == 0
                              else st["backoff_s"] * 2)
        st["open_until"] = _t.time() + st["backoff_s"]
        _fl.emit(_fl.LLM, "ERROR", "llm_passive_circuit_opened",
                 f"{label} llm_passive_circuit_opened 被动通道快速失败 "
                 f"{st['backoff_s']:.0f}s",
                 provider=label, fail_streak=st["fails"],
                 pause_s=round(st["backoff_s"], 1))


def _secret_api_key() -> str:
    """data/llm_secret.json 里的 api_key（只读，不覆盖、不回写）。
    failover 候选若只在该文件里有凭证（env 未导出），也应能被找到。"""
    import json as _json
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(here, "data", "llm_secret.json"),
              os.path.join(here, "FAS-Cognitive", "data", "llm_secret.json")):
        try:
            with open(p, encoding="utf-8") as f:
                return str(_json.load(f).get("api_key") or "").strip()
        except Exception:                              # noqa: BLE001
            continue
    return ""


def proactive_circuit_reset(label: str = None):
    """测试/运维用：清空熔断状态（label=None 清全部）。"""
    if label is None:
        _CIRCUIT.clear()
    else:
        _CIRCUIT.pop(label, None)


def proactive_circuit_state() -> dict:
    """观测用快照（不改变状态）。"""
    import time as _t
    now = _t.time()
    return {k: {"fail_streak": v["fails"],
                "open": v["open_until"] > now,
                "remaining_s": round(max(0.0, v["open_until"] - now), 1),
                "backoff_s": round(v["backoff_s"], 1)}
            for k, v in _CIRCUIT.items()}


class OpenAICompatBackend(LLMBackend):
    """OpenAI 兼容协议 API 后端基类（raw openai client，不依赖 langchain_openai）。

    子类通过类属性声明默认模型 / Base URL / 环境变量名。
    """
    _DEFAULT_MODEL = ""
    _DEFAULT_BASE_URL = ""
    _ENV_KEY = ""
    _ENV_URL = ""
    _LABEL = "OpenAICompat"
    # MiMo 等新式推理模型要求 max_completion_tokens 参数名
    _USE_MAX_COMPLETION_TOKENS = False

    def __init__(self, model: str = None,
                 api_key: str = None, base_url: str = None,
                 temperature: float = 0.1, max_tokens: int = 1024,
                 top_p: float = 0.9, json_mode: bool = False):
        self._model = model or self._DEFAULT_MODEL
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._top_p = top_p
        self._json_mode = json_mode
        # response_format 支持探测缓存：服务端不支持 json_object 时降级
        self._json_ok = True

        self._key = api_key or os.environ.get(self._ENV_KEY, "")
        self._url = base_url or os.environ.get(self._ENV_URL, self._DEFAULT_BASE_URL)

        # Use raw openai client (avoids langchain_openai version issues)
        self._llm = None
        import openai
        # P0-3（2026-10-12）：显式应用级超时（SDK 默认 600s 会拖死同步回合）
        # 与 max_retries=0——SDK 静默重试 2 次×最坏 10 分钟是"整轮无响应"的
        # 根源之一；瞬时故障改由 _create 的显式 failover 处理（可见、可记）。
        self._timeout_s = float(os.environ.get("FAS_LLM_TIMEOUT_S", "120"))
        self._raw_client = openai.OpenAI(api_key=self._key, base_url=self._url,
                                         timeout=self._timeout_s,
                                         max_retries=0)

    def _create(self, msgs: list):
        """调用出口包装（P5.12）：主动通道闸 + 供应商成败记账。

        - 闸只对 purpose 以 "proactive" 开头的调用生效；用户-initiated 的
          对话/问答永不在此停留（熔断不碰被动通道）。
        - 被闸拦下不发起网络请求，也不计入失败数（否则暂停期一过就自续）。
        - BudgetExhausted 是本地预算策略，不是供应商故障 → 不计熔断。
        """
        label = self._LABEL
        try:
            import fas_log as _fl
            purpose = str(_fl.current_purpose() or "")
        except Exception:                              # noqa: BLE001
            _fl, purpose = None, ""
        # 主动调用的识别：首选 purpose 前缀（生产由 fas_log.llm_purpose 标注）；
        # purpose 通道未装配（fas_log 未 setup）时退回调用点，保证闸不因观测
        # 缺失而失效——用户-initiated 的调用点不是 _express，不受影响。
        is_proactive = purpose.startswith("proactive")
        if not is_proactive and not purpose:
            is_proactive = _caller_hint() == "continuous_cognition._express"
        if is_proactive:
            gate = proactive_circuit_gate(label)
            if gate is not None:
                try:
                    _fl.emit(_fl.LLM, "WARNING", "llm_proactive_paused",
                             f"{label} llm_proactive_paused 主动通道熔断中",
                             provider=label, purpose=purpose or "unlabeled",
                             fail_streak=gate["fails"],
                             remaining_s=gate["paused_s"])
                except Exception:                      # noqa: BLE001
                    pass
                raise ProactivePausedError(
                    f"{label} 主动通道暂停（连续失败 {gate['fails']} 次，"
                    f"剩余 {gate['paused_s']:.0f}s）")
        else:
            # O8（2026-11-29 性能审计）：被动通道供应商级熔断——只在
            # 连接/超时/429/5xx/401/403 连续失败后快速失败走降级，
            # 绝不在供应商持续宕机时每回合烧满 120s×failover 链。
            gate = passive_circuit_gate(label)
            if gate is not None:
                try:
                    _fl.emit(_fl.LLM, "WARNING", "llm_passive_paused",
                             f"{label} llm_passive_paused 被动通道快速失败中",
                             provider=label, purpose=purpose or "unlabeled",
                             fail_streak=gate["fails"],
                             remaining_s=gate["paused_s"])
                except Exception:                      # noqa: BLE001
                    pass
                raise PassivePausedError(
                    f"{label} 被动通道快速失败（供应商连续故障 "
                    f"{gate['fails']} 次，剩余 {gate['paused_s']:.0f}s）")
        try:
            resp = self._create_inner(msgs)
        except (ProactivePausedError, PassivePausedError):
            raise
        except Exception as e:                         # noqa: BLE001
            if type(e).__name__ != "BudgetExhausted":
                proactive_circuit_note(label, ok=False)
                # O8：被动熔断只计供应商级故障（换供应商可能有用的一类）
                try:
                    if self._failoverable(e):
                        passive_circuit_note(label, ok=False)
                except Exception:                      # noqa: BLE001
                    pass
            raise
        proactive_circuit_note(label, ok=True)
        passive_circuit_note(label, ok=True)
        return resp

    def _create_inner(self, msgs: list):
        """统一发起 chat.completions.create，处理参数名与 json 降级。

        观测（fas_log，2026-09-22）：这里是一切云端 LLM 调用的唯一出口，
        逐调用记 provider/model/purpose/latency/tokens/重试/失败——
        纯旁路记录，返回值与异常语义与接入前逐字节一致。
        """
        import time as _time
        import fas_log as _fl
        kwargs = dict(
            model=self._model,
            messages=msgs,
            temperature=self._temperature,
            top_p=self._top_p,
        )
        if self._USE_MAX_COMPLETION_TOKENS:
            kwargs["max_completion_tokens"] = self._max_tokens
        else:
            kwargs["max_tokens"] = self._max_tokens
        if self._json_mode and self._json_ok:
            kwargs["response_format"] = {"type": "json_object"}
        # 千问思考链开关（2026-10-13 用户要求强关；config 可热切）：
        # enable_thinking=false 实测平台生效（0.55s、无 reasoning）。
        if self._LABEL == "Qwen":
            # 缺键默认 False：用户 2026-10-13 起明确要求强关思考，"关"才是安全默认
            kwargs["extra_body"] = {"enable_thinking": bool(
                (_RUNTIME_CONFIG or {}).get("qwen_enable_thinking", False))}
        _t0 = _time.perf_counter()

        # §5 预算闸：本月云端费用估算超阈值 → 快速失败（不重试不烧钱，
        # 上层走降级路径）。阈值 0/未配置=不限（默认零行为变化）。
        try:
            import usage_ledger as _ul
            _ul.guard()
        except Exception as _be:
            if type(_be).__name__ == "BudgetExhausted":
                raise
            # 账本模块自身故障不阻断语言主路（fail-open：陪伴可用性优先）

        def _evt(event, level, **extra):
            try:
                _fl.emit(_fl.LLM, level, event,
                         f"{self._LABEL} {self._model} {event}",
                         provider=self._LABEL, model=self._model,
                         msgs=len(msgs),
                         purpose=_fl.current_purpose() or "unlabeled",
                         caller=_caller_hint(),
                         latency_ms=round((_time.perf_counter() - _t0) * 1000),
                         **extra)
            except Exception:
                pass

        def _done(resp, retried=False):
            u = getattr(resp, "usage", None)
            try:
                fin = (resp.choices[0].finish_reason
                       if getattr(resp, "choices", None) else None)
                clen = (len(resp.choices[0].message.content or "")
                        if getattr(resp, "choices", None) else 0)
                _fl.bump("llm_calls")
                _fl.bump_trace("llm_calls")
                _evt("llm_call_finished", "INFO",
                     prompt_tokens=getattr(u, "prompt_tokens", None),
                     completion_tokens=getattr(u, "completion_tokens", None),
                     total_tokens=getattr(u, "total_tokens", None),
                     finish_reason=fin, resp_chars=clen, retried=retried)
            except Exception:
                pass
            # §5 用量账本（旁路记录，坏账不拖垮主路；本地调用记 transport=local）
            try:
                import usage_ledger as _ul
                _ul.record(provider=self._LABEL, model=self._model,
                           purpose=_fl.current_purpose() or "unlabeled",
                           latency_ms=round((_time.perf_counter() - _t0) * 1000),
                           prompt_tokens=getattr(u, "prompt_tokens", None),
                           completion_tokens=getattr(u, "completion_tokens", None),
                           ok=True)
            except Exception:
                pass
            return resp

        def _rec_fail(err):
            try:
                import usage_ledger as _ul
                _ul.record(provider=self._LABEL, model=self._model,
                           purpose=_fl.current_purpose() or "unlabeled",
                           latency_ms=round((_time.perf_counter() - _t0) * 1000),
                           ok=False, error=str(err)[:160])
            except Exception:
                pass

        try:
            return _done(self._raw_client.chat.completions.create(**kwargs))
        except Exception as e:
            # 服务端不支持 response_format 时去掉重试一次
            if "response_format" in kwargs:
                logger.warning(f"[{self._LABEL}] response_format 不支持，降级重试: {e}")
                _evt("llm_call_downgrade", "WARNING",
                     error=str(e)[:200], json_mode=True)
                self._json_ok = False
                del kwargs["response_format"]
                try:
                    return _done(self._raw_client.chat.completions.create(**kwargs),
                                 retried=True)
                except Exception as e2:
                    if self._failoverable(e2):
                        fb = self._failover(msgs, e2, _evt)
                        if fb is not None:
                            return _done(fb, retried=True)
                    _evt("llm_call_failed", "ERROR", error=str(e2)[:300],
                         retried=True, _with_exc=False)
                    _rec_fail(e2)
                    raise
            if self._failoverable(e):
                fb = self._failover(msgs, e, _evt)
                if fb is not None:
                    return _done(fb)
            _evt("llm_call_failed", "ERROR", error=str(e)[:300],
                 json_mode=("response_format" in kwargs), _with_exc=False)
            _rec_fail(e)
            raise

    # ── P0-3 failover（2026-10-12）：瞬时故障自动换供应商 ──────────────
    @staticmethod
    def _failoverable(err):
        """只对"换供应商可能有用"的故障 failover：连接/超时/429/5xx，
        以及**供应商级准入拒绝**（401/403——2026-11-02 P5.12：千问
        AccessDenied.Unpurchased 属"这家不行"而非"这个请求不行"，换一家
        有凭证的供应商正是正解；此前 403 被排除，导致确定性失败原样上抛、
        主动通道每 3s 无界重试）。请求本身的问题（400/404 与代码错误）
        仍原样上抛，绝不掩盖。"""
        import openai as _oai
        if isinstance(err, (_oai.APIConnectionError, _oai.APITimeoutError,
                            _oai.RateLimitError, _oai.InternalServerError,
                            _oai.AuthenticationError, _oai.PermissionDeniedError)):
            return True
        status = getattr(err, "status_code", None)
        return status in (401, 403, 429, 500, 502, 503, 504)

    def _failover(self, msgs, original_err, _evt):
        """按环境变量现存的其它供应商依次尝试一次；全失败返回 None。

        已知供应商注册表在模块尾部（MiMo/DeepSeek——与 llm_provider 现有
        凭证来源一致：data/llm_secret > 环境变量）。为最大兼容，failover
        请求不带 response_format（模板本就强制 JSON 文本）。
        """
        import openai
        import time as _time
        _secret = None
        _fb_n = 0
        for cls in _KNOWN_BACKEND_CLASSES:
            if cls is type(self):
                continue
            key = os.environ.get(cls._ENV_KEY, "")
            if not key and cls is QwenBackend:
                # 千问凭证常见形态是 data/llm_secret.json（app.py 注入构造参数，
                # 不进 env）——failover 时同一来源也要能看到（只读）。
                _secret = _secret if _secret is not None else _secret_api_key()
                key = _secret
            if not key:
                continue
            url = os.environ.get(cls._ENV_URL) or cls._DEFAULT_BASE_URL
            try:
                # O8（2026-11-29 性能审计）：failover 总预算——首个候选保
                # 持原超时，后续候选递减到 ≤45s，候选间 0.5s 退避。旧实现
                # 每个候选满血 120s 且零间隔，单次逻辑调用最坏 ≈8 分钟。
                _fb_n += 1
                _fb_timeout = self._timeout_s if _fb_n == 1 \
                    else min(self._timeout_s, 45.0)
                if _fb_n > 1:
                    _time.sleep(0.5)
                cli = openai.OpenAI(api_key=key, base_url=url,
                                    timeout=_fb_timeout, max_retries=0)
                fb_kwargs = dict(
                    model=cls._DEFAULT_MODEL, messages=msgs,
                    temperature=self._temperature, top_p=self._top_p)
                if cls._USE_MAX_COMPLETION_TOKENS:
                    fb_kwargs["max_completion_tokens"] = self._max_tokens
                else:
                    fb_kwargs["max_tokens"] = self._max_tokens
                if cls._LABEL == "Qwen":
                    fb_kwargs["extra_body"] = {"enable_thinking": bool(
                        (_RUNTIME_CONFIG or {}).get("qwen_enable_thinking",
                                                    False))}
                resp = cli.chat.completions.create(**fb_kwargs)
                logger.warning("[%s] 主链路故障(%s)，failover → %s %s",
                               self._LABEL, str(original_err)[:120],
                               cls._LABEL, cls._DEFAULT_MODEL)
                _evt("llm_failover_succeeded", "WARNING",
                     from_provider=self._LABEL, to_provider=cls._LABEL,
                     to_model=cls._DEFAULT_MODEL,
                     error=str(original_err)[:200])
                return resp
            except Exception as fe:               # noqa: BLE001
                _evt("llm_failover_attempt_failed", "WARNING",
                     to_provider=cls._LABEL, error=str(fe)[:200])
        return None

    @property
    def _lc_model(self):
        """Return a LangChain Runnable for use in chains."""
        if self._llm:
            return self._llm
        from langchain_core.runnables import RunnableLambda
        return RunnableLambda(self._raw_invoke)

    @staticmethod
    def _to_msgs(prompt) -> list:
        if hasattr(prompt, 'to_messages'):
            msgs = []
            for m in prompt.to_messages():
                role = m.type
                if role == 'human': role = 'user'
                elif role == 'ai': role = 'assistant'
                msgs.append({"role": role, "content": str(m.content)})
        elif isinstance(prompt, str):
            msgs = [{"role": "user", "content": prompt}]
        elif isinstance(prompt, list):
            msgs = []
            for m in prompt:
                if hasattr(m, 'type'):
                    role = m.type
                    if role == 'human': role = 'user'
                    elif role == 'ai': role = 'assistant'
                    msgs.append({"role": role, "content": str(m.content)})
                elif isinstance(m, dict):
                    msgs.append(m)
                else:
                    msgs.append({"role": "user", "content": str(m)})
        else:
            msgs = [{"role": "user", "content": str(prompt)}]
        return msgs

    def _raw_invoke(self, prompt):
        """Invoke via raw OpenAI client, returns AIMessage."""
        from langchain_core.messages import AIMessage
        resp = self._create(self._to_msgs(prompt))
        content = resp.choices[0].message.content or ""
        finish = resp.choices[0].finish_reason
        if not content.strip():
            logger.warning(f"[{self._LABEL}] 空响应 (finish_reason={finish}, model={self._model})")
        return AIMessage(content=content)

    def invoke(self, prompt) -> str:
        if self._llm:
            return self._llm.invoke(prompt)
        raw = self._create([{"role": "user", "content": str(prompt)}])
        content = raw.choices[0].message.content or ""
        finish = raw.choices[0].finish_reason
        if not content.strip():
            logger.warning(f"[{self._LABEL}] invoke 空响应 (finish_reason={finish}, model={self._model})")
        return content

    def bind(self, **kwargs):
        return BoundBackend(self, kwargs)

    @property
    def model_name(self) -> str:
        return self._model

    def with_temperature(self, temp: float) -> "OpenAICompatBackend":
        clone = object.__new__(type(self))
        clone._model = self._model
        clone._temperature = temp
        clone._max_tokens = self._max_tokens
        clone._top_p = self._top_p
        clone._json_mode = self._json_mode
        clone._json_ok = self._json_ok
        clone._raw_client = self._raw_client
        clone._key = self._key
        clone._url = self._url
        clone._llm = None
        return clone


def _caller_hint(max_frames: int = 14) -> str:
    """向上找第一个不在本模块/langchain 栈里的调用者（module.func）。
    只在 LLM 调用（百毫秒级）路径上付出这点栈成本。
    注意：必须定义在类外——留在类方法之间会把类体切成死代码。"""
    import sys as _sys
    try:
        f = _sys._getframe(2)
        here = __file__.replace("\\", "/")
        for _ in range(max_frames):
            if f is None:
                break
            fn = f.f_code.co_filename.replace("\\", "/")
            if (fn != here and "langchain" not in fn
                    and "fas_log" not in fn and "openai" not in fn):
                mod = fn.rsplit("/", 1)[-1].rsplit(".", 1)[0]
                return f"{mod}.{f.f_code.co_name}"
            f = f.f_back
    except Exception:
        pass
    return "?"


class DeepSeekBackend(OpenAICompatBackend):
    """DeepSeek API backend."""
    _DEFAULT_MODEL = "deepseek-v4-flash"
    _DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
    _ENV_KEY = "DEEPSEEK_API_KEY"
    _ENV_URL = "DEEPSEEK_BASE_URL"
    _LABEL = "DeepSeek"

    @property
    def model_name(self) -> str:
        return self._model


class MiMoBackend(OpenAICompatBackend):
    """小米 MiMo API backend（OpenAI 兼容协议，https://mimo.mi.com）。

    文档要求用 max_completion_tokens 传输出预算；json_object 模式
    未在文档中承诺，失败时自动降级为纯文本输出（模板已强制 JSON 格式）。
    """
    _DEFAULT_MODEL = "mimo-v2.6-flash"
    _DEFAULT_BASE_URL = "https://api.xiaomimimo.com/v1"
    _ENV_KEY = "MIMO_API_KEY"
    _ENV_URL = "MIMO_BASE_URL"
    _LABEL = "MiMo"
    _USE_MAX_COMPLETION_TOKENS = True

    @property
    def model_name(self) -> str:
        return self._model


# P0-3 failover 注册表（顺序=优先级；仅环境变量里真有凭证的供应商参与，
# 当前实例自身会被跳过）。新增供应商=加一个类+一行。
class QwenBackend(OpenAICompatBackend):
    """千问 AI 平台 backend（OpenAI 兼容协议，maas.qianwenaiapi.com）。
    2026-10-12 起为 FAS 语言栈默认供应商；密钥/地址可用环境变量覆盖。"""
    _DEFAULT_MODEL = "qwen-flash"   # 兜底值；实际模型走 llm_config.json/nlp 的 qwen_model 键。
    # 历史：2026-10-29 曾因 qwen3.8-flash 思维链漏入正文切到纯指令线；
    # 2026-11-06 用户批准重试，需在真实链路复验该劣化是否复现。
    _DEFAULT_BASE_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1"
    _ENV_KEY = "QWEN_API_KEY"
    _ENV_URL = "QWEN_BASE_URL"
    _LABEL = "Qwen"
    _USE_MAX_COMPLETION_TOKENS = False


_KNOWN_BACKEND_CLASSES = [QwenBackend, MiMoBackend, DeepSeekBackend]


class _DeepSeekLCChat:
    """Minimal LangChain-compatible chat model wrapper around raw OpenAI client.
    Implements invoke() so it can be used in Runnable chains."""

    def __init__(self, client, model: str, temperature: float, max_tokens: int):
        self._client = client
        self.model_name = model
        self._temperature = temperature
        self._max_tokens = max_tokens

    def invoke(self, prompt, config=None, **kwargs):
        from langchain_core.messages import AIMessage
        if hasattr(prompt, 'to_messages'):
            msgs = []
            for m in prompt.to_messages():
                role = m.type
                if role == 'human': role = 'user'
                elif role == 'ai': role = 'assistant'
                msgs.append({"role": role, "content": str(m.content)})
        elif isinstance(prompt, str):
            msgs = [{"role": "user", "content": prompt}]
        elif isinstance(prompt, list):
            msgs = []
            for m in prompt:
                if hasattr(m, 'type'):
                    role = m.type
                    if role == 'human': role = 'user'
                    elif role == 'ai': role = 'assistant'
                    msgs.append({"role": role, "content": str(m.content)})
                elif isinstance(m, dict):
                    msgs.append(m)
                else:
                    msgs.append({"role": "user", "content": str(m)})
        else:
            msgs = [{"role": "user", "content": str(prompt)}]
        resp = self._client.chat.completions.create(
            model=self.model_name,
            messages=msgs,
            temperature=self._temperature,
            max_tokens=self._max_tokens,
        )
        return AIMessage(content=resp.choices[0].message.content)

    def bind(self, **kwargs):
        return self


class BoundBackend(LLMBackend):
    """Wraps a backend with extra bound parameters."""

    def __init__(self, backend: LLMBackend, kwargs: dict):
        self._backend = backend
        self._kwargs = kwargs

    def invoke(self, prompt) -> str:
        return self._backend.invoke(prompt)

    def bind(self, **kwargs):
        merged = {**self._kwargs, **kwargs}
        return BoundBackend(self._backend, merged)

    @property
    def model_name(self) -> str:
        return self._backend.model_name


def ollama_enabled() -> bool:
    """Ollama 开关（config.py enable_ollama）。默认关闭=不可见。"""
    try:
        from config import DEFAULT_CONFIG
        return bool(DEFAULT_CONFIG.get("enable_ollama"))
    except Exception:
        return False


def create_backend(provider: str = "qwen", **kwargs) -> LLMBackend:
    """Factory to create an LLM backend.

    Args:
        provider: "ollama", "deepseek" or "mimo"
        **kwargs: passed to the backend constructor

    Returns:
        LLMBackend instance
    """
    if provider == "deepseek":
        return DeepSeekBackend(**kwargs)
    elif provider in ("mimo", "xiaomi"):
        return MiMoBackend(**kwargs)
    elif provider in ("qwen", "qianwen", "tongyi"):
        return QwenBackend(**kwargs)
    elif provider == "ollama":
        if not ollama_enabled():
            raise ValueError("Ollama 未启用（config.py enable_ollama=false）")
        from ollama_backend import OllamaBackend  # 按需导入
        return OllamaBackend(**kwargs)
    else:
        raise ValueError(f"未知 LLM provider: {provider}")


# ── 多模态网关（2026-10-28）：视觉/音频/混合输入的唯一云端出口 ──────────
# 硬闸 config["multimodal_enabled"] 默认 False：关闭时本模块任何入口在
# **读取/编码任何媒体字节、构造任何请求、触碰任何 client 之前**就返回
# disabled——零网络、零 token、与"从未接入"逐字节等价。计费与账本与文本
# 主路同址（usage_ledger + fas_log），"关=零多模态调用"可从账本证伪。
# 子闸（vision_api/audio_api/mixed_input）各自默认 False，且都必须总闸先开。

_MM_CLIENT = None                     # 复用单例；关时永不创建


def multimodal_enabled() -> bool:
    """总闸（硬）。False → 下面一切零副作用返回。"""
    return bool(_RUNTIME_CONFIG.get("multimodal_enabled", False))


def _sub(name: str) -> bool:
    """子闸：总闸开 且 该能力开 才生效。"""
    return multimodal_enabled() and bool(_RUNTIME_CONFIG.get(name, False))


def vision_enabled() -> bool:
    return _sub("vision_api_enabled")


def audio_enabled() -> bool:
    return _sub("audio_api_enabled")


def mixed_input_enabled() -> bool:
    return _sub("mixed_input_enabled")


def _mm_client():
    global _MM_CLIENT
    if _MM_CLIENT is None:
        import openai
        key = os.environ.get("QWEN_API_KEY", "")
        url = (os.environ.get("QWEN_BASE_URL")
               or QwenBackend._DEFAULT_BASE_URL)
        _MM_CLIENT = openai.OpenAI(
            api_key=key, base_url=url,
            timeout=float(os.environ.get("FAS_LLM_TIMEOUT_S", "120")),
            max_retries=0)
    return _MM_CLIENT


def multimodal_call(content_parts, *, model: str = None,
                    max_tokens: int = 1024, purpose: str = "multimodal"):
    """多模态请求唯一出口。content_parts = OpenAI 内容数组
    （[{"type":"text","text":..}, {"type":"image_url",...}
      / {"type":"input_audio","input_audio":{"data":b64,"format":".."}}]）。

    总闸关 → {"ok":False,"disabled":True}，不建请求不碰 client（零调用）。
    返回 {"ok":bool, "text":..., "model":..., "reason":...}。"""
    if not multimodal_enabled():
        return {"ok": False, "disabled": True, "reason": "multimodal_disabled"}
    if not content_parts:
        return {"ok": False, "reason": "empty_content"}
    mdl = model or str(_RUNTIME_CONFIG.get("mm_default_model", "qwen-vl-max"))
    import time as _t
    try:
        import fas_log as _fl
    except Exception:
        _fl = None
    t0 = _t.perf_counter()
    kwargs = dict(model=mdl,
                  messages=[{"role": "user", "content": content_parts}],
                  temperature=0.2, max_tokens=max_tokens)
    if "qwen" in mdl:
        kwargs["extra_body"] = {"enable_thinking": False}
    try:
        if _fl is not None:
            with _fl.llm_purpose(purpose):
                resp = _mm_client().chat.completions.create(**kwargs)
        else:
            resp = _mm_client().chat.completions.create(**kwargs)
        txt = (resp.choices[0].message.content or "").strip()
        _mm_record(mdl, purpose, t0, ok=True, resp=resp)
        return {"ok": True, "text": txt, "model": mdl}
    except Exception as e:                          # noqa: BLE001
        _mm_record(mdl, purpose, t0, ok=False, err=e)
        return {"ok": False, "reason": str(e)[:200], "model": mdl}


def _mm_record(model, purpose, t0, *, ok, resp=None, err=None):
    """账本旁路（与文本主路同账）；坏账不拖垮多模态主路。"""
    try:
        import usage_ledger as _ul
        u = getattr(resp, "usage", None) if resp is not None else None
        _ul.record(provider="Qwen-MM", model=model, purpose=purpose,
                   latency_ms=round((__import__("time").perf_counter() - t0) * 1000),
                   prompt_tokens=getattr(u, "prompt_tokens", None),
                   completion_tokens=getattr(u, "completion_tokens", None),
                   ok=ok, error=(str(err)[:160] if err else None))
    except Exception:
        pass


def _txt(t):
    return {"type": "text", "text": str(t or "")}


def vision_describe(image_b64_or_url, question="描述这张图，读出界面上的关键信息与可操作控件",
                    *, mime="image/png", purpose="vision_describe"):
    """视觉理解（子闸 vision_api_enabled）。图片以 data URL 传。关→disabled。"""
    if not vision_enabled():
        return {"ok": False, "disabled": True, "reason": "vision_api_off"}
    url = (image_b64_or_url if str(image_b64_or_url).startswith("http")
           else f"data:{mime};base64,{image_b64_or_url}")
    return multimodal_call(
        [_txt(question), {"type": "image_url", "image_url": {"url": url}}],
        model=_RUNTIME_CONFIG.get("mm_vision_model") or None, purpose=purpose)


def audio_transcribe(audio_b64, instruction="转写这段音频的内容并简述语气",
                     *, fmt="wav", purpose="audio_transcribe"):
    """音频理解（子闸 audio_api_enabled）。关→disabled。"""
    if not audio_enabled():
        return {"ok": False, "disabled": True, "reason": "audio_api_off"}
    return multimodal_call(
        [_txt(instruction),
         {"type": "input_audio", "input_audio": {"data": audio_b64, "format": fmt}}],
        model=_RUNTIME_CONFIG.get("mm_audio_model") or None, purpose=purpose)
