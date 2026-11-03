# test_commit_p514.py — P5.14 S1/S2 回归：初始人格立场播种与传导
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p514.py
import os
import sys
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node
import continuous_cognition as CC
import self_model as SM
import personality_seed as PS

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:150]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


# ══ S1：种子播种 ═══════════════════════════════════════════
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
updater = SM.SelfMemoryUpdater(kg, {})

out1 = updater.ensure_seed_personality()
check("1a 首次播种创建 4 个立场", len(out1.get("created") or []) == 4,
      str(out1))
check("1b 四个种子 id 完整", sorted(out1["created"]) == sorted(
    s["id"] for s in PS.STANCE_SEEDS))
check("1c 暂缓种子不存在（问退路/亲近记忆）",
      kg.get_node("立场: 问之前给退路") is None
      and kg.get_node("立场: 亲近是记得来的") is None)

n0 = kg.get_node("立场: 一次说一件事")
check("1d type=belief / source=designer_seed",
      n0.extra_attrs.get("type") == "belief"
      and n0.extra_attrs.get("source") == "designer_seed")
check("1e prior={ess:16, conf:0.7} 且 evidence 归零",
      n0.extra_attrs.get("prior", {}).get("ess") == 16.0
      and n0.extra_attrs.get("prior", {}).get("conf") == 0.7
      and n0.extra_attrs.get("evidence_pos") == 0
      and n0.extra_attrs.get("evidence_neg") == 0
      and n0.extra_attrs.get("evidence_count") == 0)
check("1f confidence=0.7（先验均值）",
      abs(float(n0.confidence) - 0.7) < 1e-9
      and abs(float(n0.extra_attrs.get("confidence")) - 0.7) < 1e-9)
check("1g Self→立场 边权=映射(0.7)=0.65", any(
    e.src == "Self" and e.dst == "立场: 一次说一件事"
    and abs(float(e.weight) - 0.65) < 1e-6 for e in kg.edges))

# 幂等：重复播种跳过且不触碰
_act_before = float(n0.activation)
_la_before = str(n0.last_access)
_edges_before = sum(1 for e in kg.edges if e.dst == "立场: 一次说一件事")
out2 = updater.ensure_seed_personality()
check("2a 二次播种全部 skipped", len(out2.get("created") or []) == 0
      and len(out2.get("skipped") or []) == 4)
check("2b 二次播种不触碰节点（activation/last_access 不变）",
      abs(float(n0.activation) - _act_before) < 1e-12
      and str(n0.last_access) == _la_before)
check("2c 不重复建边", sum(1 for e in kg.edges
                           if e.dst == "立场: 一次说一件事")
      == _edges_before)

# 重启模拟：全新 updater 实例、同图 → 不覆盖演化值
n0.extra_attrs["evidence_pos"] = 2          # 模拟已演化（S3 前不会发生，仅测幂等）
n0.confidence = 0.5
n0.extra_attrs["confidence"] = 0.5
updater_fresh = SM.SelfMemoryUpdater(kg, {})
out3 = updater_fresh.ensure_seed_personality()
check("3a 重启后不覆盖演化值",
      len(out3.get("created") or []) == 0
      and abs(float(n0.confidence) - 0.5) < 1e-9)
# 还原
n0.confidence = 0.7
n0.extra_attrs["confidence"] = 0.7
n0.extra_attrs["evidence_pos"] = 0

# ══ S1：prior/confidence/activation 分离 ══════════════════
n0.activation = 1.3                          # 激活独立可变
check("4a activation 与 confidence 分离",
      abs(float(n0.activation) - 1.3) < 1e-9
      and abs(float(n0.confidence) - 0.7) < 1e-9)
check("4b designer_seed 入 VALID_SOURCES",
      "designer_seed" in SM.VALID_SOURCES)

# ══ S1：ESS=16 公式与边权映射（纯函数）═══════════════════
_pos_tbl = [(0, 0.7), (1, 0.7176), (3, 0.7474), (5, 0.7714),
            (10, 0.8154), (20, 0.8675)]
_neg_tbl = [(1, 0.6588), (3, 0.5895), (5, 0.5333), (10, 0.4308),
            (20, 0.3111)]
check("5a 正向证据计算表", all(
    abs(PS.stance_confidence(pos=n) - e) < 0.001 for n, e in _pos_tbl))
check("5b 反向证据计算表（20 次反证 → 0.311 逼近失效线）", all(
    abs(PS.stance_confidence(neg=n) - e) < 0.001 for n, e in _neg_tbl))
check("5c 失效线语义：conf<0.3 边权地板",
      PS.stance_edge_weight(0.29) == 0.3
      and PS.stance_edge_weight(0.31) > 0.3)
check("5d 边权映射单调有界",
      PS.stance_edge_weight(0.3) <= PS.stance_edge_weight(0.5)
      <= PS.stance_edge_weight(0.9) <= 0.8)

# ══ S3 冻结：学习入口未接通 ═══════════════════════════════
cc_src = open(os.path.join(_r, "FAS-Cognitive", "continuous_cognition.py"),
              encoding="utf-8").read()
app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
sm_src = open(os.path.join(_r, "FAS-Cognitive", "self_model.py"),
              encoding="utf-8").read()
check("6a 无 apply_stance_evidence（学习入口未建）",
      "apply_stance_evidence" not in cc_src
      and "apply_stance_evidence" not in app_src)
check("6b process_turn 不调用 stance_confidence（无自动学习链）",
      "stance_confidence" not in cc_src and "stance_confidence" not in app_src
      and sm_src.count("stance_confidence") == sm_src.count(
          "def ensure_seed_personality") * 0
      or "stance_confidence(" not in sm_src.split("class SelfMemoryUpdater")[1])

# ══ S2：立场读数与材料组织 ════════════════════════════════
host = types.SimpleNamespace(kg=kg, config={
    "stance_material_enabled": True, "stance_silence_enabled": True})
host._STANCE_IDS = CC.ContinuousCognition._STANCE_IDS
host._stance_readout = types.MethodType(
    CC.ContinuousCognition._stance_readout, host)
host._stance_silence_prior = types.MethodType(
    CC.ContinuousCognition._stance_silence_prior, host)

# 立场激活场景：把 4 个立场点亮（模拟扩散后的热态）
for sid in host._STANCE_IDS:
    kg.nodes[sid].activation = 0.6

ro_solo = host._stance_readout("空闲随想")
ro_online = host._stance_readout("闲聊延续")
check("7a 独处场景：一次一件事读数全额", ro_solo["one_thing"] >= 0.55)
check("7b 用户在线场景：表达组织类立场减弱（×0.4）",
      ro_online["one_thing"] < ro_solo["one_thing"] * 0.55)
check("7c 沉默先验封顶 ≤0.1 且独处>在线",
      ro_solo["silence_prior"] <= 0.1
      and ro_solo["silence_prior"] >= ro_online["silence_prior"])
check("7d 材料开关在 _express 门控（读数本身不承担开关语义）",
      "stance_material_enabled" in
      cc_src.rsplit("def _express", 1)[1][:2500])

# 材料组织：render_cognitive_state 立场热 vs 冷
kg.add_node(Node(id="水豚", weight=0.5, label="declarative-semantic",
                 graph_space="semantic",
                 extra_attrs={"text": "卡皮巴拉就是水豚"}))
kg.nodes["水豚"].activation = 0.9          # 激活是节点属性（扩散语义），
kg.add_node(Node(id="能力_自我反思", weight=0.5,   # extra_attrs 不承载它
                 label="declarative-semantic", graph_space="self",
                 extra_attrs={"text": "反思能力"}))
kg.nodes["能力_自我反思"].activation = 1.5   # 自我指涉节点更热（反刍形态）

ci_fake = Node(id="CI_p514t", weight=0.5, label="intention",
               graph_space="self",
               extra_attrs={"type": "communication_intention",
                            "kind": "communication", "status": "ready",
                            "basis": ["能力_自我反思"],
                            "activation": 0.9})
kg.add_node(ci_fake)

# 冷立场（one_thing<0.3）：激活降序原样
for sid in host._STANCE_IDS:
    kg.nodes[sid].activation = 0.1
_cold = CC.render_cognitive_state(kg, ci=ci_fake, stance={
    "one_thing": 0.0, "observe_first": False})
_hot_state = CC.render_cognitive_state(kg, ci=ci_fake, stance={
    "one_thing": 0.9, "observe_first": True})

def _node_lines(text):
    out = []
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("- ") and "〔" in s:
            out.append(s[2:18])
    return out

_cold_o, _hot_o = _node_lines(_cold), _node_lines(_hot_state)
check("8a 热立场：表达中心（水豚）前置、自我指涉靠后",
      _hot_o[0].startswith("水豚")
      and _hot_o[-1].startswith("能力_自我反思"))
check("8b 冷立场：激活降序（能力_ 反刍形态原样）",
      _cold_o[0].startswith("能力_自我反思"))
check("8c 无节点增删（两种状态节点集合一致）",
      set(_cold_o) == set(_hot_o)
      and any(x.startswith("水豚") for x in _hot_o)
      and any(x.startswith("能力_自我反思") for x in _hot_o))
check("8d 冷立场顺序与热立场顺序不同（机制实际生效）",
      _cold_o != _hot_o)
check("8e 同分稳定：两次热渲染逐字一致",
      CC.render_cognitive_state(kg, ci=ci_fake, stance={
          "one_thing": 0.9, "observe_first": True})
      == _hot_state)

# 情绪节点不被阻断：情绪节点在材料中照常出现
kg.add_node(Node(id="无聊", weight=0.4, label="declarative-semantic",
                 graph_space="semantic", extra_attrs={"type": "emotion"}))
kg.nodes["无聊"].activation = 1.2
_em = CC.render_cognitive_state(kg, ci=ci_fake, stance={
    "one_thing": 0.9, "observe_first": True})
check("9a 情绪节点（act>1.0）不被立场阻断、照常入材料",
      "- 无聊" in _em)

# 立场快照
host_build = types.SimpleNamespace(kg=kg, config={})
host_build._GOAL_NAT = CC.ContinuousCognition._GOAL_NAT
host_build._stance_readout = host._stance_readout
host_build._STANCE_IDS = host._STANCE_IDS
_user_txt = build_user = CC.ContinuousCognition.build_proactive_user(
    host_build, ci_fake, "【我此刻心里有什么】\n- 水豚 激活0.9",
    raw_dialog=None, scene=("空闲随想", "随想定调"))
check("10a build_proactive_user 写入立场快照",
      isinstance(ci_fake.extra_attrs.get("stance_snapshot"), dict)
      and "one_thing" in ci_fake.extra_attrs["stance_snapshot"])
check("10b scene 透传一致（不重复判定）",
      ci_fake.extra_attrs.get("scene") == "空闲随想")

# ══ S2：沉默先验（独立开关 + 豁免）═══════════════════════
class _FakeChatLog:
    def __init__(self, online):
        import datetime as _dt
        self.e = {"time": _dt.datetime.now().isoformat()} if online else \
            {"time": "2020-01-01T00:00:00"}
    def recent(self, n=1):
        return [self.e]

host2 = types.SimpleNamespace(kg=kg, config={
    "stance_silence_enabled": True, "stance_material_enabled": True})
host2._STANCE_IDS = host._STANCE_IDS
host2._stance_readout = types.MethodType(
    CC.ContinuousCognition._stance_readout, host2)
host2._stance_silence_prior = types.MethodType(
    CC.ContinuousCognition._stance_silence_prior, host2)

for sid in host2._STANCE_IDS:
    kg.nodes[sid].activation = 0.6
host2.chat_log = _FakeChatLog(online=False)
_p_solo = host2._stance_silence_prior()
host2.chat_log = _FakeChatLog(online=True)
_p_online = host2._stance_silence_prior()
check("11a 沉默先验：独处 > 用户在线", _p_solo > _p_online)
check("11b 沉默先验封顶 ≤0.1", 0 <= _p_solo <= 0.1 and 0 <= _p_online <= 0.1)
check("11c 沉默先验独立于 note_outcome（不读负反馈状态）",
      "note_outcome" not in CC.ContinuousCognition._stance_silence_prior
      .__code__.co_names)
_v2_term = cc_src.split('supp += _ssil')[0][-400:] if 'supp += _ssil' \
    in cc_src else ''
check("11d v2 接线：独立项名 + commitment/inquiry 豁免 + 开关",
      "why.append(\"stance_silence\")" in cc_src
      and "stance_silence_enabled" in _v2_term
      and "not inquiry" in _v2_term
      and "commitment" in _v2_term)
check("11e 材料开关独立存在于 _express（与沉默开关互不依赖）",
      "stance_material_enabled" in cc_src
      and cc_src.count("stance_material_enabled") >= 1
      and "stance_silence_enabled" in cc_src)

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
