# test_commit_p512.py — P5.12 回归：403 识别 / 调用失败≠弃权 / 主动通道熔断 /
#                      P-a 枢纽闸 / P-b 材料去重 / P-c 同 basis 孪生抑制
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p512.py
#
# 纪律：关键路径一律调**生产方法本体**（ContinuousCognition._express、
# OpenAICompatBackend._create、_recently_settled_twin、_evaluate_expression_v2），
# 只把外部依赖（LLM client / kg / 通道）做成桩；不复刻判定逻辑。
import os
import sys
import time
import types
from collections import deque

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

# 测试隔离（同 test_llm_recovery.py 2026-10-13 的实锤教训）：本测试用合成
# 供应商（QwenC1/QwenAll…）走生产 _create 全路径，usage_ledger.record 会把
# 假调用写进生产 data/usage_ledger.jsonl 污染用量/费用统计。账本改指临时目录。
import tempfile
import usage_ledger as _ul
_ul._PATH = os.path.join(tempfile.mkdtemp(), "usage.jsonl")

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:200]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


import openai
import re
import llm_provider as lp
from graph_model import KnowledgeGraph, Node
import continuous_cognition as CC

# ══════════════════════════════ 1. 403 可 failover（生产判据）══════════════
class _StatusErr(Exception):
    def __init__(self, status):
        super().__init__(f"Error code: {status}")
        self.status_code = status


check("1a 403 计入可换供应商故障（P5.12 修订）",
      lp.OpenAICompatBackend._failoverable(_StatusErr(403)) is True)
check("1b 401 同样可换（凭证是供应商局部的）",
      lp.OpenAICompatBackend._failoverable(_StatusErr(401)) is True)
check("1c 400/404（请求本身的问题）仍原样上抛",
      not lp.OpenAICompatBackend._failoverable(_StatusErr(400))
      and not lp.OpenAICompatBackend._failoverable(_StatusErr(404)))
check("1d 瞬时故障原判据未回退（429/500/连接错误）",
      lp.OpenAICompatBackend._failoverable(_StatusErr(429))
      and lp.OpenAICompatBackend._failoverable(_StatusErr(503))
      and lp.OpenAICompatBackend._failoverable(openai.APIConnectionError(request=None)))
# 真实 openai 异常类型也能被 isinstance 支路接住
_resp = None
try:
    import httpx
    _resp = httpx.Response(403, request=httpx.Request("POST", "https://x/y"),
                           json={"error": {"code": "AccessDenied.Unpurchased"}})
    _pde = openai.PermissionDeniedError("denied", response=_resp, body=None)
    check("1e 真实 PermissionDeniedError(403) 判可换",
          lp.OpenAICompatBackend._failoverable(_pde) is True)
except Exception as e:                                # noqa: BLE001
    check("1e 真实 PermissionDeniedError(403) 判可换", False, repr(e))


# ══════════════════════ 2. 熔断：主动暂停 / 被动免疫 / 恢复探测 ══════════════
# 熔断用例必须**离线**：临时屏蔽 failover 凭证来源（env 与 secret 文件），
# 否则 403 会 failover 到真供应商、把测试变成真网络调用。
_ENV_BAK = {k: os.environ.pop(k, None) for k in
            ("QWEN_API_KEY", "MIMO_API_KEY", "DEEPSEEK_API_KEY",
             "DASHSCOPE_API_KEY")}
_secret_bak = lp._secret_api_key
lp._secret_api_key = lambda: ""


def _mk_backend(label="QwenTest", fail=True, err=None):
    """生产 _create 包装 + 生产 _create_inner，只把 raw client 做成桩。"""
    b = lp.OpenAICompatBackend.__new__(lp.OpenAICompatBackend)
    b._model = "fake-model"
    b._temperature = 0.1
    b._max_tokens = 8
    b._top_p = 0.9
    b._json_mode = False
    b._json_ok = True
    b._LABEL = label
    b._timeout_s = 1.0
    b._key = "k"
    b._url = "u"
    b._llm = None
    calls = {"n": 0}

    class _Raw:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    calls["n"] += 1
                    if fail:
                        raise err or _StatusErr(403)
                    return _ok_resp("好")

    b._raw_client = _Raw
    return b, calls


def _ok_resp(text="今天的风挺软。"):
    msg = types.SimpleNamespace(content=text)
    choice = types.SimpleNamespace(message=msg, finish_reason="stop")
    usage = types.SimpleNamespace(prompt_tokens=10, completion_tokens=5,
                                  total_tokens=15)
    return types.SimpleNamespace(choices=[choice], usage=usage)


import fas_log

# 生产里 purpose 通道由 fas_log.setup() 装配（app.py 启动）；测试直接装配
# 同一 ContextVar，走的是生产判定路径（不是复刻）。
if fas_log._PURPOSE_VAR is None:
    import contextvars
    fas_log._PURPOSE_VAR = contextvars.ContextVar("fas_purpose", default=None)
check("0a purpose 通道可用（主动调用可被识别）",
      fas_log._PURPOSE_VAR is not None)

lp.proactive_circuit_reset()
_thr_bak = lp.CIRCUIT_FAIL_THRESHOLD
lp.CIRCUIT_FAIL_THRESHOLD = 3
_b, _calls = _mk_backend(label="QwenC1")
_fails = 0
for i in range(3):
    try:
        with fas_log.llm_purpose("proactive_expression"):
            _b._create([{"role": "user", "content": "x"}])
    except Exception:                                 # noqa: BLE001
        _fails += 1
check("2a 连续 3 次 403 全部上抛（不掩盖故障）", _fails == 3, str(_fails))
_st = lp.proactive_circuit_state()["QwenC1"]
check("2b 达阈值后熔断开闸（open=True，fail_streak=3）",
      _st["open"] and _st["fail_streak"] >= 3, str(_st))
_n0 = _calls["n"]
_blocked = 0
for i in range(50):                   # 模拟"每 3 秒一拍"的 50 拍主动请求
    try:
        with fas_log.llm_purpose("proactive_expression"):
            _b._create([{"role": "user", "content": "x"}])
    except lp.ProactivePausedError:
        _blocked += 1
    except Exception:                 # noqa: BLE001
        pass
check("2c 暂停期内 50 拍主动请求 0 次触网（无界重试已断根）",
      _calls["n"] == _n0 and _blocked == 50,
      f"calls={_calls['n'] - _n0} blocked={_blocked}")
# 被动通道（用户-initiated）不受影响
_ok_pass = False
try:
    with fas_log.llm_purpose("chat_answer"):
        _b._create([{"role": "user", "content": "x"}])
except lp.ProactivePausedError:
    _ok_pass = False
except Exception:                     # noqa: BLE001
    _ok_pass = True
check("2d 用户-initiated 调用不被熔断闸拦（原样进网络并抛供应商错误）",
      _ok_pass and _calls["n"] == _n0 + 1)
# 恢复：探测窗到期 → 放行一次；换成成功桩 → 熔断闭合
_b2, _c2 = _mk_backend(label="QwenC1", fail=False)
lp._CIRCUIT["QwenC1"]["open_until"] = time.time() - 1     # 暂停到期
with fas_log.llm_purpose("proactive_expression"):
    _r2 = _b2._create([{"role": "user", "content": "x"}])
_st2 = lp.proactive_circuit_state()["QwenC1"]
check("2e 暂停到期后一次探测成功 → 主动通道恢复、失败计数清零",
      _r2 is not None and not _st2["open"] and _st2["fail_streak"] == 0,
      str(_st2))
# 探测失败 → 指数退避重开（backoff 翻倍）
_b3, _c3 = _mk_backend(label="QwenC2")
for i in range(3):
    try:
        with fas_log.llm_purpose("proactive_expression"):
            _b3._create([{"role": "user", "content": "x"}])
    except Exception:                 # noqa: BLE001
        pass
_bp1 = lp._CIRCUIT["QwenC2"]["backoff_s"]
lp._CIRCUIT["QwenC2"]["open_until"] = time.time() - 1
try:
    with fas_log.llm_purpose("proactive_expression"):
        _b3._create([{"role": "user", "content": "x"}])
except Exception:                     # noqa: BLE001
    pass
_bp2 = lp._CIRCUIT["QwenC2"]["backoff_s"]
check("2f 恢复探测失败 → 退避加倍重开（不是一拍一试）", _bp2 == _bp1 * 2,
      f"{_bp1} → {_bp2}")
# 预算闸（本地策略）不计入供应商熔断
lp.proactive_circuit_reset()
_b4, _c4 = _mk_backend(label="QwenC3",
                       err=type("BudgetExhausted", (Exception, ), {})("budget"))
for i in range(5):
    try:
        with fas_log.llm_purpose("proactive_expression"):
            _b4._create([{"role": "user", "content": "x"}])
    except Exception:                 # noqa: BLE001
        pass
check("2g BudgetExhausted（本地预算）不触发熔断计数",
      lp.proactive_circuit_state().get("QwenC3", {}).get("fail_streak", 0) == 0)
lp.CIRCUIT_FAIL_THRESHOLD = _thr_bak
lp.proactive_circuit_reset()

# ══════════════════ 3. failover：403 主链 → 备用供应商成功 ══════════════
_os_environ_bak = dict(os.environ)
os.environ["MIMO_API_KEY"] = "fake-mimo-key"
_real_openai = openai.OpenAI
_fb_calls = []


class _FakeOpenAIClient:
    def __init__(self, *a, **k):
        self.chat = types.SimpleNamespace(
            completions=types.SimpleNamespace(
                create=lambda **kw: (_fb_calls.append(kw.get("model")),
                                     _ok_resp("备用路好的"))[1]))


openai.OpenAI = _FakeOpenAIClient
try:
    _bf, _cf = _mk_backend(label="QwenF", err=openai.APIStatusError(
        "denied", response=_resp, body=None) if _resp else _StatusErr(403))
    with fas_log.llm_purpose("proactive_expression"):
        _rf = _bf._create([{"role": "user", "content": "x"}])
    check("3a 403 触发 failover，备用供应商交付成功（4 态之一）",
          _rf is not None and _cf["n"] == 1 and _fb_calls)
    check("3b failover 成功不计熔断失败（服务可得）",
          lp.proactive_circuit_state().get("QwenF", {}).get("fail_streak", 0) == 0)
    # 全供应商都挂 → 退避 + 熔断
    _all_dead = _FakeOpenAIClient
    _bf2, _cf2 = _mk_backend(label="QwenAll", err=_StatusErr(503))
    openai.OpenAI = types.SimpleNamespace(
        chat=None)     # 构造即失败 → 所有候选 attempt_failed

    def _boom(*a, **k):
        raise RuntimeError("no credentials/no route")
    openai.OpenAI = _boom
    for i in range(3):
        try:
            with fas_log.llm_purpose("proactive_expression"):
                _bf2._create([{"role": "user", "content": "x"}])
        except Exception:                             # noqa: BLE001
            pass
    _st_all = lp.proactive_circuit_state().get("QwenAll", {})
    check("3c 所有供应商皆故障 → 主动通道熔断（不再每拍重试）",
          _st_all.get("open") is True, str(_st_all))
    openai.OpenAI = _real_openai
finally:
    openai.OpenAI = _real_openai
    os.environ.clear()
    os.environ.update(_os_environ_bak)
    lp.proactive_circuit_reset()
    lp._secret_api_key = _secret_bak
    for _k, _v in _ENV_BAK.items():
        if _v is not None:
            os.environ[_k] = _v

# ══════════════ 4. _express：调用失败 ≠ 弃权（生产方法本体）══════════════
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
kg._lock = kg._lock if hasattr(kg, "_lock") else __import__("threading").RLock()


def _mk_node(nid, space="semantic", typ=None, act=0.5):
    n = Node(id=nid, weight=0.5, label="declarative-semantic",
             graph_space=space, extra_attrs={"type": typ} if typ else {})
    kg.add_node(n)
    n.activation = act
    return n


_mk_node("用户")
_mk_node("Self", space="self")
_mk_node("水豚", act=1.4)          # 内容节点（非枢纽）


def _Chainable(fn):
    """生产调用形态是 (prompt | chat_llm).invoke(...)，桩必须是真 Runnable。"""
    from langchain_core.runnables import RunnableLambda
    return RunnableLambda(fn)


def _mk_cc_host(llm_func, material, ci):
    """最小宿主：_express 用到的依赖做桩，判定主体用生产实现。"""
    h = types.SimpleNamespace()
    h.kg = kg
    h.llm_budget = None
    h.config = {"expression_material_dedup_window_s": 600,
                "expression_provider_fail_window_s": 60,
                "expression_provider_fail_max_s": 1800}
    h.cfg = dict(h.config)
    h.internal_state = None
    h.chat_log = None
    h.buffer = None
    h.channels = []
    h.action_manager = None
    # 生产 _queue 已是有界 deque（poll() 修复保留 maxlen）：桩须同型，
    # 否则成功路径读 _queue.maxlen 直接炸。
    h._queue = deque(maxlen=200)
    h._queue_dropped = 0
    h._veto_fps = {}
    h._fail_fps = {}
    h._last_express_ts = 0.0
    h._express_count_hour = []
    h._last_outcome_negative = False
    h.drive_evaluator = None
    h._save_fn = None
    h._evo = types.SimpleNamespace(note_node_updated=lambda *a, **k: None)
    h._said_recent = lambda: []
    h._life_events = lambda: []
    h._raw_dialog = lambda: []
    h._spoken_ledger = lambda: []
    h._grounding_hit = lambda text: None      # P5.13 闸：本组默认放行，第 14 组用生产本体覆盖
    h.build_proactive_user = lambda ci, ctx, raw: material
    h._debug_graph_for = lambda ci: None
    h._propose_communicate = lambda ci, text: True
    h._semantic_repeat_hit = lambda ci, text, now: None
    nlp = types.SimpleNamespace()
    nlp.system_prompt = None
    nlp.chat_llm = llm_func
    h.nlp = nlp
    # 被测的记账/退避方法用**生产实现**绑定到宿主（不是复刻逻辑）
    for _m in ("_register_veto_fp", "_register_fail_fp", "_fail_fp_pause"):
        setattr(h, _m, types.MethodType(getattr(CC.ContinuousCognition, _m), h))
    # P0-B 用户定向话题抑制（另一 agent 后加的闸，桩须同步）：空账是生产
    # 默认态，_topic_suppression_hit 本体即返回 None；绑本体而非 lambda，
    # 免得把"默认放行"复刻成桩逻辑、以后加账就测不到。
    h._topic_suppressions = {}
    h._topic_sup_lock = __import__("threading").Lock()
    # 同批新增的两只闸：_leak_guard 输出边界哨兵（chat_log 桩已给），
    # derive_self_facts 主体事实派生（只读 kg，调用处 try/except 兜底）。
    for _m in ("_topic_suppression_hit", "_topic_fresh_progress",
               "_leak_guard", "derive_self_facts"):
        setattr(h, _m, types.MethodType(getattr(CC.ContinuousCognition, _m), h))
    return h


MATERIAL_A = ("【最近真实发生的对话】\n- 10:00 用户说：在吗\n"
              "【我此刻心里有什么】\n- 水豚〔概念〕 激活1.40\n")
_ci403 = Node(id="CI_p512_403", weight=0.5, label="intention", graph_space="self",
              extra_attrs={"type": "communication_intention",
                           "kind": "communication", "status": "ready",
                           "activation": 0.9, "basis": ["用户", "水豚"]})
kg.add_node(_ci403)

_err_seen = {"n": 0}


def _raise_403(_inp):
    _err_seen["n"] += 1
    raise _StatusErr(403)


_h = _mk_cc_host(_Chainable(_raise_403), MATERIAL_A, _ci403)
_r1 = CC.ContinuousCognition._express(_h, _ci403)
_r2 = CC.ContinuousCognition._express(_h, _ci403)
_r3 = CC.ContinuousCognition._express(_h, _ci403)
check("4a 403 调用失败 → 本拍不表达", _r1 is False)
check("4b 失败不写 expressed/delivered（CI 仍是 ready，念头留着）",
      _ci403.extra_attrs.get("status") == "ready"
      and "delivered" not in str(_ci403.extra_attrs))
check("4c 同材料失败后进入退避：第 2、3 拍不再触网（无 3 秒重烧）",
      _err_seen["n"] == 1, f"llm calls={_err_seen['n']}")
check("4d 失败登记在独立账（与弃权分家，理由可区分）",
      _h._veto_fps == {} and len(_h._fail_fps) == 1)
check("4e 连败计数增长（指数退避的锚）",
      int(list(_h._fail_fps.values())[0][1]) == 1)
# 供应商恢复 → 材料窗到期后重评估成功
_h._fail_fps.clear()
_ok_seen = {"n": 0}


def _ok_llm(_inp):
    _ok_seen["n"] += 1
    return types.SimpleNamespace(content="水豚今天也站在水边发呆。",
                                 response_metadata={"finish_reason": "stop"})


_h.nlp.chat_llm = _Chainable(_ok_llm)
_r4 = CC.ContinuousCognition._express(_h, _ci403)
check("4f 供应商恢复后同材料可正常表达（不是永久丢弃）",
      _r4 is True and _ci403.extra_attrs.get("status") == "expressed")
check("4g 表达成功清掉该材料的失败退避记录",
      _h._fail_fps == {})

# 空返回也按失败退避（不算弃权）
_ci5 = Node(id="CI_p512_empty", weight=0.5, label="intention", graph_space="self",
            extra_attrs={"type": "communication_intention",
                         "kind": "communication", "status": "ready",
                         "activation": 0.9, "basis": ["用户", "水豚"]})
kg.add_node(_ci5)
_e5 = {"n": 0}


def _empty_llm(_inp):
    _e5["n"] += 1
    return types.SimpleNamespace(content="   ",
                                 response_metadata={"finish_reason": "stop"})


_h5 = _mk_cc_host(_Chainable(_empty_llm), MATERIAL_A, _ci5)
_x1 = CC.ContinuousCognition._express(_h5, _ci5)
_x2 = CC.ContinuousCognition._express(_h5, _ci5)
check("5a 空返回不表达、不废弃 CI", _x1 is False
      and _ci5.extra_attrs.get("status") == "ready")
check("5b 空返回按失败退避（第二拍不再触网）", _e5["n"] == 1 and len(_h5._fail_fps) == 1)

# 回声弃权：走 veto 账，不进失败账
_ci6 = Node(id="CI_p512_echo", weight=0.5, label="intention", graph_space="self",
            extra_attrs={"type": "communication_intention",
                         "kind": "communication", "status": "ready",
                         "activation": 0.9, "basis": ["用户", "水豚"]})
kg.add_node(_ci6)
_e6 = {"n": 0}


def _echo_llm(_inp):
    _e6["n"] += 1
    return types.SimpleNamespace(content="这句我早说过了。",
                                 response_metadata={"finish_reason": "stop"})


_h6 = _mk_cc_host(_Chainable(_echo_llm), MATERIAL_A, _ci6)
_h6._spoken_ledger = lambda: [(time.time(), "这句我早说过了。")]
_y1 = CC.ContinuousCognition._express(_h6, _ci6)
_y2 = CC.ContinuousCognition._express(_h6, _ci6)
check("6a 回声=正常弃权（记 veto 账，不记失败账）",
      _y1 is False and len(_h6._veto_fps) == 1 and _h6._fail_fps == {})
check("6b 回声弃权后同材料 600s 内不重烧 LLM", _e6["n"] == 1)
check("6c 回声弃权不落 delivered（不伪装成送达）",
      _ci6.extra_attrs.get("cstate") is None)

# 新材料 → 不受旧退避影响，正常评估
_ci7 = Node(id="CI_p512_new", weight=0.5, label="intention", graph_space="self",
            extra_attrs={"type": "communication_intention",
                         "kind": "communication", "status": "ready",
                         "activation": 0.9, "basis": ["用户", "水豚"]})
kg.add_node(_ci7)
_e7 = {"n": 0}


def _count_llm(_inp):
    _e7["n"] += 1
    raise _StatusErr(403)


_h7 = _mk_cc_host(_Chainable(_count_llm), MATERIAL_A, _ci7)
CC.ContinuousCognition._express(_h7, _ci7)          # 先失败一次，登记退避
_h7.build_proactive_user = lambda ci, ctx, raw: (
    MATERIAL_A + "- 杀戮尖塔〔概念〕 激活1.10 新信息：这周打了新层\n")
CC.ContinuousCognition._express(_h7, _ci7)          # 材料实质变化 → 应重新评估
check("7a 材料实质变化 → 指纹变，退避不误伤新内容（仍会调用）",
      _e7["n"] == 2, f"calls={_e7['n']}")
check("7b 两份材料在失败账里各自独立（不同指纹）",
      len(_h7._fail_fps) == 2)

# ═════════════════════════ 8. P-a：纯枢纽 basis 生产闸 ══════════════════════
_hub_ci = Node(id="CI_p512_hub", weight=0.5, label="intention", graph_space="self",
               extra_attrs={"type": "communication_intention",
                            "kind": "communication", "status": "ready",
                            "activation": 0.9, "score": 0.9,
                            "basis": ["用户", "Self"],
                            "born_ts": time.time(),
                            "last_change_ts": time.time()})
kg.add_node(_hub_ci)
_logged = []


def _mk_eval_host(cis, basis_evidence):
    h = types.SimpleNamespace()
    h.kg = kg
    h.config = {"expression_dedup_window_s": 1800}
    h.cfg = {"express_threshold": 0.78, "form_threshold": 0.6,
             "max_expressions_per_hour": 6}
    h._expression_candidates = lambda: list(cis)
    h._basis_evidence = lambda b: dict(basis_evidence)
    h._hub_only_basis = lambda b: CC.ContinuousCognition._hub_only_basis(h, b)
    h._mod_th = lambda path, base: base
    h._log_express_eval = lambda ci, d, now: _logged.append((str(ci.id), d))
    h._is_duplicate_recent = lambda ci, now, win: False
    h._cg_allows = lambda ci, now: True
    h._defer_to_interest = lambda ci, reason: None
    h._motivation_present = lambda kind: (True, "stub")
    h._last_outcome_negative = False
    h._last_outcome_ts = 0.0
    h._last_express_ts = 0.0
    h._veto_fps = {}
    h._fail_fps = {}
    return h


_no_ev = {"episodic": False, "emotion": False, "unknown": False,
          "concept_hot": False, "semantic": False}
_hh = _mk_eval_host([_hub_ci], _no_ev)
_pick, _val = CC.ContinuousCognition._evaluate_expression_v2(
    _hh, time.time(), True, 0)
check("8a 纯枢纽 basis → defer/hub_only_basis，不进表达（零 LLM 调用）",
      _pick is None and _logged and
      _logged[-1][1]["reason"] == "hub_only_basis", str(_logged[-1:]))
check("8b 枢纽闸不删 CI、不清激活（只 continue）",
      _hub_ci.extra_attrs.get("status") == "ready"
      and float(_hub_ci.extra_attrs.get("activation") or 0) == 0.9)
# 内容节点在场 + 证据 → 仍可 express（放宽规则未被 P-a 触碰）
_content_ci = Node(id="CI_p512_content", weight=0.5, label="intention",
                   graph_space="self",
                   extra_attrs={"type": "communication_intention",
                                "kind": "communication", "status": "ready",
                                "activation": 0.9, "score": 0.9,
                                "basis": ["用户", "水豚"],
                                "born_ts": time.time(),
                                "last_change_ts": time.time()})
kg.add_node(_content_ci)
_ev = {"episodic": True, "emotion": False, "unknown": False,
       "concept_hot": True, "semantic": False}
_hc = _mk_eval_host([_content_ci], _ev)
_pick2, _val2 = CC.ContinuousCognition._evaluate_expression_v2(
    _hc, time.time(), True, 0)
check("8c 含内容节点的 basis 照旧过闸（verdict=express）",
      _pick2 is _content_ci
      and (_content_ci.extra_attrs.get("expression_eval") or {}).get("verdict")
      == "express",
      str(_content_ci.extra_attrs.get("expression_eval")))
# commitment：basis 纯枢纽也不被 P-a 拦
_cm_ci = Node(id="CI_p512_cm", weight=0.5, label="intention", graph_space="self",
              extra_attrs={"type": "communication_intention",
                           "kind": "commitment", "status": "ready",
                           "cstate": "ready", "activation": 0.9, "score": 0.9,
                           "basis": ["用户", "Self"],
                           "born_ts": time.time(),
                           "last_change_ts": time.time()})
kg.add_node(_cm_ci)
_logged.clear()
_hcm = _mk_eval_host([_cm_ci], _ev)
_pick3, _val3 = CC.ContinuousCognition._evaluate_expression_v2(
    _hcm, time.time(), True, 0)
check("8d commitment 豁免：纯枢纽 basis 仍进评估",
      _pick3 is _cm_ci and not any(l[1]["reason"] == "hub_only_basis"
                                   for l in _logged))
# 调用失败的材料退避不影响 v2 的判定（v2 与 _express 分层）
check("8e 有效意图仍能形成/表达（express 判定 + 候选被选中）",
      _pick2 is not None and _val2 > 0)

# ═════════════════════════ 9. P-c：同 basis 孪生抑制 ═════════════════════════
kg2 = KnowledgeGraph()
kg2.save = lambda *a, **k: None
_hub_basis = ["用户", "Self", "用户关系"]
for _nid in _hub_basis:
    kg2.add_node(Node(id=_nid, weight=0.5, label="declarative-semantic",
                      graph_space="semantic"))
_dead = Node(id="CI_dead_twin", weight=0.5, label="intention", graph_space="self",
             extra_attrs={"type": "communication_intention",
                          "kind": "communication", "status": "discarded",
                          "basis": list(_hub_basis),
                          "last_change_ts": time.time()})
kg2.add_node(_dead)
_hh2 = types.SimpleNamespace(
    kg=kg2, config={}, cfg={}, _INTENTION_TYPES=CC.ContinuousCognition._INTENTION_TYPES)
check("9a 近窗内已弃权的同 basis 念头被认出（阻断孪生出生）",
      CC.ContinuousCognition._recently_settled_twin(
          _hh2, set(_hub_basis), "communication") == "CI_dead_twin")
check("9b commitment 不受孪生闸约束（欠账交付优先）",
      CC.ContinuousCognition._recently_settled_twin(
          _hh2, set(_hub_basis), "commitment") is None)
_dead.extra_attrs["last_change_ts"] = time.time() - 3600
check("9c 窗口到期后同焦点可正常形成（不永久冻结）",
      CC.ContinuousCognition._recently_settled_twin(
          _hh2, set(_hub_basis), "communication") is None)
_dead.extra_attrs["last_change_ts"] = time.time()
_far = Node(id="CI_far_twin", weight=0.5, label="intention", graph_space="self",
            extra_attrs={"type": "communication_intention",
                         "kind": "communication", "status": "discarded",
                         "basis": ["杀戮尖塔"], "last_change_ts": time.time()})
kg2.add_node(_far)
check("9d basis 不同 → 不误伤新焦点",
      CC.ContinuousCognition._recently_settled_twin(
          _hh2, {"水豚科", "新经历_1"}, "communication") is None)
_expr = Node(id="CI_expressed_twin", weight=0.5, label="intention",
             graph_space="self",
             extra_attrs={"type": "communication_intention",
                          "kind": "communication", "status": "expressed",
                          "basis": ["用户", "Self"],
                          "last_change_ts": time.time()})
kg2.add_node(_expr)
_dead.extra_attrs["last_change_ts"] = time.time() - 3600   # 让 9e 只认 expressed 锚
check("9e 已表达(express)的同 basis 念头同样抑制孪生（防换 ID 重说）",
      CC.ContinuousCognition._recently_settled_twin(
          _hh2, {"用户", "Self", "用户关系"}, "communication")
      == "CI_expressed_twin")
src = open(os.path.join(_r, "FAS-Cognitive", "continuous_cognition.py"),
           encoding="utf-8").read()
check("9f 孪生闸接在 _merge_or_form 的新建分支之前（生产接线）",
      src.index("_recently_settled_twin(basis_set, kind)")
      < src.index('ci_id = f"CI_{int(time.time() * 1000)'))
check("9g 闸只拒绝新出生，不复活旧 CI、不碰扩散（无状态写）",
      "settled_twin" in src and src.count(
          'focus_explain["suppressed"] = f"settled_twin') == 1)

# ═════════════════════════ 10. 指纹与材料函数（P-b 复测）══════════════════════
fp = CC._material_fingerprint
check("10a 时间戳/激活抖动不换指纹",
      fp("A 激活1.20 【此刻】2026-11-02 09:00") ==
      fp("A 激活0.35 【此刻】2026-11-02 10:30"))
check("10b 新内容换指纹",
      fp("A 激活1.20") != fp("A 激活1.20\nB 新话题：路由器\n"))

# ═════════════════════════ 11. 生产接线断言（防"只测桩"）════════════════════
check("11a _express 失败路径调 _register_fail_fp（不是静默 return）",
      "self._register_fail_fp(_fp)" in src and "主动表达调用失败" in src)
check("11b 失败理由写进 express_eval（reason=llm_*，与弃权不同名）",
      'reason=f"llm_{_cls}"' in src)
check("11c _create 是唯一出口上挂闸（生产包装而非旁路脚本）",
      "def _create(self, msgs" in open(os.path.join(_r, "llm_provider.py"),
                                      encoding="utf-8").read()
      and "proactive_circuit_gate(label)" in open(
          os.path.join(_r, "llm_provider.py"), encoding="utf-8").read())
check("11d 熔断不碰非主动 purpose（闸条件按 purpose 前缀）",
      'startswith("proactive")' in open(os.path.join(_r, "llm_provider.py"),
                                        encoding="utf-8").read())
check("11e 403 判定来自生产 _failoverable（不是调用处硬编码）",
      "401, 403, 429" in open(os.path.join(_r, "llm_provider.py"),
                              encoding="utf-8").read())

# ── 12. 主动话不回喂原文（回声闸的燃料闸）[受控：生产 _raw_dialog] ──
# 11-02 实锤：对话窗把她的主动话贴了前 24 字，模型逐字续出整句开头，
# 硬回声闸（无时限账本，≥10 字整句子串即判复读）7/7 全弃权 → 主动链死。
class _CL:
    def __init__(self, items):
        self._i = items

    def recent(self, n=24):
        return self._i[-n:]


_items = [{"time": "2026-11-01T21:00:20", "user_input": "(主动)",
           "system_response": "地图刷新后那片地壳裂开的地方，岩浆往上涌的线条特别清楚。",
           "proactive": True},
          {"time": "2026-11-01T21:05:00", "user_input": "在吗",
           "system_response": "在，刚看了会儿地图。", "proactive": False}]
_h12 = types.SimpleNamespace(chat_log=_CL(_items), cfg={}, config={})
_lines12 = types.MethodType(CC.ContinuousCognition._raw_dialog, _h12)(k=6)
_blob12 = "\n".join(_lines12)
check("12a 生产 _raw_dialog 不再回喂主动话原文（任何 ≥8 字前缀都不出现）",
      all(str(e["system_response"])[:8] not in _blob12
          for e in _items if e.get("proactive")))
check("12b 主动话仍标记为她单方发言（归属语义保留）",
      any("我主动说过" in l for l in _lines12))
check("12c 被动答复与用户原话照常回喂（只断主动燃料）",
      any("用户说：在吗" in l for l in _lines12)
      and any("在，刚看了会儿地图。" in l for l in _lines12))
check("12d 残句仍不回喂（乙规则未被本次修改破坏）",
      "self_spoken_quiet_s" in open(
          os.path.join(_r, "FAS-Cognitive", "continuous_cognition.py"),
          encoding="utf-8").read()
      and "_is_unclosed_truncation(sr)" in open(
          os.path.join(_r, "FAS-Cognitive", "continuous_cognition.py"),
          encoding="utf-8").read())

# ── 13. 场景11/12：commitment 遇调用失败不被错误结算；ready/delivered/
#         echo-settlement 语义保持不变 [受控：生产 _express 本体] ──
LEDGER_TEXT = "地图刷新后那片地壳裂开的地方，岩浆往上涌的线条特别清楚。"
_ci_cmt_fail = Node(id="CI_p512_cmt_fail", weight=0.5, label="intention",
                    graph_space="self",
                    extra_attrs={"type": "communication_intention",
                                 "kind": "commitment", "cstate": "ready",
                                 "status": "ready", "activation": 0.9,
                                 "basis": ["用户", "水豚"]})
kg.add_node(_ci_cmt_fail)
_h13a = _mk_cc_host(_Chainable(_raise_403), MATERIAL_A, _ci_cmt_fail)
CC.ContinuousCognition._express(_h13a, _ci_cmt_fail)
check("13a commitment 调用失败：cstate 仍 ready、不写 delivered/delivery_note"
      "（欠账不被误销）",
      _ci_cmt_fail.extra_attrs.get("cstate") == "ready"
      and "delivered_at" not in _ci_cmt_fail.extra_attrs
      and "delivery_note" not in _ci_cmt_fail.extra_attrs)
check("13b commitment 调用失败：念头保留（status≠discarded）并进失败账",
      _ci_cmt_fail.extra_attrs.get("status") == "ready"
      and len(_h13a._fail_fps) == 1)

_ci_cmt_echo = Node(id="CI_p512_cmt_echo", weight=0.5, label="intention",
                    graph_space="self",
                    extra_attrs={"type": "communication_intention",
                                 "kind": "commitment", "cstate": "ready",
                                 "status": "ready", "activation": 0.9,
                                 "basis": ["用户", "地图"]})
kg.add_node(_ci_cmt_echo)
_h13c = _mk_cc_host(_Chainable(lambda _i: types.SimpleNamespace(content=LEDGER_TEXT)),
                    MATERIAL_A, _ci_cmt_echo)
_h13c._spoken_ledger = lambda: [(time.time() - 900, LEDGER_TEXT)]
_r13c = CC.ContinuousCognition._express(_h13c, _ci_cmt_echo)
check("13c 就绪承诺逐字命中账本 → 回声销账 cstate=delivered",
      _r13c is False
      and _ci_cmt_echo.extra_attrs.get("cstate") == "delivered"
      and "echo_settle" in str(_ci_cmt_echo.extra_attrs.get("delivery_note")))
check("13d 回声弃权记 veto 账（不是失败账）",
      len(_h13c._veto_fps) == 1 and len(_h13c._fail_fps) == 0)

_ci_cmt_sim = Node(id="CI_p512_cmt_sim", weight=0.5, label="intention",
                   graph_space="self",
                   extra_attrs={"type": "communication_intention",
                                "kind": "commitment", "cstate": "ready",
                                "status": "ready", "activation": 0.9,
                                "basis": ["用户", "地图"]})
kg.add_node(_ci_cmt_sim)
_sim_text = "地图刷新后那块地壳裂开的地方，岩浆向上涌的线条十分清楚。"
_h13e = _mk_cc_host(_Chainable(lambda _i: types.SimpleNamespace(content=_sim_text)),
                    MATERIAL_A, _ci_cmt_sim)
_h13e._spoken_ledger = lambda: [(time.time() - 900, LEDGER_TEXT)]
_norm13 = lambda s: "".join(ch for ch in str(s) if ch.isalnum())
_literal13 = _norm13(_sim_text) in _norm13(LEDGER_TEXT) or any(
    len(_norm13(_s)) >= 10 and _norm13(_s) in _norm13(LEDGER_TEXT)
    for _s in re.split(r"[。！？!?；;，,\n]+", _sim_text))
_similar13 = CC._echo_similarity_hit(_sim_text,
                                     [(0.0, LEDGER_TEXT)])
CC.ContinuousCognition._express(_h13e, _ci_cmt_sim)
check("13e 前置：构造的近似句确实只命中句式闸、不命中字面闸",
      _similar13 and not _literal13)
check("13f 句式近似（非字面）不结算承诺（红线保留：不诚实不销账）",
      _ci_cmt_sim.extra_attrs.get("cstate") == "ready"
      and "delivery_note" not in _ci_cmt_sim.extra_attrs)

_ci_ready = Node(id="CI_p512_cmt_ok", weight=0.5, label="intention",
                 graph_space="self",
                 extra_attrs={"type": "communication_intention",
                              "kind": "commitment", "cstate": "open",
                              "status": "ready", "activation": 0.9,
                              "basis": ["用户", "水豚"]})
kg.add_node(_ci_ready)
_h13g = _mk_cc_host(_Chainable(lambda _i: types.SimpleNamespace(
    content="水豚那件事我一直记着，今天想起来还是觉得挺有意思。")),
    "【最近真实发生的对话】\n- 11:30 用户说：水豚后来怎么样了\n", _ci_ready)
_r13g = CC.ContinuousCognition._express(_h13g, _ci_ready)
check("13g 正常表达成功路径未回退：status=expressed 且入队待投递",
      _r13g is True
      and _ci_ready.extra_attrs.get("status") == "expressed"
      and len(_h13g._queue) == 1)
check("13h open 承诺在成功路径也不被伪造成 delivered（结算只在回执处）",
      _ci_ready.extra_attrs.get("cstate") == "open"
      and "delivered_at" not in _ci_ready.extra_attrs)

# ══════════ 14. P5.13 经历/归因幻觉硬闸（取数 + 判定本体 + 出口接线）══════
# 实锤样本（生产日志/聊天记录，2026-11-02）：
#   ① 11:49 "刚退出了Delta Force，屏幕还留着那张地图"——从没启动过该游戏；
#   ② 12:30 把你从没说过的"流畅度"当成"你之前提到过"；
#   ③ "杀戮尖塔我一直没真玩过"——账本里 10-17 23:07 有真实对局。
# 本组测的是**生产判定本体** ContinuousCognition._grounding_hit 与
# _action_log_lines/_activity_state_lines/_user_truth_lines 取数，误杀
# 防护（愿望句/脑内句/诚实具体句/合法引用）与 _express 接线一并覆盖。
import json as _json14
import datetime as _dt14

_USERS14 = [
    {"time": _dt14.datetime.fromtimestamp(time.time() - 3600).isoformat(),
     "user_input": "蘑菇你在干嘛"},
    {"time": _dt14.datetime.fromtimestamp(time.time() - 7200).isoformat(),
     "user_input": "杀戮尖塔2第9层怎么过的"},
]
_ACTS14 = [
    "- 11:20 我执行 gather_resource：木材（没成功）",
    "- 10-17 23:07 我玩了杀戮尖塔2：aborted，打到第 9 层",
    "- 11:30 我做 browse：特斯拉（美国电动车及能源公司）_百度百科",
    "- 11:40 台账：水豚",
]


class _Chat14:
    def __init__(self, rows):
        self.rows = rows

    def recent(self, n=200):
        return list(self.rows)


def _mk_ground_host(acts, users, gate=True):
    """最小宿主：取数用生产方法本体，只把事实底来源（_life_events/chat_log）
    做成可控桩。路径未注入 → 不读生产数据。"""
    h = types.SimpleNamespace()
    h.cfg = {"grounding_overlap": 0.30, "grounding_min_grams": 3,
             "grounding_user_lookback_s": 259200, "grounding_miss_max": 3,
             "grounding_gate_enabled": gate}
    h.action_history_path = None
    h.activities_state_path = None
    h._life_events = lambda k=8, topic_words=None, scan_n=None: list(acts)
    h.chat_log = _Chat14(users)
    for _m in ("_action_truth_lines", "_user_truth_lines", "_grounding_hit"):
        setattr(h, _m, types.MethodType(getattr(CC.ContinuousCognition, _m), h))
    return h


_G14 = _mk_ground_host(_ACTS14, _USERS14)
_ghit = lambda t: CC.ContinuousCognition._grounding_hit(_G14, t)

# —— ①编造经历必须拦住 ——
_f1 = _ghit("我刚退出了Delta Force，屏幕还留着那张地图")
check("14a 编造外文游戏经历 → experience_unrecorded",
      _f1 is not None and _f1[0] == "experience_unrecorded", str(_f1))
_f2 = _ghit('我刚在想，你之前提到过"流畅度"这个词，好像不是随便说的')
check("14b 引号内容用户没说过 → user_quote_not_spoken",
      _f2 is not None and _f2[0] == "user_quote_not_spoken", str(_f2))
_f3 = _ghit("你之前提过那游戏，我也挺喜欢，但一直没真玩过")
check("14c 无引号归因且话题与用户原话无字面复用 → 归因无据",
      _f3 is not None and _f3[0] in ("user_attribution_unmatched",
                                     "user_spoke_never"), str(_f3))
_f4 = _ghit("杀戮尖塔2我一直没真玩过")
check("14d 把做过的说成没做 → experience_denied_but_recorded",
      _f4 is not None and _f4[0] == "experience_denied_but_recorded", str(_f4))

# —— ②诚实/模糊/愿望/脑内句不得误杀 ——
for _ok_t, _ok_name in (
        ("我刚把特斯拉那页看完了", "14e 真实浏览过的标题，具体句放行"),
        ("我刚才在脑子里把上次那局翻了一遍", "14f 脑内经历不归行动账本管"),
        ("要是真能玩一局杀戮尖塔2就好了", "14g 愿望句不是完成声明"),
        ("我今天什么都没做", "14h 泛化否认（无具体所指）放行"),
        ('你之前问我"干嘛"，我在发呆', "14i 合法引用用户原话放行"),
        ("刚才那会儿有点走神", "14j 无经历声明放行"),
        ("下次想去看看水豚", "14k 未来意图放行")):
    check(_ok_name, _ghit(_ok_t) is None, str(_ghit(_ok_t)))

# —— ③无话可说者的快路径 / 窗口与开关 ——
_h14n = _mk_ground_host(_ACTS14, [])
check("14l 近窗用户从未说话 → 任何\"你说过\"都算无据（user_spoke_never）",
      CC.ContinuousCognition._grounding_hit(
          _h14n, "你之前提过水豚，我一直记着") [0] == "user_spoke_never")
_h14o = _mk_ground_host(_ACTS14, [
    {"time": _dt14.datetime.fromtimestamp(
        time.time() - 40 * 86400).isoformat(), "user_input": "水豚后来怎么样"}])
check("14m 超出回溯窗的用户旧话不充当在场证据",
      CC.ContinuousCognition._grounding_hit(
          _h14o, "你之前提过水豚，我一直记着")[0] == "user_spoke_never")
_h14p = _mk_ground_host(_ACTS14, _USERS14, gate=False)
check("14n 单一开关（grounding_gate_enabled=False）整闸失活",
      CC.ContinuousCognition._grounding_hit(
          _h14p, "我刚退出了Delta Force，屏幕还留着那张地图") is None)

# —— ④取数：行动台账与活动状态（真实落盘文件，临时目录） ——
_tmp14 = tempfile.mkdtemp()
_ah14 = os.path.join(_tmp14, "action_history.jsonl")
_now14 = time.strftime("%Y-%m-%d %H:%M:%S")
_old14 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 9 * 3600))
with open(_ah14, "w", encoding="utf-8") as f14:
    f14.write(_json14.dumps({"action": "gather_resource", "target": "木材",
                             "success": False, "ts": _now14},
                            ensure_ascii=False) + "\n")
    f14.write(_json14.dumps({"action": "communicate", "target": "水豚",
                             "success": True, "ts": _now14},
                            ensure_ascii=False) + "\n")
    f14.write(_json14.dumps({"action": "launch_app", "target": "旧记录",
                             "success": True, "ts": _old14},
                            ensure_ascii=False) + "\n")
_as14 = os.path.join(_tmp14, "activities_state.json")
with open(_as14, "w", encoding="utf-8") as f14:
    _json14.dump({"_last_activity": "browse",
                  "browse": {"recent_seeds": [["特斯拉", time.time() - 100]],
                             "recent_titles": [["水豚_百度百科", time.time() - 60]]},
                  "sts2": {"plays_today": 3, "last_ts": time.time() - 200},
                  "watch": {"recent_seeds": [["很久以前的一集", time.time() - 9 * 3600]]}},
                 f14, ensure_ascii=False)
_h14q = _mk_ground_host(_ACTS14, _USERS14)
_h14q.action_history_path = _ah14
_h14q.activities_state_path = _as14
_al14 = CC.ContinuousCognition._action_log_lines(_h14q)
_st14 = CC.ContinuousCognition._activity_state_lines(_h14q)
check("14o 行动台账取数：失败如实标注、对话行动不入、超窗不入",
      any("gather_resource" in x and "没成功" in x for x in _al14)
      and not any("communicate" in x for x in _al14)
      and not any("旧记录" in x for x in _al14), str(_al14))
check("14p 活动状态取数：浏览标题（含去重后不入图的那类）与对局都进事实底",
      any("水豚_百度百科" in x for x in _st14)
      and any("特斯拉" in x for x in _st14)
      and any("sts2" in x for x in _st14)
      and not any("很久以前的一集" in x for x in _st14), str(_st14))
check("14q 取数补齐后，'我刚逛到水豚那个百科页面'这类诚实具体句不再被误杀",
      CC.ContinuousCognition._grounding_hit(
          _h14q, "我刚逛到水豚那个百科页面") is None,
      str(CC.ContinuousCognition._grounding_hit(
          _h14q, "我刚逛到水豚那个百科页面")))

# —— ⑤出口接线：命中=弃权（不投递、不盖 expressed），累计到位才废弃 ——


def _mk_express_host14(text, ci):
    h = _mk_cc_host(_Chainable(lambda _i: types.SimpleNamespace(content=text)),
                   "【最近真实发生的对话】\n- 11:30 用户说：在吗\n", ci)
    h.cfg.update({"grounding_overlap": 0.30, "grounding_min_grams": 3,
                  "grounding_user_lookback_s": 259200, "grounding_miss_max": 3,
                  "grounding_gate_enabled": True})
    h._life_events = lambda k=8, topic_words=None, scan_n=None: list(_ACTS14)
    h.chat_log = _Chat14(_USERS14)
    for _m in ("_action_truth_lines", "_user_truth_lines", "_grounding_hit"):
        setattr(h, _m, types.MethodType(getattr(CC.ContinuousCognition, _m), h))
    return h


_ci14 = Node(id="CI_p513_fab", weight=0.5, label="intention", graph_space="self",
             extra_attrs={"type": "communication_intention",
                          "kind": "communication", "status": "ready",
                          "activation": 0.9, "basis": ["用户", "水豚"]})
kg.add_node(_ci14)
_h14r = _mk_express_host14("我刚退出了Delta Force，地图还摊在那儿。", _ci14)
_r14 = CC.ContinuousCognition._express(_h14r, _ci14)
check("14r 幻觉句在出口被拦：不投递、零队列",
      _r14 is False and len(_h14r._queue) == 0
      and _ci14.extra_attrs.get("status") == "ready")
check("14s 首次命中=弃权不是死刑：CI 留着、计数+1、同材料登记指纹（不重烧）",
      _ci14.extra_attrs.get("grounding_miss") == 1
      and "hallucination_flag" not in _ci14.extra_attrs
      and len(_h14r._veto_fps) == 1)
_h14t = _mk_express_host14("杀戮尖塔2我一直没真玩过。", _ci14)
_h14t._veto_fps = {}
_r14b = CC.ContinuousCognition._express(_h14t, _ci14)
check("14t 同一念头反复无据声称 → 第2次仍弃权（未到上限不废弃）",
      _r14b is False and _ci14.extra_attrs.get("grounding_miss") == 2
      and _ci14.extra_attrs.get("status") == "ready",
      str(_ci14.extra_attrs))
_h14u = _mk_express_host14("我刚退出了Delta Force，地图还摊在那儿。", _ci14)
_h14u._veto_fps = {}
_r14c = CC.ContinuousCognition._express(_h14u, _ci14)
check("14u 累计到 grounding_miss_max 才废弃止损并记 flag（防每拍重烧 LLM）",
      _r14c is False
      and _ci14.extra_attrs.get("status") == "discarded"
      and _ci14.extra_attrs.get("hallucination_flag") == "experience_unrecorded")
_ci14h = Node(id="CI_p513_honest", weight=0.5, label="intention",
              graph_space="self",
              extra_attrs={"type": "communication_intention",
                           "kind": "communication", "status": "ready",
                           "activation": 0.9, "basis": ["用户", "水豚"]})
kg.add_node(_ci14h)
_h14v = _mk_express_host14("特斯拉那页我刚才翻到了，挺有意思。", _ci14h)
_r14d = CC.ContinuousCognition._express(_h14v, _ci14h)
check("14v 诚实句不被新闸影响：仍正常表达并入队",
      _r14d is True and _ci14h.extra_attrs.get("status") == "expressed"
      and len(_h14v._queue) == 1, str(_r14d))

# ══════════ 15. P5.13 被动回合：无据句逐句摘除（回答不静默）══════════
_sr = lambda h, t: CC.ContinuousCognition.strip_ungrounded_sentences(h, t)
_mixed = "我刚退出了Delta Force，地图还摊在那儿。你说的水豚我记着呢。"
_out15 = _sr(_G14, _mixed)
check("15a 回答里无据经历句被摘掉，其余原样保留",
      "Delta Force" not in _out15 and "水豚我记着呢" in _out15, _out15)
check("15b 诚实回答一字不改（不误杀真实记录）",
      _sr(_G14, "特斯拉那页我刚才翻到了。杀戮尖塔2我打到第9层。")
      == "特斯拉那页我刚才翻到了。杀戮尖塔2我打到第9层。")
_all_fab = "我刚退出了Delta Force，地图还摊在那儿。"
check("15c 整条都是无据句时不吞答复：原样返回（回答路径绝不静默）",
      _sr(_G14, _all_fab) == _all_fab, _sr(_G14, _all_fab))
check("15d 关闸后被动摘除同样失活（同一开关）",
      _sr(_mk_ground_host(_ACTS14, _USERS14, gate=False), _mixed) == _mixed)
check("15e 归因幻觉在被动路径同样摘除（\"你提过X\"无据）",
      "流畅度" not in _sr(
          _G14, '你之前提到过"流畅度"，我觉得也是。水豚那事后来怎么样了'),
      _sr(_G14, '你之前提到过"流畅度"，我觉得也是。水豚那事后来怎么样了'))

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
