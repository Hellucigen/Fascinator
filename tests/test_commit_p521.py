# test_commit_p521.py — P5.21 统一材料路由 + E3 操作闸 + I3/I4/I5 + P2 记忆标记
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p521.py
import os
import sys
import time
import types
import inspect as _ins

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node
from cognitive_complexity import l1_short_allowed
from cognitive_context import compile_for_language

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:150]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


# ── 路由谓词三态（P5.21 统一材料）──
check("R1 统一开启+无动作证据 → 不走 L1 薄路径（走 L2 全材料）",
      l1_short_allowed({}, False) is False)
check("R2 统一开启+动作证据在场 → 保留 L1 快路径（先行动后回复）",
      l1_short_allowed({}, True) is True)
check("R3 开关关 → 旧行为逐字恢复（一律允许）",
      l1_short_allowed({"l1_unified_material": False}, False) is True)

# ── 材料超集契约 ──
_ctx = {
    "perception": {"parsed": {"response_expectation": "medium",
                              "suggested_reply_goals": ["answer"]}},
    "state": {"mood": "平静", "cognitive_state": "在想风的事",
              "world_state": {}, "attention": {"active_core": [
                  {"id": "风", "act": 0.4}]}},
    "memory": {"recent_dialogue": [
        {"user_input": "你清理了什么东西",
         "system_response": "我刚把几个卡住的推理节点理顺了",
         "proactive": False, "epistemic": "utterance",
         "time": "2026-11-05T19:58:05"}],
        "life_facts": ["- 11-05 17:47 我做过 review"]},
    "motivation": {}, "decision": {"should_respond": True,
                                   "length_constraint": "一句话",
                                   "ask_question": False},
    "evidence": {}, "constraints": [],
    "self_facts": [{"text": "行动记录：11-05 17:47 我做过 review",
                    "subject": "self", "category": "experience",
                    "status": "known_true", "source": "action_ledger",
                    "time": "11-05 17:47", "phase": ""}],
}
l2 = compile_for_language(_ctx, path="L2")
l1 = compile_for_language(_ctx, path="L1")
_sem_map = {"decision": "decision", "outline": "outline",
            "mood": "mood", "cognitive_state": "cognitive_state",
            "self_facts": "self_facts", "action_evidence": "action_evidence",
            "session_evidence": "session_evidence"}
missing = [k for k in _sem_map
           if (k in l1 and l1.get(k)) and not l2.get(_sem_map[k])]
check("M1 L1 消费的全部信息在 L2 编译中语义在场（无降级）",
      not missing, f"降级键:{missing}")
check("M1b 约束/言外行为经改名等价抵达（response_constraints/landscape）",
      l2.get("response_constraints") == l1.get("constraints")
      and ("speech_act" not in l1 or not l1["speech_act"].get("concept")
           or (l2.get("speech_act_landscape") or {}).get("concept")
           == l1["speech_act"].get("concept")))
check("M2 L2 含行动事实段（recent_facts=17:47 review 在场）",
      isinstance(l2.get("recent_facts"), list)
      and any("review" in str(x) for x in l2.get("recent_facts") or []))
check("M3 L2 含近对话（utterance 行可达 L2 消费侧）",
      any("推理节点" in str(x.get("system_response", ""))
          for x in l2.get("recent_dialogue") or []))
check("M4 L2 含认知状态切片与 self_facts 段",
      bool(l2.get("cognitive_state"))
      and "关于我自己的事实" in str(l2.get("self_facts") or "")
      and "review" in str(l2.get("self_facts") or ""))
lg = compile_for_language(_ctx, path="L2", grounded=True)
check("M5 grounded_voice 下统一管线同受同一剥离（无路径失配）",
      ("cognitive_state" not in lg) == ("cognitive_state" not in
                                        compile_for_language(_ctx, path="L1",
                                                             grounded=True)))

# ── E3 操作完成声称对勘（真实事故句回归）──
from continuous_cognition import _grounding_sentence_hit as gsh
import time as _tt
_today = _tt.strftime("%m-%d")
LEDGER = [f"- {_today} 17:47 我做过 review"]
THR, MING = 0.30, 3
check("E1 '我刚理完那堆卡住的节点'（21:29 原句，台账无'理'操作）→拦",
      gsh("我刚理完那堆卡住的节点，图谱清爽了不少", LEDGER, [], THR, MING)
      == "operation_unrecorded")
check("E2 '刚理完那些卡住的节点'（20:59 原句，全史无'理'）→拦",
      gsh("刚理完那些卡住的节点，现在图谱里清爽多了",
          ["- 10-25 02:17 我做过 review"], [], THR, MING)
      == "operation_unrecorded")
check("E3 '刚做完review'（当日有 review 行）→放行（有据真话不误伤）",
      gsh("我刚做完review，有点累", LEDGER, [], THR, MING) == "")
check("E4 '查过那个资料了' 台账有'检索记录'行 → 同义词桥放行",
      gsh("那个我查过资料了",
          ["- 10-20 11:00 我执行 search：资料检索"], [], THR, MING) == "")
check("E5 hedge 不判：'要是理完了就好了'",
      gsh("要是理完了就好了", LEDGER, [], THR, MING) == "")
check("E6 过去时+全史有据：'上次理顺过配置'（历史含'整理'）→放行",
      gsh("上次我把配置理顺过", ["- 10-11 13:00 我整理过配置"], [],
          THR, MING) == "")
check("E7 纯状态句不触发：'图谱里清爽多了'（无动结式）",
      gsh("现在图谱里清爽多了", LEDGER, [], THR, MING) == "")
import types as _t2
import continuous_cognition as _ccm
from continuous_cognition import _grounding_sentence_hit as _g2
from continuous_cognition import _operation_subject_conflict
kgx = KnowledgeGraph()
kgx.save = lambda *a, **k: None
ccx = _t2.SimpleNamespace(kg=kgx, cfg={}, config={}, _emb_mgr=None,
                          timeline=None, chat_log=None)
ccx._life_events = lambda *a, **k: [ln.lstrip("- ") for ln in LEDGER]
ccx._action_truth_lines = _t2.MethodType(
    _ccm.ContinuousCognition._action_truth_lines, ccx)
ccx._user_truth_lines = _t2.MethodType(
    _ccm.ContinuousCognition._user_truth_lines, ccx)
ccx.strip_ungrounded_sentences = _t2.MethodType(
    _ccm.ContinuousCognition.strip_ungrounded_sentences, ccx)
out = ccx.strip_ungrounded_sentences(
    "晚上好呀，很高兴见到你。我刚理完那堆卡住的节点，清爽多了。")
check("E8 被动 strip：陪伴句保留、虚报操作句剔除",
      "晚上好呀" in out and "理完" not in out, out)

# ── I3 便签默认关闭 ──
import config as _cfg
check("I1 charon_journal_enabled 默认 False（气泡单份）",
      _cfg.DEFAULT_CONFIG.get("charon_journal_enabled", False) is False)

# ── P1：主语滑移核 / I5 capture 前移 / I4 放行日志 ──
from continuous_cognition import _operation_subject_conflict
import continuous_cognition as _ccm2
_vp_rows = [time.strftime("- %m-%d 19:57 用户开始玩VPet了")]
check("P-a 主语滑移：'我刚开了个VPet'（账本行主体全为用户）→拦",
      _g2("我刚开了个VPet，正看着它转", _vp_rows, [], THR, MING)
      == "operation_by_other")
check("P-b 无第一人称描述不判滑移（'VPet在小屋里转'）",
      _g2("VPet在小屋里转来转去", _vp_rows, [], THR, MING) == "")
check("P-c 她自己开的行在列 → 不算滑移（主体=我）",
      not _operation_subject_conflict(
          "我刚开了个VPet", ["- 11-05 19:57 我开了个VPet窗口"]))
check("P-c2 混合账本：无关的她方行不抵消用户行滑移",
      _operation_subject_conflict(
          "我刚开了个VPet",
          _vp_rows + [time.strftime("- %m-%d 17:47 我做过 review")]))
import inspect as _ins
_cc_src = _ins.getsource(_ccm2.ContinuousCognition._express)
check("P-d I5 capture 已前移至 prompt 构建处（veto 之前）",
      _cc_src.index('_cap("proactive"') < _cc_src.index(
          "_material_fingerprint(user)"))
check("P-e I4 放行日志事件名就位（env_grounding_pass 在源码）",
      "env_grounding_pass" in _cc_src)

# ── P2-①②③：observe 通道 / 自我定义记忆 / 反刍熔断 ──
import time as _t2
from self_graph import inject_emotion
from continuous_cognition import (_mark_emotion_recall,
                                  emotion_cued_recall as _ecr)
from continuous_cognition import render_cognitive_state as _rcs

kg8 = KnowledgeGraph()
kg8.save = lambda *a, **k: None
kg8.add_node(Node(id="Self", weight=1.0, label="self", graph_space="self",
                  extra_attrs={}))
kg8.add_node(Node(id="难过", weight=0.3, label="declarative-semantic",
                  graph_space="cognitive",
                  extra_attrs={"type": "emotion", "valence": -0.6}))
inject_emotion(kg8, "把养了三年的鱼冲下了水槽", "难过")   # 首次=建边
inject_emotion(kg8, "把养了三年的鱼冲下了水槽", "难过")   # 佐证1
inject_emotion(kg8, "把养了三年的鱼冲下了水槽", "难过")   # 佐证2
_e1 = kg8.get_edge("事件: 把养了三年的鱼冲下了水槽", "难过", "导致") \
    or kg8.get_edge("事件: 把养了三年的鱼冲下了水槽", "难过", "导致")
check("P2-1 同事件二次语义佐证→引发边 n_observations=2（observe 通道）",
      _e1 is not None
      and int((_e1.extra_attrs or {}).get("n_observations") or 0) == 2,
      str((_e1.extra_attrs or {}) if _e1 else None))
check("P2-1b 权重不动（因果是陈述不是强度）",
      _e1 is not None and abs(float(_e1.weight) - 0.7) < 1e-9)

for _ in range(3):
    _mark_emotion_recall(kg8, [("事件: 把养了三年的鱼冲下了水槽", "")], {})
_nd = kg8.nodes["事件: 把养了三年的鱼冲下了水槽"]
check("P2-2 三次回捞→self_defining=True（自我定义记忆显式化）",
      _nd.extra_attrs.get("self_defining") is True)
check("P2-2b rif_hits 同步累计（熔断数据面就绪）",
      len(_nd.extra_attrs.get("rif_hits") or []) >= 3)

kg9 = KnowledgeGraph()
kg9.save = lambda *a, **k: None


def _ev9(nid, act, sd=False, rif=0):
    kg9.add_node(Node(id=nid, weight=0.4, label="declarative-episodic",
                      graph_space="episodic", extra_attrs={
                          "event_timestamp": "2026-09-12 09:00:00",
                          **({"self_defining": True} if sd else {}),
                          **({"rif_hits": [_t2.time() - 1000,
                                           _t2.time() - 900]}
                             if rif else {})}))
    kg9.nodes[nid].activation = act


kg9.add_node(Node(id="难过", weight=0.3, label="declarative-semantic",
                  graph_space="cognitive",
                  extra_attrs={"type": "emotion", "valence": -0.6}))
kg9.nodes["难过"].activation = 0.8
_ev9("事件: A重要但少激活", 0.2, sd=True)
_ev9("事件: B普通高激活", 0.5, rif=2)
_ev9("事件: C普通中激活", 0.4)
from graph_model import Edge as _E9
for _nid in ("事件: A重要但少激活", "事件: B普通高激活",
             "事件: C普通中激活"):
    kg9.add_edge(_E9(src=_nid, dst="难过", relation="引发", weight=0.7,
                     relation_category="causal_relation"))
r = _ecr(kg9, {"self_defining_k": 3}, limit=3)
order = [p[0] for p in r[2]] if r else []
check("P2-3 排序：自我定义>B(RIF折减)>C",
      order[:1] == ["事件: A重要但少激活"]
      and order[1:2] == ["事件: C普通中激活"], str(order))
check("P2-3b RIF 两次命中事件被 ×0.5 折到 C 之后",
      order[1:2] == ["事件: C普通中激活"]
      and order[2:3] == ["事件: B普通高激活"], str(order))
out9 = _rcs(kg9, ci=None, emotion_cued=r)
check("P2-4 自我定义事件带重要注记",
      "这对你很重要" in out9, out9[-300:])

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
