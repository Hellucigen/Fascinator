# test_commit_p514b.py — P5.14 补充修订：情绪驱动的联想与诗性表达
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p514b.py
import os
import sys
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node, Edge
from continuous_cognition import emotion_cued_recall, render_cognitive_state
from continuous_cognition import _grounding_sentence_hit as gsh
from activities import _emerge_hypotheses

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:150]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


_TD = time.strftime("%Y-%m-%d")
_OLD = "2026-09-12 21:04:00"


def _mkkg():
    kg = KnowledgeGraph()
    kg.save = lambda *a, **k: None
    return kg


def _sem(kg, nid, act=0.5):
    kg.add_node(Node(id=nid, weight=0.4, label="declarative-semantic",
                     graph_space="semantic", extra_attrs={}))
    kg.nodes[nid].activation = act


def _emo(kg, nid, val=0.0, act=0.0):
    kg.add_node(Node(id=nid, weight=0.3, label="declarative-semantic",
                     graph_space="cognitive",
                     extra_attrs={"type": "emotion", "valence": val}))
    kg.nodes[nid].activation = act


def _event(kg, txt, ts=_OLD, act=0.4):
    nid = "事件: " + txt[:30]
    kg.add_node(Node(id=nid, weight=0.4, label="declarative-episodic",
                     graph_space="episodic",
                     extra_attrs={"event_timestamp": ts}))
    kg.nodes[nid].activation = act
    return nid


def _link(kg, a, b, rel="引发", w=0.7):
    kg.add_edge(Edge(src=a, dst=b, relation=rel, weight=w))


# ══ 验收① 情绪影响相关记忆检索 ══
kg = _mkkg()
_emo(kg, "难过", val=-0.6, act=1.0)
_emo(kg, "开心", val=0.6, act=0.4)
e1 = _event(kg, "那次把养了三年的鱼冲下了水槽")
e2 = _event(kg, "外婆走后第一次回老屋")
e3 = _event(kg, "和用户打通了那个模组")
_today = _event(kg, "今天中午的小摩擦", ts=_TD + " 12:00:00")
_link(kg, e1, "难过"); _link(kg, e2, "难过")
_link(kg, e3, "开心"); _link(kg, _today, "难过")
res = emotion_cued_recall(kg, {})
check("R1 主导情绪=难过时，检索沿引发边回捞其真实旧事（开心段被排除）",
      res is not None and res[0] == "难过"
      and {p[0] for p in res[2]} == {e1, e2}, str(res))
check("R1b 今天的事件不进'旧事'通道（近端由事实记录在场）",
      res and all(p[0] != _today for p in res[2]))
# 检索无副作用：不写激活/不建边
_a0 = kg.nodes["难过"].activation
_n0 = (len(kg.nodes), len(kg.edges))
emotion_cued_recall(kg, {})
check("R1c 只读派生：零副作用（激活/节点/边计数不变）",
      kg.nodes["难过"].activation == _a0
      and (len(kg.nodes), len(kg.edges)) == _n0)

# ══ 验收② 情绪共鸣参与跨域联想（M1）══
kg = _mkkg()
kg.add_node(Node(id="Self", weight=1.0, label="self", graph_space="self",
                 extra_attrs={}))
_emo(kg, "难过", val=-0.6, act=1.0)
_sem(kg, "老屋"); _sem(kg, "海边")            # 共鸣对（共享热情绪）
_link(kg, "老屋", "难过", rel="引发")
_link(kg, "海边", "难过", rel="引发")
_sem(kg, "褪色"); _sem(kg, "旧照片"); _sem(kg, "退潮")
_link(kg, "旧照片", "褪色", rel="相关")        # 结构对（共享语义邻居）
_link(kg, "退潮", "褪色", rel="相关")
c = _emerge_hypotheses({"kg": kg, "config": {}}, max_new=1)
hyp = kg.nodes.get(c[0]) if c else None
check("R2 共鸣优先：共享'正被感受的情绪'的对胜出（结构对同池竞争）",
      hyp is not None and set(hyp.extra_attrs.get("pair") or [])
      == {"老屋", "海边"}, str(c))
check("R2b 假设记档 anchor_kind=emotion_resonance + source",
      hyp and hyp.extra_attrs.get("anchor_kind") == "emotion_resonance"
      and hyp.extra_attrs.get("source") == "emotion_resonance")
check("R2c 共鸣假设文本如实说'感觉层面的联系'",
      hyp and "正感受着" in hyp.extra_attrs.get("text", "")
      or hyp and "心情" in hyp.extra_attrs.get("text", ""))
# 开关关 → 行为退回纯结构
kg2 = _mkkg()
kg2.add_node(Node(id="Self", weight=1.0, label="self",
                  graph_space="self", extra_attrs={}))
_emo(kg2, "难过", act=1.0)
_sem(kg2, "老屋"); _sem(kg2, "海边"); _sem(kg2, "褪色")
_link(kg2, "老屋", "难过", rel="引发")
_link(kg2, "海边", "难过", rel="引发")
_link(kg2, "老屋", "褪色", rel="相关")
_link(kg2, "海边", "褪色", rel="相关")
c2 = _emerge_hypotheses({"kg": kg2,
                         "config": {"emotion_association_enabled": False}},
                        max_new=1)
h2 = kg2.nodes.get(c2[0]) if c2 else None
check("R2d 开关关→anchor_kind 不为 emotion_resonance（行为与改动前一致）",
      h2 is not None and h2.extra_attrs.get("anchor_kind") !=
      "emotion_resonance")

# ══ 验收③ 结构相似仍然有效（无热情绪时）══
kg3 = _mkkg()
kg3.add_node(Node(id="Self", weight=1.0, label="self", graph_space="self",
                  extra_attrs={}))
_emo(kg3, "难过", act=0.05)              # 情绪在场但没被感受
_sem(kg3, "老屋"); _sem(kg3, "海边"); _sem(kg3, "褪色")
_link(kg3, "老屋", "难过", rel="引发")
_link(kg3, "海边", "难过", rel="引发")
c3 = _emerge_hypotheses({"kg": kg3, "config": {}}, max_new=1)
h3 = kg3.nodes.get(c3[0]) if c3 else None
check("R3 无热情绪→共享锚点对仍生成假设（结构通路不回退）",
      h3 is not None and h3.extra_attrs.get("source") == "co_structure")

# ══ 验收④ 无关情绪不强行产生联想 ══
kg4 = _mkkg()
kg4.add_node(Node(id="Self", weight=1.0, label="self", graph_space="self",
                  extra_attrs={}))
_emo(kg4, "难过", act=1.5)               # 情绪很热
_sem(kg4, "路由器"); _sem(kg4, "星图")    # 无任何共同邻居/引发边
c4 = _emerge_hypotheses({"kg": kg4, "config": {}}, max_new=2)
check("R4 情绪只改选择连接依据：两个无关概念不因热情绪配对",
      c4 == [], str(c4))

# ══ 验收⑤ 强情绪仍能直接表达（新机制不封口）══
check("R5 直接情绪句不被判据误伤（'我现在有点难过'无对象声明→放行）",
      gsh("我现在有点难过，想缓一缓。", [], [], 0.30, 3) == "",
      repr(gsh("我现在有点难过，想缓一缓。", [], [], 0.30, 3)))

# ══ 验收⑥ 联想允许不输出：机制只供素材，不碰表达闸 ══
kg5 = _mkkg()
_emo(kg5, "难过", act=1.0)
_link(kg5, _event(kg5, "寄丢的相册"), "难过")
n_ci = sum(1 for n in kg5.nodes.values()
           if str(n.id).startswith("CI_"))
res5 = emotion_cued_recall(kg5, {})
out5 = render_cognitive_state(kg5, ci=None, emotion_cued=res5)
check("R6a render 只产素材块，不创建任何表达/CI 对象",
      sum(1 for n in kg5.nodes.values()
          if str(n.id).startswith("CI_")) == n_ci)
check("R6b 素材块自带'事实/类比/主观'三分注记",
      "情绪递到眼前的旧事" in out5 and "不能讲成" in out5
      and "可以当成心情或类比来说" in out5)

# ══ 验收⑦ 普通对话不过度诗意化 ══
kg6 = _mkkg()
_emo(kg6, "难过", act=0.1)               # 没有过线情绪
_emo(kg6, "开心", act=0.0)
check("R7a 无过线主导情绪→检索返回 None（通道整体关闭）",
      emotion_cued_recall(kg6, {}) is None)
out6 = render_cognitive_state(kg6, ci=None, emotion_cued=None)
check("R7b 无素材→render 不出现诗意段（不硬加）",
      "情绪递到眼前的旧事" not in out6)
check("R7c 开关 emotion_cued_recall_enabled=False→彻底旁路",
      emotion_cued_recall(kg, {"emotion_cued_recall_enabled": False})
      is None)

# ══ 附加：E 主题情绪 vs 背景心境分源读出 ══
kg7 = _mkkg()
_emo(kg7, "想念", val=0.2, act=0.9)
_link(kg7, _event(kg7, "深夜翻到的语音条"), "想念")
res7 = emotion_cued_recall(kg7, {})
out7 = render_cognitive_state(kg7, ci=None, istate=None,
                              emotion_cued=res7)
check("R8 主题情绪（integral）单独成行；无 istate 时心境行不谎报",
      "此刻正感受着的：想念" in out7)

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
