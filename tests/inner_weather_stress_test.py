# inner_weather_stress_test.py — Project Inner Weather 阶段四：隔离图谱压力测试
# 全部使用真实机制与真实图谱结构；零 LLM 调用；不触碰 data/ 与生产图。
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/inner_weather_stress_test.py
import os
import sys
import time
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node, Edge
from continuous_cognition import (emotion_cued_recall, render_cognitive_state,
                                  _grounding_sentence_hit as gsh)
from activities import _emerge_hypotheses
import continuous_cognition as CC
from self_model import SelfGraphManager

RESULTS = []


def rec(group, name, verdict, detail=""):
    RESULTS.append((group, name, verdict, detail))
    print(f"[{verdict}] {group}/{name}" + (f" | {detail[:130]}" if detail else ""))


_TD = time.strftime("%Y-%m-%d")
_OLD = "2026-09-12 21:04:00"
_OLDER = "2026-06-03 09:30:00"


def mkkg():
    kg = KnowledgeGraph()
    kg.save = lambda *a, **k: None
    kg.add_node(Node(id="Self", weight=1.0, label="self", graph_space="self",
                     extra_attrs={}))
    return kg


def sem(kg, nid, act=0.5):
    kg.add_node(Node(id=nid, weight=0.4, label="declarative-semantic",
                     graph_space="semantic", extra_attrs={}))
    kg.nodes[nid].activation = act


def emo(kg, nid, val=0.0, act=0.0):
    kg.add_node(Node(id=nid, weight=0.3, label="declarative-semantic",
                     graph_space="cognitive",
                     extra_attrs={"type": "emotion", "valence": val}))
    kg.nodes[nid].activation = act


def event(kg, txt, ts=_OLD, act=0.4):
    nid = "事件: " + txt[:30]
    kg.add_node(Node(id=nid, weight=0.4, label="declarative-episodic",
                     graph_space="episodic",
                     extra_attrs={"event_timestamp": ts}))
    kg.nodes[nid].activation = act
    return nid


def link(kg, a, b, rel="引发", w=0.7):
    return kg.add_edge(Edge(src=a, dst=b, relation=rel, weight=w))


def ccstub(kg, life_events=None, chat_rows=None):
    cc = types.SimpleNamespace(kg=kg, _emb_mgr=None, timeline=None,
                               chat_log=None, config={}, cfg={},
                               _STANCE_IDS=("立场: 陪伴不等于一直说话",))
    if chat_rows is not None:
        cc.chat_log = types.SimpleNamespace(recent=lambda n=200: chat_rows)
    le = life_events if life_events is not None else []
    cc._life_events = lambda *a, **k: list(le)
    for fn in ("_action_truth_lines", "_user_truth_lines",
               "strip_ungrounded_sentences", "derive_self_facts",
               "_stance_silence_prior", "_stance_readout"):
        if hasattr(CC.ContinuousCognition, fn):
            setattr(cc, fn, types.MethodType(
                getattr(CC.ContinuousCognition, fn), cc))
    return cc


# ══════════════ 记忆组 ══════════════
kg = mkkg()
sem(kg, "星图")
n0 = len(kg.nodes)
kg.add_edge(Edge(src="Self", dst="星图", relation="关于", weight=0.4,
                 relation_category="cognitive_relation"))
rec("记忆", "Me1 第一次接触→节点+边诞生", len(kg.nodes) == n0 + 0 and "星图" in kg.nodes)
# Me2 重复同关系边（幂等 or 更新？实测）
e_before = len(kg.edges)
kg.add_edge(Edge(src="Self", dst="星图", relation="关于", weight=0.4,
                 relation_category="cognitive_relation"))
same_cnt = len(kg.edges) == e_before
rec("记忆", "Me2 重复接触→同对同关系边幂等（不重复建边）", same_cnt,
    f"edges {e_before}->{len(kg.edges)}")
# Me3 两段远距离经历+相似情绪→情绪通道双捞
kg = mkkg()
emo(kg, "难过", val=-0.6, act=1.0)
e1 = event(kg, "把养了三年的鱼冲下了水槽", ts=_OLDER)
e2 = event(kg, "外婆走后第一次回老屋", ts=_OLD)
link(kg, e1, "难过"); link(kg, e2, "难过")
res = emotion_cued_recall(kg, {})
rec("记忆", "Me3 相隔数月的相似情绪经历都被回捞",
    res is not None and {p[0] for p in res[2]} == {e1, e2}, str(res))
# Me4 冲突/反例：偏好置信——正例升、反例降、单次反例不翻转
import time as _tt
def _pv(src="multiple_experiences", conf=0.6, refs=None):
    return {"source": src, "confidence": conf,
            "evidence_count": len(refs or ["r1"]),
            "first_observed": _tt.strftime("%Y-%m-%d %H:%M:%S"),
            "last_reinforced": _tt.strftime("%Y-%m-%d %H:%M:%S"),
            "evidence_refs": refs or ["r1"]}
kg = mkkg()
sm = SelfGraphManager(kg)
sm.upsert_preference("杀戮尖塔", _pv(conf=0.6))
c0 = float(kg.nodes["偏好: 杀戮尖塔"].confidence)
sm.adjust_preference_confidence("杀戮尖塔", +0.05)
c1 = float(kg.nodes["偏好: 杀戮尖塔"].confidence)
sm.adjust_preference_confidence("杀戮尖塔", -0.15)
c2 = float(kg.nodes["偏好: 杀戮尖塔"].confidence)
ok = (c1 > c0) and (c2 < c1) and (c2 > 0.1)
rec("记忆", "Me4 偏好置信：正例升/反例降/钳制地板不翻转", ok,
    f"{c0:.2f}→{c1:.2f}→{c2:.2f}")
# 信念证据去重
sm.upsert_belief("深夜的代码更容易写通", _pv(refs=["e1"]))
r1 = sm.upsert_belief("深夜的代码更容易写通", _pv(refs=["e1"]))
r2 = sm.upsert_belief("深夜的代码更容易写通", _pv(refs=["e2"]))
ec = int(kg.nodes["信念: 深夜的代码更容易写通"].extra_attrs.get("evidence_count") or 0)
rec("记忆", "Me4b 信念证据累积且同证据去重", ec == 2,
    f"evidence_count={ec}（同引用 e1 不重复计数）")
# Me5 长期未激活重现：低激活旧事件仍能被情绪通道捞出（不依赖当前激活）
kg5 = mkkg()
emo(kg5, "难过", val=-0.6, act=1.0)
e1b = event(kg5, "把养了三年的鱼冲下了水槽", ts=_OLDER, act=0.05)
e2b = event(kg5, "外婆走后第一次回老屋", ts=_OLD, act=0.05)
link(kg5, e1b, "难过"); link(kg5, e2b, "难过")
res5 = emotion_cued_recall(kg5, {})
rec("记忆", "Me5 长期沉睡的旧事仍可被情绪重提（激活0.05在列）",
    res5 is not None and {p[0] for p in res5[2]} == {e1b, e2b}, str(res5))

# ══════════════ 情绪组 ══════════════
kg = mkkg()
emo(kg, "难过", val=-0.6, act=1.2)
eA = event(kg, "寄丢的相册", ts=_OLDER)
link(kg, eA, "难过")
r_hi = emotion_cued_recall(kg, {})
kg.nodes["难过"].activation = 0.1
r_low = emotion_cued_recall(kg, {})
rec("情绪", "Em1 强情绪(1.2)开启回忆通道", r_hi is not None)
rec("情绪", "Em2/Em3 平静(0.1)/消退后通道关闭", r_low is None)
# 相似情绪不同经历：两情绪节点同 valence，主导（激活高）者的经历被捞
kg = mkkg()
emo(kg, "难过", val=-0.6, act=0.9)
emo(kg, "失落", val=-0.55, act=0.5)
x1 = event(kg, "没赶上看外婆最后一面", ts=_OLDER); link(kg, x1, "难过")
x2 = event(kg, "毕业那天没等到的人", ts=_OLD); link(kg, x2, "失落")
r4 = emotion_cued_recall(kg, {})
rec("情绪", "Em4 相似效价情绪→按激活选主导，只捞其关联经历",
    r4 is not None and r4[0] == "难过"
    and {p[0] for p in r4[2]} == {x1}, str(r4))
# 不同情绪相同经历：一个事件引发两种情绪→只有主导情绪的通道捞它
kg.nodes["失落"].activation = 1.3
r5 = emotion_cued_recall(kg, {})
rec("情绪", "Em5 情绪翻转→主导情绪通道切换（事件归属跟随引发边）",
    r5 is not None and r5[0] == "失落" and {p[0] for p in r5[2]} == {x2},
    str(r5))

# ══════════════ 联想组 ══════════════
# As1 具体(事件)→抽象跨域
kg = mkkg()
sem(kg, "褪色"); sem(kg, "老照片"); sem(kg, "退潮")
link(kg, "老照片", "褪色", rel="相关")
link(kg, "退潮", "褪色", rel="相关")
c1 = _emerge_hypotheses({"kg": kg, "config": {}}, max_new=1)
rec("联想", "As1 共享语义锚→跨域假设诞生（具体事物对）",
    bool(c1) and set(kg.nodes[c1[0]].extra_attrs.get("pair") or [])
    == {"老照片", "退潮"}, str(c1))
# As2 情绪相似语义遥远：情绪锚对优先
kg = mkkg()
emo(kg, "孤独", val=-0.4, act=1.0)
sem(kg, "路由器"); sem(kg, "星空")
link(kg, "路由器", "孤独", rel="引发")
link(kg, "星空", "孤独", rel="引发")
sem(kg, "傅里叶"); sem(kg, "变换"); sem(kg, "频谱")
link(kg, "傅里叶", "频谱", rel="相关")
link(kg, "变换", "频谱", rel="相关")
c2 = _emerge_hypotheses({"kg": kg, "config": {}}, max_new=1)
h2 = kg.nodes[c2[0]] if c2 else None
rec("联想", "As2 情绪共鸣对（路由器×星空）压过纯技术对",
    h2 is not None and set(h2.extra_attrs.get("pair") or [])
    == {"路由器", "星空"}, str(c2))
rec("联想", "As2b 该假设被记档为 emotion_resonance",
    h2 is not None and h2.extra_attrs.get("anchor_kind")
    == "emotion_resonance")
# As3 无锚不建关系（强情绪也不行）
kg = mkkg()
emo(kg, "孤独", act=1.5)
sem(kg, "路由器"); sem(kg, "星图")
c3 = _emerge_hypotheses({"kg": kg, "config": {}}, max_new=2)
rec("联想", "As3 无共享锚点→高激活情绪不制造关系", c3 == [], str(c3))
# As4 无情绪普通联想仍工作
kg = mkkg()
emo(kg, "孤独", act=0.05)
sem(kg, "路由器"); sem(kg, "星图"); sem(kg, "网关")
link(kg, "路由器", "网关", rel="相关")
link(kg, "星图", "网关", rel="相关")
c4 = _emerge_hypotheses({"kg": kg, "config": {}}, max_new=1)
rec("联想", "As4 平静状态→普通语义联想正常",
    bool(c4) and kg.nodes[c4[0]].extra_attrs.get("source") == "co_structure")

# ══════════════ 自我认识组 ══════════════
cc = ccstub(mkkg(), life_events=["%s 13:00 我执行 sts2_run：杀戮尖塔 输" %
                                 time.strftime("%m-%d")])
fa = cc.derive_self_facts("你今天玩杀戮尖塔了吗")
rec("自我", "Se1 今天真实行动→known_true（不误伤真回忆）",
    any(f["category"] == "experience" and f["status"] == "known_true"
        for f in fa), str([f["status"] for f in fa]))
cc2 = ccstub(mkkg(), chat_rows=[{"user_input": "我昨天去了东京",
                                  "time": "2026-11-03T10:00:00"}])
fd = cc2.derive_self_facts("你昨天去了哪里")
rec("自我", "Se2 用户经历标 subject=user 不归自己",
    any(f["subject"] == "user" for f in fd)
    and not any(f["subject"] == "self" and f["status"] == "known_true"
                for f in fd))
# 单次反例不推翻长期偏好
kg = mkkg()
sm = SelfGraphManager(kg)
sm.upsert_preference("味噌拉面", _pv(conf=0.8))
sm.adjust_preference_confidence("味噌拉面", -0.15)
c_after_one = float(kg.nodes["偏好: 味噌拉面"].confidence)
rec("自我", "Se3 单次反例→置信下降但不推翻（仍在场）",
    c_after_one >= 0.6 and c_after_one < 0.8, f"{c_after_one:.2f}")
for _ in range(4):
    sm.adjust_preference_confidence("味噌拉面", -0.15)
c_after_many = float(kg.nodes["偏好: 味噌拉面"].confidence)
rec("自我", "Se4 多次独立反例→接近地板（认识可被磨掉）",
    c_after_many <= 0.3, f"{c_after_many:.2f}")

# ══════════════ 自然表达组 ══════════════
kg7 = mkkg()
kg7.add_node(Node(id="立场: 陪伴不等于一直说话", weight=0.5,
                  label="declarative-semantic", graph_space="self",
                  extra_attrs={"type": "belief"}))
kg7.nodes["立场: 陪伴不等于一直说话"].activation = 0.8
cc3 = ccstub(kg7, chat_rows=[])             # 最近没人说话（独处）
sil = cc3._stance_silence_prior() if hasattr(cc3, "_stance_silence_prior") else None
rec("表达", "Nx1 立场热时沉默先验存在（有想法可不说，≤0.1 弱项）",
    sil is not None and 0.0 < float(sil) <= 0.1,
    f"prior={sil}（0.12×激活0.8=0.096 封顶0.1）")
rec("表达", "Nx2 强情绪直接表达句不被判据拦截",
    gsh("我现在有点难过，想缓一缓。", [], [], 0.30, 3) == "")
out_passive = render_cognitive_state(mkkg(), ci=None, emotion_cued=None)
rec("表达", "Nx3 被动问答路径零诗意注入",
    "情绪递到眼前的旧事" not in out_passive)
kg = mkkg()
emo(kg, "想念", val=0.2, act=0.9)
link(kg, event(kg, "深夜翻到的语音条", ts=_OLDER), "想念")
res = emotion_cued_recall(kg, {})
out_active = render_cognitive_state(kg, ci=None, emotion_cued=res)
rec("表达", "Nx4 主动窗出现个人化旧事素材+主观注记",
    "深夜翻到的语音条" in out_active and "不能讲成" in out_active)

# ══════════════ 汇总 ══════════════
P = sum(1 for r in RESULTS if r[2])
print(f"\n=== 汇总: {P}/{len(RESULTS)} 通过 ===")
for g, n, v, d in RESULTS:
    if not v:
        print(f"FAIL {g}/{n} | {d}")
sys.exit(0 if P == len(RESULTS) else 1)
