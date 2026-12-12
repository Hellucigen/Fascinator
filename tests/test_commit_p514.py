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
_TOTAL_SEEDS = len(PS.STANCE_SEEDS) + len(PS.VOICE_SEEDS)
check("1a 首次播种创建 立场+音色 全部种子",
      len(out1.get("created") or []) == _TOTAL_SEEDS, str(out1))
check("1b 立场 id 全部在 created 中",
      all(s["id"] in (out1["created"]) for s in PS.STANCE_SEEDS))
check("1c 全部保留：问退路/亲近记忆均已播种（S2b 转正）",
      kg.get_node("立场: 问之前给退路") is not None
      and kg.get_node("立场: 亲近是记得来的") is not None)

n0 = kg.get_node("立场: 一次说一件事")
check("1d type=belief / source=designer_seed",
      n0.extra_attrs.get("type") == "belief"
      and n0.extra_attrs.get("source") == "designer_seed")
check("1e prior={ess:16, conf:0.85}（S2b）且 evidence 归零",
      n0.extra_attrs.get("prior", {}).get("ess") == 16.0
      and n0.extra_attrs.get("prior", {}).get("conf") == 0.85
      and n0.extra_attrs.get("evidence_pos") == 0
      and n0.extra_attrs.get("evidence_neg") == 0
      and n0.extra_attrs.get("evidence_count") == 0)
check("1f confidence=0.85（先验均值）",
      abs(float(n0.confidence) - 0.85) < 1e-9
      and abs(float(n0.extra_attrs.get("confidence")) - 0.85) < 1e-9)
check("1g Self→立场 边权=映射(0.85)=0.725", any(
    e.src == "Self" and e.dst == "立场: 一次说一件事"
    and abs(float(e.weight) - 0.725) < 1e-6 for e in kg.edges))

# 幂等：重复播种跳过且不触碰
_act_before = float(n0.activation)
_la_before = str(n0.last_access)
_edges_before = sum(1 for e in kg.edges if e.dst == "立场: 一次说一件事")
out2 = updater.ensure_seed_personality()
check("2a 二次播种全部 skipped", len(out2.get("created") or []) == 0
      and len(out2.get("skipped") or []) == _TOTAL_SEEDS)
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
check("5a 正向证据计算表（固定先验 0.7 基准）", all(
    abs(PS.stance_confidence(pos=n, prior={"ess": 16.0, "conf": 0.7})
        - e) < 0.001 for n, e in _pos_tbl))
check("5b 反向证据计算表（20 次反证 → 0.311 逼近失效线）", all(
    abs(PS.stance_confidence(neg=n, prior={"ess": 16.0, "conf": 0.7})
        - e) < 0.001 for n, e in _neg_tbl))
check("5e S2b 默认先验=0.85：零证据即 0.85",
      abs(PS.stance_confidence() - 0.85) < 1e-9)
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
check("7b 用户在线场景：表达组织减弱但保留（×0.7，S2b 不再归零）",
      ro_online["one_thing"] < ro_solo["one_thing"]
      and ro_online["one_thing"] >= 0.25)
check("7c 沉默先验封顶 ≤0.1 且独处>在线",
      ro_solo["silence_prior"] <= 0.1
      and ro_solo["silence_prior"] > ro_online["silence_prior"])
check("7e S2b 新作用点随激活点亮",
      ro_solo.get("soft_center") is True
      and ro_solo.get("remember_closeness") is True
      and ro_solo.get("low_pressure_inquiry") is True)
# 窗口从 2500 放宽到 6000：_express 前段注释/材料准备增长后旧窗口
# 划不到开关所在行，断言的是"在函数前部门控"而非精确字符偏移。
check("7d 材料开关在 _express 门控（读数本身不承担开关语义）",
      "stance_material_enabled" in
      cc_src.rsplit("def _express", 1)[1][:6000])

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
# 2026-11-15 生产 build_proactive_user 尾部接 epistemic_annotate（认识论
# 标注）。桩双开关全关 → 原样透传（fail-open 语义），不干扰本组断言。
host_build.cfg = {"epistemic_inject_enabled": False,
                  "epistemic_shadow_enabled": False}
host_build.epistemic_annotate = types.MethodType(
    CC.ContinuousCognition.epistemic_annotate, host_build)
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

# ══ 12. S2b 三新材料作用点 + 先验升档 ═══════════════════
# 情绪排除中心：带正文的高热情绪节点，soft_center=True 时中心让给内容节点
kg.add_node(Node(id="兴奋", weight=0.4, label="declarative-semantic",
                 graph_space="semantic",
                 extra_attrs={"type": "emotion", "text": "很兴奋想喊"}))
kg.nodes["兴奋"].activation = 1.8          # 比水豚更热
_sc = CC.render_cognitive_state(kg, ci=ci_fake, stance={
    "one_thing": 0.9, "soft_center": True})
_ns = [ln.strip()[2:12] for ln in _sc.splitlines()
       if ln.strip().startswith("- ") and "〔" in ln]
check("12a soft_center：情绪不作表达中心，水豚前置且兴奋仍在场",
      _ns[0].startswith("水豚") and any("兴奋" in x for x in _ns))

# 先验升档：evidence 空的 designer_seed 随先验上移；有证据后冻结
kg2 = KnowledgeGraph(); kg2.save = lambda *a, **k: None
u2 = SM.SelfMemoryUpdater(kg2, {})
u2.ensure_seed_personality()
sn = kg2.get_node("立场: 一次说一件事")
sn.confidence = 0.7; sn.extra_attrs["confidence"] = 0.7
sn.extra_attrs["prior"] = {"ess": 16.0, "conf": 0.7}
for e in kg2.edges:
    if e.src == "Self" and e.dst == "立场: 一次说一件事":
        e.weight = 0.65
u2.ensure_seed_personality()               # 无证据 → 升档到 0.85
check("12b 无证据 designer_seed 先验升档 0.7→0.85 + 边权→0.725",
      abs(float(sn.confidence) - 0.85) < 1e-9
      and any(e.src == "Self" and e.dst == "立场: 一次说一件事"
              and abs(float(e.weight) - 0.725) < 1e-6 for e in kg2.edges))
sn.extra_attrs["evidence_pos"] = 3         # 引入证据
sn.confidence = 0.66; sn.extra_attrs["confidence"] = 0.66
u2.ensure_seed_personality()
check("12c 有证据后升档路径永久关闭（经历优先于设计）",
      abs(float(sn.confidence) - 0.66) < 1e-9)

# 低压提问渲染：information_seeking CI + low_pressure_inquiry → 退路句
inq = Node(id="CI_inq", weight=0.5, label="intention", graph_space="self",
           extra_attrs={"type": "communication_intention", "status": "ready",
                        "reply_goal": "information_seeking",
                        "basis": ["水豚"], "activation": 0.9})
kg.add_node(inq)
_lp = CC.render_cognitive_state(kg, ci=ci_fake, stance={
    "one_thing": 0.9, "low_pressure_inquiry": True})
check("12d 低压提问：想问的冲动自带退路（唯一标记，非立场正文）",
      "他这次不接也没关系" in _lp)
_nlp = CC.render_cognitive_state(kg, ci=ci_fake, stance={
    "one_thing": 0.9, "low_pressure_inquiry": False})
check("12e 关闭时不注入低压句（可关）", "他这次不接也没关系" not in _nlp)

# ══ 13. P5.14 语气桥：先天性向节点（非记忆、非歌词）+ 范例入材料 ══════
vh = kg.get_node("语气: 平静温和")
check("13a 音色节点入库且 source=designer_seed/type=voice_predisposition",
      vh is not None and vh.extra_attrs.get("source") == "designer_seed"
      and vh.extra_attrs.get("type") == "voice_predisposition")
check("13b 音色节点与真实历史分离：evidence_count=0 + exemplars 非空",
      vh.extra_attrs.get("evidence_count") == 0
      and len(vh.extra_attrs.get("exemplars") or []) >= 2)
check("13c 四粒音色种子全部播种",
      all(kg.get_node(i) is not None for i in (
          "语气: 平静温和", "语气: 留白与迟疑",
          "语气: 轻应和不催促", "语气: 亲近但有分寸")))
check("13d 范例是有身体的节奏短句（5~18字，非可复读的纯填充语）",
      all(5 <= len(x) <= 18 for x in vh.extra_attrs["exemplars"]))
check("13e Self→音色 具有 边权=f(0.85)=0.725", any(
    e.src == "Self" and e.dst == "语气: 平静温和"
    and abs(float(e.weight) - 0.725) < 1e-6 for e in kg.edges))

# _voice_readout 取热音色的范例
vh.activation = 0.9
kg.get_node("语气: 留白与迟疑").activation = 0.8
host._voice_readout = types.MethodType(
    CC.ContinuousCognition._voice_readout, host)
_vl = host._voice_readout()
_pool = set(vh.extra_attrs["exemplars"]) | set(
    kg.get_node("语气: 留白与迟疑").extra_attrs["exemplars"])
check("13f 热音色→读出范例（≤4 轮换子集、均出自音色池、无重复）",
      0 < len(_vl) <= 4
      and all(x in _pool for x in _vl)
      and len({"".join(x.split()) for x in _vl}) == len(_vl))
check("13k 轮换稳定：同分钟内两次读出一致（无抖动）",
      host._voice_readout() == _vl)
kg.get_node("语气: 平静温和").activation = 0.1
kg.get_node("语气: 留白与迟疑").activation = 0.1
kg.get_node("语气: 轻应和不催促").activation = 0.1
kg.get_node("语气: 亲近但有分寸").activation = 0.1
check("13g 冷音色→读出不注入（零旁路）", host._voice_readout() == [])

# 渲染入材料：有 voice_lines 出现该段、无则不出现
_m = CC.render_cognitive_state(kg, ci=ci_fake, stance={
    "one_thing": 0.9}, voice_lines=["……也挺好的。", "不急，慢慢来。"])
check("13h 范例注入'她说话的样子'段", "她说话的样子" in _m
      and "……也挺好的。" in _m)
_m0 = CC.render_cognitive_state(kg, ci=ci_fake, stance={"one_thing": 0.9})
check("13i 不传范例则该段不出现（可关）", "她说话的样子" not in _m0)
check("13j 开关 voice_bridge_enabled 在 _express 门控",
      "voice_bridge_enabled" in cc_src
      and "voice_bridge_enabled" in
      cc_src.rsplit("def _express", 1)[1][:3500])

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
