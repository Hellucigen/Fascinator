# -*- coding: utf-8 -*-
"""三种表达动机（认知/社交/情境）受控实验 — 2026-12-02。

纪律：
  · 完全不碰生产记忆——用 tempfile 里的合成 chat_log / activities_state，
    真 ContinuousCognition + 真 KnowledgeGraph，只是不加载 runtime_graph。
  · 关键判定走生产方法本体：_social_lane / _evaluate_expression_v2 /
    _social_context / _said_recent / build_proactive_user / _express。
  · 只把外部依赖（LLM / drive / chat_log）做成桩。

运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_social_expression_20261202.py
"""
import os
import sys
import time
import json
import tempfile
import types
from collections import deque

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

import usage_ledger as _ul
_ul._PATH = os.path.join(tempfile.mkdtemp(), "usage.jsonl")

from graph_model import KnowledgeGraph, Node
import continuous_cognition as CC

FAIL = []
RECORDS = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {str(detail)[:240]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)
    RECORDS.append({"场景": name, "通过": bool(cond), "说明": str(detail)[:300]})


# ── 桩 ──────────────────────────────────────────────────────────────
class StubEngine:
    _running = False
    def get_topk(self, k=15): return [], []
    def decay_step(self): pass
    def diffuse_step(self): pass
    def mark_active(self, ids): pass
    def register_activation_source(self, *a, **k): pass
    def clear_anchors(self): pass


class StubNLP:
    def __init__(self, responder=None):
        from langchain_core.runnables import RunnableLambda
        self.responder = responder or (lambda p: "NO_SPEAK")
        self.calls = []
        outer = self
        def _fn(prompt):
            outer.calls.append(prompt)
            return types.SimpleNamespace(content=outer.responder(prompt))
        self.chat_llm = RunnableLambda(_fn)
    def system_prompt(self, task): return "SYS-PROACTIVE"


class StubChatLog:
    def __init__(self, rows): self._rows = rows
    def recent(self, n=50): return self._rows[-n:]
    def record(self, **kw): self._rows.append(kw)


class StubDrive:
    """_cognitive_snapshot 读 de.field.drives.levels()。"""
    def __init__(self, social=0.5, curiosity=0.5):
        self.field = types.SimpleNamespace(
            drives=types.SimpleNamespace(
                levels=lambda: {"social": social, "curiosity": curiosity}),
            networks=types.SimpleNamespace(levels=lambda: {}),
            tensions=types.SimpleNamespace(levels=lambda: {}))


def now_iso(offset_s=0):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + offset_s))


def mk_cc(rows=None, social=0.5, responder=None, interests=None,
          activities=None):
    cfg = {"continuous_cognition": {},
           "expression_decision_v2": True,
           "expression_dedup_window_s": 1800,
           "expression_defer_max_s": 1800,
           "inhibition_cooldown_s": 0,
           "proactive_hot_gap_s": 0,
           "user_typing_pause_enabled": False,
           "stance_silence_enabled": False,
           "social_expression_enabled": True,
           "self_spoken_quiet_s": 0,
           "grounded_voice": False,
           "citation_ledger_enabled": False}
    kg = KnowledgeGraph()
    cc = CC.ContinuousCognition(kg, StubEngine(),
                                StubNLP(responder), None, cfg)
    cc.config = cfg
    cc.chat_log = StubChatLog(rows or [])
    cc.drive_evaluator = StubDrive(social=social)
    cc._queue = deque(maxlen=200)
    cc._channels = []
    cc.channels = []
    cc._save_fn = None
    cc.buffer = None
    cc.action_manager = None
    cc.llm_budget = types.SimpleNamespace(
        can_call=lambda *a: True, register=lambda *a, **k: None)
    cc._topic_suppressions = {}
    import threading
    cc._topic_sup_lock = threading.Lock()
    for _m in ("_register_veto_fp", "_register_fail_fp", "_fail_fp_pause",
               "_topic_suppression_hit", "_topic_fresh_progress",
               "_leak_guard", "derive_self_facts"):
        setattr(cc, _m, types.MethodType(getattr(CC.ContinuousCognition, _m), cc))
    # 合成活跃兴趣 / 活动（避免读生产文件）
    if interests:
        for nid in interests:
            kg.add_node(Node(id=nid, weight=0.5, label="declarative-semantic",
                             graph_space="semantic",
                             extra_attrs={"interest": {"level": 0.8},
                                          "type": "concept"}))
    if activities:
        cc._activity_state_lines = lambda: list(activities)
    else:
        cc._activity_state_lines = lambda: []
    # _express 所需的最小宿主接口（生产由 app 注入）
    cc._raw_dialog = lambda: []
    cc._life_events = lambda: []
    cc._grounding_hit = lambda *a, **k: None
    cc._semantic_repeat_hit = lambda *a, **k: None
    cc._motive_leak_hit = lambda *a, **k: None
    cc._voice_readout = lambda: []
    cc._stance_readout = lambda *a, **k: {"one_thing": 0, "silence_prior": 0,
                                          "stances": {}, "observe_first": False}
    cc._last_express_ts = 0.0
    cc._express_count_hour = deque()
    return kg, cc


def ci(kg, nid, basis, goal="follow_up", act=0.95,
       dialogue_act="sharing", kind="communication", atype=None,
       status=CC.ST_READY, tp="communication_intention"):
    ea = {"type": tp, "kind": kind, "status": status,
          "basis": basis, "activation": act, "score": act,
          "explain": {"user_relevance": 0.4, "social_relevance": 0.3,
                      "emotion_present": 0.0},
          "born_ts": time.time(), "last_change_ts": time.time(),
          "illocutionary_act": "assertive", "dialogue_act": dialogue_act,
          "reply_goal": goal, "affinity": 0.4}
    if atype:
        ea["act_type"] = atype
    kg.add_node(Node(id=nid, weight=0.5, label="intention",
                     graph_space="self", extra_attrs=ea))
    return kg.nodes[nid]


def episode(kg, nid):
    kg.add_node(Node(id=nid, weight=0.5, label="declarative-episodic",
                     graph_space="episodic", extra_attrs={}))


print("=" * 72)
print("三种表达动机受控实验 — 2026-12-02（不碰生产记忆）")
print("=" * 72)

# ── 场景1：长时间无发言，但有未结束话题 ────────────────────────────
rows1 = [
    {"time": now_iso(-3 * 3600), "user_input": "最近在玩杀戮尖塔2，打到第几层了",
     "system_response": "我最近没打，你玩得怎么样？", "proactive": False},
    {"time": now_iso(-2.5 * 3600), "user_input": "我在克拉玛依上学，这边下好大的雪",
     "system_response": "雪厚，走路当心点", "proactive": False},
]
kg, cc = mk_cc(rows1, interests=["杀戮尖塔"])
c1 = ci(kg, "CI_s1", ["用户", "杀戮尖塔"])
_lane = cc._social_lane(c1, time.time())
_sc = cc._social_context()
pick, val = cc._evaluate_expression_v2(time.time(), True, 0)
check("1 长沉默但有未结束话题→社交通道开",
      _lane and _sc["ok"] and pick is c1 and
      c1.extra_attrs["expression_eval"]["reason"] == "social_context_bar_met",
      f"lane={_lane} topics={_sc['topics'][:2]} verdict={c1.extra_attrs.get('expression_eval',{}).get('reason')}")

# ── 场景2：无新输入，有可自然延续的旧话题 ──────────────────────────
rows2 = [{"time": now_iso(-5 * 3600), "user_input": "上次那个游戏我还没打完，回头接着聊",
          "system_response": "好，等你打完说", "proactive": False}]
kg, cc = mk_cc(rows2, interests=["杀戮尖塔"])
c2 = ci(kg, "CI_s2", ["用户", "杀戮尖塔"], atype="revisit_interest")
check("2 无新认知但有旧话题→社交资格成立",
      cc._social_lane(c2, time.time()) and bool(cc._social_context()["topics"]),
      cc._social_context()["topics"])

# ── 场景3：频繁讨论某游戏→可主动提起 ──────────────────────────────
rows3 = [{"time": now_iso(-i * 600), "user_input": f"又开了一局杀戮尖塔，这次是第{i}局",
          "system_response": "打得怎么样", "proactive": False} for i in range(1, 4)]
kg, cc = mk_cc(rows3, interests=["杀戮尖塔"])
c3 = ci(kg, "CI_s3", ["杀戮尖塔", "用户"])
sc3 = cc._social_context()
check("3 频繁讨论的游戏→进入兴趣与话题上下文",
      "杀戮尖塔" in sc3["interests"] and len(sc3["topics"]) >= 3,
      sc3)

# ── 场景4：无认知新发现，但有日常闲聊机会 ──────────────────────────
kg, cc = mk_cc([{"time": now_iso(-3600), "user_input": "今天路上看到有人在堆雪人",
                 "system_response": "好玩吗", "proactive": False}])
c4 = ci(kg, "CI_s4", ["用户", "雪"], goal="follow_up")
ev4 = cc._basis_evidence(c4.extra_attrs["basis"])
pick4, _ = cc._evaluate_expression_v2(time.time(), True, 0)
check("4 无认知证据仍可社交表达",
      not any(ev4.values()) and pick4 is c4 and
      c4.extra_attrs["expression_eval"]["reason"] == "social_context_bar_met",
      f"evidence={ev4} verdict={c4.extra_attrs.get('expression_eval',{}).get('reason')}")

# ── 场景5：没有任何话题→正常沉默 ──────────────────────────────────
kg, cc = mk_cc([])   # 无对话、无兴趣、无活动
c5 = ci(kg, "CI_s5", ["用户"])
check("5 无话题→社交通道关闭，正常沉默",
      not cc._social_lane(c5, time.time()) and not cc._social_context()["ok"])

# ── 场景6：同话题短时间反复出现→避免复读 ──────────────────────────
rows6 = [{"time": now_iso(-600), "user_input": "我们聊雪吧",
          "system_response": "好，雪", "proactive": False}]
kg, cc = mk_cc(rows6)
# 先表达一次（同 basis 同 goal）
c6a = ci(kg, "CI_s6a", ["用户", "雪"], goal="follow_up")
c6a.extra_attrs.update({"status": CC.ST_EXPRESSED,
                        "expressed_at_ts": time.time(),
                        "expressed_text": "雪挺好看的"})
c6b = ci(kg, "CI_s6b", ["用户", "雪"], goal="follow_up")
_dup6 = cc._is_duplicate_recent(c6b, time.time(), 1800)
check("6 同话题同配方→duplicate_recent 拦住",
      _dup6, f"dup={_dup6}")

# ── 场景7：用户的话不会被记成 Haru 说过的话 ────────────────────────
rows7 = [
    {"time": now_iso(-120), "user_input": "谢谢，你还记得我在哪里上学吗",
     "system_response": "不记得了", "proactive": False},
    {"time": now_iso(-90), "user_input": "我在克拉玛依上学",
     "system_response": "哦，克拉玛依", "proactive": False},
    {"time": now_iso(-60), "user_input": "很无聊",
     "system_response": "嗯，那就慢慢走", "proactive": False},
    {"time": now_iso(-600), "user_input": "我主动说过的一句话",
     "system_response": "这是我自己说的", "proactive": True},
]
kg, cc = mk_cc(rows7)
said = cc._said_recent()
texts = [t for t, _ts in said]
_ledger = cc._spoken_ledger()
ledger_texts = [t for _e, t in _ledger]
check("7 prompt『我最近说过』不含用户原话，且含她自己的话",
      not any(x in texts for x in ("很无聊", "我在克拉玛依上学",
                                  "谢谢，你还记得我在哪里上学吗"))
      and any(x in texts for x in ("嗯，那就慢慢走", "哦，克拉玛依", "不记得了")),
      f"said={texts}")
check("7b 防复读账本仍含用户话（硬闸不退化）",
      any("很无聊" in t for t in ledger_texts),
      f"ledger_has_user={any('很无聊' in t for t in ledger_texts)}")

# ── 场景8：认知表达仍守原证据标准 ─────────────────────────────────
kg, cc = mk_cc([])
kg.add_node(Node(id="水豚", weight=0.5, label="declarative-semantic",
                 graph_space="semantic", extra_attrs={"type": "concept"}))
c8 = ci(kg, "CI_cog", ["水豚"], goal="share_related_knowledge",
        dialogue_act=None, kind="communication")
pick8, _ = cc._evaluate_expression_v2(time.time(), True, 0)
ev8 = c8.extra_attrs.get("expression_eval", {})
check("8 认知念头无证据→仍 eligibility_no_evidence",
      pick8 is not c8 and ev8.get("reason") == "eligibility_no_evidence"
      and c8.extra_attrs.get("expression_lane") != "social",
      ev8)

# ── 场景9：社交表达不冒充真实新经历 ───────────────────────────────
rows9 = [{"time": now_iso(-1800), "user_input": "我昨天去看了极光",
          "system_response": "真漂亮吧", "proactive": False}]
kg, cc = mk_cc(rows9, interests=["极光"])
c9 = ci(kg, "CI_s9", ["用户", "极光"], goal="follow_up")
c9.extra_attrs["expression_lane"] = "social"
_prompt_user = cc.build_proactive_user(c9, "【材料】测试", rows9)
check("9 社交 prompt 显式禁止编造、说明无需新发现",
      "不需要新的结论或新证据" in _prompt_user
      and "不许编造没发生过的事" in _prompt_user
      and "可以自然接上的旧话题" in _prompt_user,
      _prompt_user[-600:])

# ── 场景10：用户正在输入→不打断 ───────────────────────────────────
kg, cc = mk_cc(rows1)
cc._user_typing_active = lambda: True
_before = list(cc.nlp.calls)
cc.tick_express_check()
check("10 用户正在输入→零 LLM 调用",
      len(cc.nlp.calls) == len(_before),
      f"calls={len(cc.nlp.calls)-len(_before)}")

# ── 场景11：社交表达成功投递（中文真实样本） ──────────────────────
rows11 = [{"time": now_iso(-4000), "user_input": "最近在玩杀戮尖塔2，天赋树挺有意思",
           "system_response": "是吗，讲讲", "proactive": False}]
_zh = "你那局杀戮尖塔后来怎么样了？我正好奇呢。"
kg, cc = mk_cc(rows11, interests=["杀戮尖塔"], responder=lambda p: _zh)
c11 = ci(kg, "CI_s11", ["用户", "杀戮尖塔"], goal="follow_up")
# 绑定表达所需方法（生产宿主在 app 里注入，这里用最小桩）
for _m in ("_raw_dialog", "_life_events", "_grounding_hit", "_semantic_repeat_hit",
           "_voice_readout", "_stance_readout", "_motive_leak_hit"):
    if not hasattr(cc, _m):
        setattr(cc, _m, (lambda *a, **k: None) if _m != "_life_events" else (lambda: []))
cc._life_events = lambda: []
cc._grounding_hit = lambda *a, **k: None
cc._semantic_repeat_hit = lambda *a, **k: None
cc._motive_leak_hit = lambda *a, **k: None
cc._voice_readout = lambda: []
cc._raw_dialog = lambda: []
cc.expression_audit_enabled = False
import continuous_cognition as _ccmod
# 直接走 _express，观察入队
cc._last_express_ts = 0.0
cc._express_count_hour = deque()
r11 = cc._express(c11)
check("11 社交表达中文样本→表达成功并入队",
      bool(r11) and len(cc._queue) == 1 and
      cc._queue[0]["text"] == _zh,
      f"r={r11} queue={len(cc._queue)} text={cc._queue[0]['text'] if cc._queue else ''} "
      f"status={c11.extra_attrs.get('status')} eval={c11.extra_attrs.get('expression_eval')} "
      f"llm_calls={len(cc.nlp.calls)}")

# ── 场景12：NO_SPEAK 保持真正的表达选择 ───────────────────────────
kg, cc = mk_cc(rows11, interests=["杀戮尖塔"], responder=lambda p: "NO_SPEAK")
c12 = ci(kg, "CI_s12", ["用户", "杀戮尖塔"], goal="follow_up")
for _m in ("_raw_dialog", "_life_events", "_grounding_hit", "_semantic_repeat_hit",
           "_voice_readout", "_stance_readout", "_motive_leak_hit"):
    setattr(cc, _m, (lambda *a, **k: None) if _m != "_life_events" else (lambda: []))
cc._last_express_ts = 0.0
cc._express_count_hour = deque()
r12 = cc._express(c12)
check("12 社交语境下仍可 NO_SPEAK（沉默合法）",
      r12 is False and len(cc._queue) == 0 and
      c12.extra_attrs["status"] == CC.ST_DISCARDED,
      f"r={r12} status={c12.extra_attrs.get('status')}")

# ── 场景13：延续用户旧话不被审计误杀，编造仍 veto ────────────────
rows13 = [{"time": now_iso(-4000), "user_input": "我在克拉玛依上学",
           "system_response": "哦，克拉玛依", "proactive": False}]
kg, cc = mk_cc(rows13)
_au_true = {"claims": [{"s": "你之前说在克拉玛依上学", "kind": "factual",
                        "source": None, "grounded": False}], "verdict": "veto"}
_r_true = cc._audit_user_truth_rescue(_au_true, "你之前说在克拉玛依上学")
check("13 延续用户真实旧话→审计校正为有据",
      _r_true["verdict"] == "pass" and
      _r_true["claims"][0]["source"] == "user_truth",
      _r_true)
_au_fake = {"claims": [{"s": "你之前说在火星上学", "kind": "factual",
                        "source": None, "grounded": False}], "verdict": "veto"}
_r_fake = cc._audit_user_truth_rescue(_au_fake, "你之前说在火星上学")
check("13b 编造用户没说过的话→仍 veto",
      _r_fake["verdict"] == "veto" and
      _r_fake["claims"][0]["grounded"] is False,
      _r_fake)

print("=" * 72)
print(f"总计 {len(RECORDS)} 项，失败 {len(FAIL)} 项")
if FAIL:
    print("FAILED:", "、".join(FAIL))
    sys.exit(1)
print("ALL PASS")
