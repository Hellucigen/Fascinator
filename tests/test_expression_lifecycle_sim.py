# -*- coding: utf-8 -*-
"""表达生命周期端到端离线模拟（2026-11-11）。
真实 ContinuousCognition + 可控 stub llm + 虚拟时钟直驱
_evaluate_expression_v2(now, ...)，覆盖任务书全部状态转换：
express/suppress/defer/冷却/新证据解除/commitment 豁免/veto/送达记账/
枢纽不衰减/defer-suppress 键隔离。零真实 LLM、零生产数据、零网络。
注意：本模拟验证的是**离线行为链**，不等价于生产验证。"""
import sys, os, time, json, types
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.basicConfig(level=logging.CRITICAL)
from continuous_cognition import ContinuousCognition
from graph_model import KnowledgeGraph, Node
from chat_log import ChatLog

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

PASS_JSON = json.dumps({"claims": [
    {"s": "今天刷到个帖子", "kind": "factual", "source": "E1", "grounded": True},
    {"s": "挺有意思的", "kind": "inner", "source": None, "grounded": True}],
    "verdict": "pass"}, ensure_ascii=False)
VETO_JSON = json.dumps({"claims": [
    {"s": "发呆看窗外", "kind": "factual", "source": None,
     "grounded": False}], "verdict": "veto"}, ensure_ascii=False)

class QueueNLP:
    """生成按草稿队列出队；审查按 audit 队列出队（pass/veto 可编排）。"""
    def __init__(self, drafts, audits):
        self.drafts, self.audits = list(drafts), list(audits)
        self.audit_calls = 0
    @property
    def chat_llm(self):
        return self._call
    def system_prompt(self, name):
        return "（测试模板）"
    def _call(self, msgs):
        txt = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if "事实核查器" in txt:
            self.audit_calls += 1
            out = self.audits.pop(0) if self.audits else PASS_JSON
        else:
            out = self.drafts.pop(0) if self.drafts else DRAFT0
        return type("R", (), {"content": out, "response_metadata":
                              {"finish_reason": "stop"}})()

DRAFT0 = "今天刷到个帖子，说有人把暗号接成梗，挺有意思的。"
_DRAFT_FAMS = [
    "今天刷到个帖子，topic{i} 的说法挺有意思的。",
    "刚翻到 topic{i} 相关的资料，有个细节之前没注意过。",
    "想了想 topic{i} 这件事，跟之前理解的不太一样。",
    "刚整理笔记整理到 topic{i}，有个地方记岔了。",
    "注意到 topic{i} 附近还有个没看过的条目，先记下。",
    "对 topic{i} 的看法变了，之前想简单了。",
]


def draft_i(i):
    return _DRAFT_FAMS[i % len(_DRAFT_FAMS)].format(i=i)

def make_cc():
    kg = KnowledgeGraph()
    cl = ChatLog(path=os.path.join(os.getcwd(), "data",
                                   f"cl_{time.time_ns()}.json"))
    cl.record(user_input="探针消息", system_response="回答")
    cfg = {"citation_ledger_enabled": True, "grounded_voice": True,
           "continuous_cognition": {"citation_ledger_enabled": True,
                                    "expression_audit_enabled": True},
           "expression_dedup_window_s": 3}
    return ContinuousCognition(kg, None, None, None, cfg,
                               chat_log=cl, channels=[])

cc = make_cc()
kg = cc.kg
for nid, space, act in (("能力_自我反思", "self", 0.35),
                        ("用户", "semantic", 0.84), ("Self", "self", 0.61),
                        ("特斯拉", "semantic", 1.2),
                        ("折叠飞机", "semantic", 1.25),
                        ("新料概念", "semantic", 1.3)):
    kg.add_node(Node(id=nid, graph_space=space, activation=act,
                     extra_attrs={}))

kg.get_node("折叠飞机").extra_attrs["text"] = (
    "折叠飞机：一款纸飞机设计分享页")     # J 场景 ledger 数据源（basis text）

_n = [0]
def mk_ci(basis, kind="communication", goal="share_related_knowledge",
          act=0.9, cstate=None):
    _n[0] += 1
    ea = {"type": "communication_intention", "kind": kind, "status": "ready",
          "activation": act, "score": act, "rehearsal_base": act,
          "basis": list(basis), "goal": None,
          "illocutionary_act": "assertive", "dialogue_act": "information_statement",
          "reply_goal": goal, "explain": {}, "created": "t",
          "born_ts": 1.0, "last_change_ts": 1.0, "born_pulse": 1}
    if cstate:
        ea["cstate"] = cstate
    n = Node(id=f"CI_SIM_{_n[0]}_{time.time_ns()}", weight=0.5,
             label="intention", graph_space="self", extra_attrs=ea)
    kg.add_node(n)
    return n

# _log_express_eval 包装计数（每拍判定留痕）
calls = []
_orig_log = cc._log_express_eval
def _spy(ci, ev, now):
    calls.append((ci.id, ev.get("verdict"), ev.get("reason")))
    return _orig_log(ci, ev, now)
cc._log_express_eval = _spy

_ = None
try:                    # langchain 预热：首次 import 秒级，会吃掉下
    from langchain_core.prompts import ChatPromptTemplate  # 面的虚拟 Δ
    _t = ChatPromptTemplate.from_messages(
        [("human", "{{x}}")], template_format="mustache")
except Exception:
    pass
NOW = time.time()      # 虚拟时钟与真实 epoch 同基：_express 送达
                       # 状态戳用真实 time.time()，混域会毁掉近窗比较
def evals(now):
    return cc._evaluate_expression_v2(now, True, 0)

# ── 场景 A：话题型念头成功表达（全闸真实通过）──────────────
A = mk_ci(["用户", "Self", "特斯拉"])
cc.nlp = QueueNLP([DRAFT0], [PASS_JSON])
act_before = {x: float(kg.get_node(x).activation)
              for x in ("用户", "Self", "特斯拉")}
best, val = evals(NOW)
check("A1 话题念头获 express 判定", best is A and val >= 0.67)
r = cc._express(best)
check("A2 _express 成功（生成+审计+全闸）", r is True)
check("A3 表达后身份枢纽激活不变（C-1 持续保证）",
      act_before == {x: float(kg.get_node(x).activation)
                     for x in ("用户", "Self", "特斯拉")})
# 模拟送达回执后的记账（真实触发点=note_delivery；此处直调等价回执后状态）
cc._stamp_shared(A, NOW)
check("A4 送达记账：basis 节点 last_shared_ts 盖上",
      float((kg.get_node("特斯拉").extra_attrs or {})
            .get("last_shared_ts") or 0) > 0)

# ── 场景 B：同材料换皮重生 → duplicate_recent → suppress 冷却 ──
B = mk_ci(["用户", "Self", "特斯拉"], act=0.95)
n_calls = len(calls)
best_b, _ = evals(NOW + 20)
check("B1 同材料重生判 suppress（duplicate_recent）",
      (B.id, "suppress", "duplicate_recent") in
      [(c[0], c[1], c[2]) for c in calls[n_calls:]])
check("B2 suppress 盖 last_suppress_ts",
      float((B.extra_attrs or {}).get("last_suppress_ts") or 0) == NOW + 20)
# 冷却期内再评：入口跳过（无新 log 行）
n_calls = len(calls)
evals(NOW + 30)
check("B3 冷却期内不重复全量评估（零新判定行）",
      len(calls) == n_calls)
# 冷却期出现新证据：新料入 basis + last_change_ts 更新 → 立即恢复
B.extra_attrs["basis"] = ["用户", "Self", "特斯拉", "新料概念"]
B.extra_attrs["last_change_ts"] = NOW + 50
cc.nlp = QueueNLP([draft_i(1)], [PASS_JSON])
best_b2, _ = evals(NOW + 15)
b_rows = [c for c in calls if c[0] == B.id]
check("B4 新证据立即解除 suppress 冷却（出现新判定且非 suppress）",
      len(b_rows) >= 2 and b_rows[-1][1] != "suppress")
r = cc._express(B)
check("B5 恢复后成功表达（新原料=延伸不是复读）", r is True)

# ── 场景 C：证据不足 defer + 冷却 + 不与 suppress 键互染 ────
C = mk_ci(["用户"], act=0.7)          # 纯枢纽 → hub_only defer（盖退避戳）
n_calls = len(calls)
best_c, _ = evals(NOW + 60)
check("C1 纯枢纽念头 hub_only defer（原语义保持）",
      (C.id, "defer", "hub_only_basis") in
      [(c[0], c[1], c[2]) for c in calls[n_calls:]])
check("C2 defer 盖 last_defer_ts、不盖 last_suppress_ts（键隔离）",
      float((C.extra_attrs or {}).get("last_defer_ts") or 0) == NOW + 60
      and "last_suppress_ts" not in (C.extra_attrs or {}))
n_calls = len(calls)
evals(NOW + 70)
check("C3 defer 冷却期内不重复评估", len(calls) == n_calls)

# ── 场景 D：纯自我念头——hub_only 豁免 + self_ref 资格全链路 ──
D = mk_ci(["Self", "能力_自我反思"], act=0.9)
cc.nlp = QueueNLP([draft_i(2)], [PASS_JSON])
best_d, _ = evals(NOW + 80)
check("D1 纯元认知念头不再被 hub_only 拦（self_ref 豁免生效）",
      best_d is D)
check("D2 判定不是 hub_only_basis",
      (D.id, "defer", "hub_only_basis") not in
      [(c[0], c[1], c[2]) for c in calls])
r = cc._express(D)
check("D3 纯自我反思念头成功表达（全链路打通）", r is True)

# ── 场景 E：commitment 豁免 suppress 冷却 ────────────────────
E = mk_ci(["用户", "特斯拉"], kind="commitment", goal=None, act=0.9,
          cstate="ready")
E.extra_attrs["last_suppress_ts"] = NOW + 80      # 模拟曾被 suppress
cc.nlp = QueueNLP([draft_i(3)], [PASS_JSON])
best_e, _ = evals(NOW + 90)
check("E1 commitment 不被 suppress 冷却跳过（owed 优先获评）",
      best_e is E)

# ── 场景 F：审计 veto → 不消耗分享状态、登记 veto 指纹 ──────
F = mk_ci(["折叠飞机"], act=0.9)
cc.nlp = QueueNLP([DRAFT0], [VETO_JSON])
r = cc._express(F)
check("F1 veto → 表达弃权", r is False)
check("F2 veto 不消耗分享状态（basis 无 shared 戳）",
      "last_shared_ts" not in (kg.get_node("折叠飞机").extra_attrs or {}))

# ── 场景 G：defer 与 suppress 键互不污染（同一念头先后两态）──
G = mk_ci(["用户"], act=0.7)                       # 纯枢纽 → 先 hub_only defer
evals(NOW + 100)
has_defer = "last_defer_ts" in (G.extra_attrs or {})
G.extra_attrs["basis"] = ["特斯拉", "新料概念"]     # 转成可表达材料
G.extra_attrs["last_change_ts"] = NOW + 110
cc.nlp = QueueNLP([draft_i(4)], [PASS_JSON])
g_rows_before = len([c for c in calls if c[0] == G.id])
best_g, _ = evals(NOW + 110)
g_rows = [c for c in calls if c[0] == G.id]
# 断言意图=旧 defer 不阻塞重评：G 获得新判定行且不再是 hub_only
# （同拍可能由更高分念头当选——那是正常 argmax，不是冷却阻塞）
check("G1 defer→材料更新→旧 defer 冷却被新证据解除、重回评估",
      has_defer and len(g_rows) > g_rows_before
      and g_rows[-1][1] != "defer" and g_rows[-1][2] != "hub_only_basis")
check("G2 全程无键互染",
      "last_suppress_ts" not in (G.extra_attrs or {}))

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")

# ── 场景 H：观点发展——同主题新结论（任务书 §二-2/§三-2）────────
H = mk_ci(["用户", "Self", "特斯拉"], act=0.92)
H.extra_attrs["viewpoint_ts"] = NOW + 130
dup = cc._is_duplicate_recent(H, NOW + 130, 1800.0)
check("H1 同材料+观点发展 → 不判复读", dup is False)
cc.nlp = QueueNLP([draft_i(5)], [PASS_JSON])
h_rows_before = len([c for c in calls if c[0] == H.id])
best_h, _ = evals(NOW + 130)
h_rows = [c for c in calls if c[0] == H.id]
check("H2 观点发展念头重回评估且不判复读/抑制",
      len(h_rows) > h_rows_before
      and h_rows[-1][1] not in ("suppress", "defer"))
r = cc._express(H)
check("H3 观点发展成功表达（主题同≠内容重复）", r is True)

# ── 场景 I：观点修正 → P1 命题闸豁免（§三-1）──────────────────
I = mk_ci(["用户", "特斯拉"], act=0.9)
I.extra_attrs["viewpoint_ts"] = NOW + 140
check("I1 P1 命题闸对观点修正放行", cc._cg_allows(I, NOW + 140) is True)
# H4 防御：伪造未来时间戳 → 豁免失效（回退普通判据，宁少豁免不伪造放行）
FAKE = mk_ci(["用户", "Self", "特斯拉"], act=0.92)
FAKE.extra_attrs["viewpoint_ts"] = NOW + 10 ** 9        # 未来 ~11 天
check("H4 未来时间戳不获豁免（dup 判据回退）",
      cc._is_duplicate_recent(FAKE, NOW + 130, 1800.0) is True)
# （P1 侧同款防御已实现；FAKE 的 basis 无命题文本走 _cg_allows 的
#  fail-open 放行路径，与豁免无关——该路径不构成可测断言，略。）

# ── 场景 J：主观 vs 事实表达——审计分类与账本（§四）────────────
J = mk_ci(["折叠飞机"], act=0.9)
# 喂一条新对话记录：ledger 收集在前 12 场景已消费完（collect=0 时
# audit 按 fail-open 跳过——生产语义正确），有新记录才有证据清单可审。
cc.chat_log.record(user_input="顺便说说你的想法", system_response="好")
cc.nlp = QueueNLP([draft_i(6)], [json.dumps({"claims": [
    {"s": "这游戏更新后变难了", "kind": "opinion", "source": None,
     "grounded": True},
    {"s": "挺有意思的", "kind": "inner", "source": None, "grounded": True}],
    "verdict": "pass"}, ensure_ascii=False)])
r = cc._express(J)
check("J1 观点+感受表达通过（无需外部出处）", r is True)
_ea = next(e for e in reversed(cc.chat_log.all() or [])
            if "topic6" in str(e.get("system_response") or ""))
_kinds = {str(c.get("kind")) for c in (_ea.get("claims") or [])}
check("J2 claims 账本带六类 kind 标记且 opinion 不进无据账",
      "opinion" in _kinds
      and all(not c.get("ungrounded") for c in (_ea.get("claims") or [])
              if c.get("kind") in ("opinion", "inner")))

# ── 场景 K：热聊弱抑制 vs 独处（§三-5 stance_silence 非偏置）────
sil_online = float(cc._stance_silence_prior() or 0.0)
check("K1 用户 5min 内发言 → 弱抑制≤0.1（陪伴克制，非禁言）",
      0.0 <= sil_online <= 0.1)
check("K2 抑制是分数项非资格闸（val=0.9 时仍可达线）",
      0.9 - sil_online >= 0.67)
sys.exit(0 if all(ok) else 1)
