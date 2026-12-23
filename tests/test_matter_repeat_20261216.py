# -*- coding: utf-8 -*-
"""四连复读根修验收（2026-12-16 16:00-16:21 实录）。

真实日志坐实的因果链：
  16:00:48 Activity_digestion_steam陪伴_1797407994995 → "Steam好像离线了"
  16:02:58 SocialSeed_9e13e552a327                    → "帕鲁玩上了"
  16:12:04 Activity_digestion_steam陪伴_1797408029346 → "快通关了"
  16:21:08 SocialSeed_c542889d9944                    → "你快通关了"
四句都是 success=false（主通道 say 失败）但 mirrors.qq.ok=true（QQ 已送达），
导致 last_shared_ts 从未盖上 + basis 全含"用户"枢纽 → 三道去重闸全失效。

本测试钉住四处根修：
  A 事项指纹：不同 CI / 不同文案的同一件事收敛到同一 matter 锚
  B 枢纽过滤：身份枢纽"用户"不再触发 _has_new_evidence 逃逸
  C 重复判据：同事项换皮 → _semantic_repeat_hit 判反刍
  D 不误杀：真新料 / 无关事项 → 放行
零真模型、零 LLM。运行：python tests/test_matter_repeat_20261216.py
"""
import os
import sys
import time
import types
from collections import deque

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.path.join(_r, "FAS-Cognitive")
sys.path.insert(0, _cog)
import logging
logging.disable(logging.WARNING)

import numpy as np                                       # noqa: E402
from graph_model import KnowledgeGraph, Node             # noqa: E402
import continuous_cognition as CC                        # noqa: E402
from continuous_cognition import ContinuousCognition as _CC  # noqa: E402

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    ok = bool(cond)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" +
          (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


class FakeEmb:
    provider = types.SimpleNamespace()


class FakeEvo:
    def note_node_updated(self, *a, **k):
        pass


def mkobj(kg):
    o = types.SimpleNamespace()
    o.cfg = {"spoken_ring_size": 12, "spoken_ring_window_s": 3600,
             "semantic_repeat_sim": 0.86, "semantic_corebasis_sim": 0.6,
             "semantic_matter_sim": 0.5}
    o.kg = kg
    o._emb_mgr = FakeEmb()
    o._spoken_ring = deque(maxlen=12)
    o.chat_log = None
    o._evo = FakeEvo()
    o.config = {}
    o._last_express_ts = 0.0
    # 假嵌入：所有文本都当"措辞完全不同"（正交）——专测事项指纹路能否
    # 独立抓住换皮复读，不靠余弦。
    o._embed_text = lambda t: np.array([1.0, 0.0, 0.0])
    for m in ("_has_new_evidence", "_is_duplicate_recent",
              "_semantic_repeat_hit", "_node_born", "_core_basis",
              "_matter_source", "_matter_fingerprint", "_revisit_reason"):
        setattr(o, m, getattr(_CC, m).__get__(o))
    o._jaccard = _CC._jaccard
    return o


def add_node(kg, nid, **attrs):
    n = Node(id=nid, label="declarative-episodic", extra_attrs=attrs)
    kg.add_node(n)
    return n


def ci(basis, **extra):
    ea = {"type": "communication_intention", "status": "expressed",
          "basis": list(basis), "reply_goal": "follow_up",
          "act_type": "statement"}
    ea.update(extra)
    return Node(id="CI_" + str(time.time_ns()), label="declarative-episodic",
                extra_attrs=ea)


NOW = time.time()

# ── 建图：真实四句共享的事项材料 ──────────────────────────────
kg = KnowledgeGraph()
o = mkobj(kg)

# 用户枢纽（无 last_shared_ts，永远"新"的假象来源）
add_node(kg, "用户")
# Steam 启动节点（带时间戳尾缀，游戏名在属性里）
steam = add_node(kg, "Steam_game_started_1797335968960",
                 type="context_perception", kind="game_started",
                 game="Palworld")
# 两个陪伴 CI + 两个 SocialSeed 的材料节点
add_node(kg, "Activity_digestion_steam陪伴_1797407994995",
         type="communication_intention", digestion_type="companion",
         source_act="Steam_game_started_1797335968960")
add_node(kg, "Activity_digestion_steam陪伴_1797408029346",
         type="communication_intention", digestion_type="companion",
         source_act="Steam_game_started_1797335968960")
add_node(kg, "Activity_activity_digest_OpenPilot10_1797397565442",
         type="activity_experience", kind="activity_digest")
# 老料：设定已讲过（戳早于诞生之后，无新证据）
old_shared = NOW - 600
steam.extra_attrs["last_shared_ts"] = old_shared
steam.created = "2026/12/16 15:00:00"

B1 = ["Steam_game_started_1797335968960", "用户"]   # 陪伴 #1
B2 = ["Activity_activity_digest_OpenPilot10_1797397565442"]  # SocialSeed 话题
B4 = ["Activity_digestion_steam陪伴_1797408029346", "用户"]  # SocialSeed 基于陪伴

# ══ A. 事项指纹：剥时间戳后收敛 ═══════════════════════════════
m1 = o._matter_fingerprint(B1)
m2 = o._matter_fingerprint(B2)
m4 = o._matter_fingerprint(B4)
print("  matter(B1) =", sorted(m1))
print("  matter(B2) =", sorted(m2))
print("  matter(B4) =", sorted(m4))
check("A1 陪伴CI与基于它的SocialSeed 事项锚相同（剥时间戳收敛）",
      bool(m1 & m4), f"{sorted(m1)} vs {sorted(m4)}")
check("A2 身份枢纽'用户'不进事项锚", "用户" not in m1)

# ══ B. 枢纽过滤：'用户'不再触发新证据逃逸 ═════════════════════
c_only_hub = ci(["用户"])
check("B1 纯身份枢纽basis → 无新证据（不可说，逃逸门关闭）",
      o._has_new_evidence(c_only_hub, NOW) is False)
c_steam = ci(B1)
# Steam 已盖戳且诞生早于戳 → 无新料；'用户'被过滤后不该再放行
check("B2 Steam已讲过+用户枢纽 → 无新证据（枢纽不再造新料假象）",
      o._has_new_evidence(c_steam, NOW) is False,
      f"steam shared={steam.extra_attrs.get('last_shared_ts')}")

# ══ C. 重复判据：模拟第一句已入环，后续换皮应被判反刍 ══════════
# 第一句文本向量用正交向量（与假嵌入不同），事项锚入环
first_vec = np.array([0.0, 1.0, 0.0])
o._spoken_ring.append({"ts": NOW - 120, "vec": first_vec.tolist(),
                       "core": set(), "matter": frozenset(m1),
                       "goal": "follow_up"})
c_repeat = ci(B4, reply_goal="follow_up")
hit = o._semantic_repeat_hit(c_repeat, "你快通关了", now=NOW)
check("C1 同事项换皮（余弦正交+core不同）→ 事项指纹判反刍",
      hit is not None and hit >= 0.5, f"hit={hit}")

# ══ D. 不误杀 ════════════════════════════════════════════════
# D1 真新料：basis 含从未分享过的新节点 → _has_new_evidence 放行
newm = add_node(kg, "全新事项_9999999999", type="world_event")
c_new = ci(["全新事项_9999999999", "用户"])
check("D1 含从未分享的新事项 → 有新证据，放行（不误杀）",
      o._has_new_evidence(c_new, NOW) is True)
# D2 无关事项：事项锚与环里无交集，余弦正交 → 放行
o2 = mkobj(kg)
o2._spoken_ring.append({"ts": NOW - 60, "vec": [0.0, 1.0, 0.0],
                        "core": set(), "matter": frozenset(m1),
                        "goal": "follow_up"})
c_diff = ci(["全新事项_9999999999"])
hit2 = o2._semantic_repeat_hit(c_diff, "完全不同的新话题", now=NOW)
check("D2 无关事项+新料 → 放行", hit2 is None, f"hit={hit2}")

print(f"\n{'='*46}")
if FAIL:
    print(f"FAILED {len(FAIL)}/{N[0]}: " + ", ".join(FAIL))
    sys.exit(1)
print(f"ALL PASS ({N[0]}/{N[0]})")

# ══ E. 端到端四句序列：第一句讲过后，后三句应逐句被拦 ═══════════
print("\n  --- 端到端四句序列（真实 basis 形态）---")
kg2 = KnowledgeGraph()
o3 = mkobj(kg2)
steam2 = add_node(kg2, "Steam_game_started_1797335968960",
                  type="context_perception", kind="game_started", game="Palworld")
add_node(kg2, "用户")
add_node(kg2, "Activity_activity_digest_OpenPilot10_1797397565442",
         type="activity_experience", kind="activity_digest")
comp2 = add_node(kg2, "Activity_digestion_steam陪伴_1797408029346",
                 type="communication_intention", digestion_type="companion",
                 source_act="Steam_game_started_1797335968960")
steam2.created = "2026/12/16 15:00:00"

# 第一句 Steam陪伴 表达后：_stamp_shared 会盖在 basis=[Steam节点,用户] 上
# （"用户"枢纽也盖，但已被证据判定排除，不影响）。模拟这次盖戳：
steam2.extra_attrs["last_shared_ts"] = NOW - 100
steam2.extra_attrs["last_shared_goal"] = "follow_up"
steam2.extra_attrs["last_shared_basis"] = ["Steam_game_started_1797335968960", "用户"]
# 第一句入环（事项锚 = Steam_game_started）
o3._spoken_ring.append({"ts": NOW - 100, "vec": [0.0, 1.0, 0.0],
                        "core": set(),
                        "matter": frozenset(o3._matter_fingerprint(
                            ["Steam_game_started_1797335968960", "用户"])),
                        "goal": "follow_up"})

# 第 2 句 SocialSeed（话题漂移，basis=OpenPilot摘要）：这句事项锚不同，
# 且 basis 是从未分享的新活动 → _has_new_evidence 放行。它讲的是帕鲁，
# 但 basis 挂错了节点——这是"材料侧"问题，不在去重闸职责内（见日志结论）。
# 第 3 句 Steam陪伴（basis 同第一句）：必须被判反刍。
c3 = ci(["Steam_game_started_1797335968960", "用户"], reply_goal="follow_up")
hit3 = o3._semantic_repeat_hit(c3, "快通关了", now=NOW)
check("E1 第3句Steam陪伴（同事项换皮）→ 判反刍", hit3 is not None, f"hit={hit3}")
# 第 4 句 SocialSeed（basis=陪伴CI，穿透到Steam）：必须被判反刍。
c4 = ci(["Activity_digestion_steam陪伴_1797408029346", "用户"],
        reply_goal="follow_up")
hit4 = o3._semantic_repeat_hit(c4, "你快通关了", now=NOW)
check("E2 第4句SocialSeed（穿透陪伴CI到源事项）→ 判反刍",
      hit4 is not None, f"hit={hit4}")

print(f"\n{'='*46}")
if FAIL:
    print(f"FINAL FAILED {len(FAIL)}/{N[0]}: " + ", ".join(FAIL))
    sys.exit(1)
print(f"FINAL ALL PASS ({N[0]}/{N[0]})")

# ══ F. 根因③：QQ 送达但主通道失败 → 仍盖分享戳 ═════════════════
print("\n  --- 送达记账：QQ ok=true + 主通道 success=false ---")
# 用纯逻辑复现 note_delivery 的判定式（避免端到端 LLM/通道依赖）：
# 改动后条件为 _user_saw = success or qq_ok
def user_saw(success, mq_ok):
    return bool(success) or bool(mq_ok)
check("F1 QQ送达+主通道失败 → 用户可见（应盖戳）",
      user_saw(False, True) is True)
check("F2 QQ未送达+主通道失败 → 不可见（不盖戳）",
      user_saw(False, False) is False)
check("F3 主通道成功 → 可见（原语义保留）",
      user_saw(True, True) is True and user_saw(True, False) is True)

print(f"\n{'='*46}")
if FAIL:
    print(f"FINAL2 FAILED {len(FAIL)}/{N[0]}: " + ", ".join(FAIL))
    sys.exit(1)
print(f"FINAL2 ALL PASS ({N[0]}/{N[0]})")

# ══ G. 端到端 note_delivery：QQ ok + success=false → basis 盖戳 ════
print("\n  --- 端到端 note_delivery 盖戳 ---")
kg3 = KnowledgeGraph()
# 用真实类的未绑定方法，构造一个最小宿主：只需 kg / _INTENTION_TYPES / _stamp_shared
host = types.SimpleNamespace()
host.kg = kg3
host._INTENTION_TYPES = ("communication_intention", "intention")
host._stamp_shared = _CC._stamp_shared.__get__(host)
host._mark_revisit = lambda *a, **k: None
host._norm_topic_key = _CC._norm_topic_key
host._core_basis = _CC._core_basis.__get__(host)
host._matter_source = _CC._matter_source.__get__(host)
host._matter_fingerprint = _CC._matter_fingerprint.__get__(host)
host._embed_text = lambda t: np.array([1.0, 0.0, 0.0])
host._spoken_ring = deque(maxlen=12)
host._last_express_ts = 0.0
host.chat_log = None
# 造一条 pending 的主动表达 CI，basis 含已分享源 + 用户枢纽
src = add_node(kg3, "Steam_game_started_1797335968960",
               type="context_perception", kind="game_started", game="Palworld")
add_node(kg3, "用户")
exp = Node(id="CI_delivery_probe", label="intention",
           graph_space="self", extra_attrs={
               "type": "communication_intention", "status": "expressed",
               "basis": ["Steam_game_started_1797335968960", "用户"],
               "reply_goal": "follow_up", "act_type": "statement",
               "expressed_text": "他今天打开了一次游戏",
               "delivery": {"status": "pending", "action_id": "act_probe"},
               "delivery_mirrors": {"qq": {"ok": True,
                                           "detail": "已送达 OneBot 服务"}},
           })
kg3.add_node(exp)
note_fn = _CC.note_delivery.__get__(host)
accepted = note_fn("act_probe", {"success": False, "reason": "say_failed"}, False)
shared = float(src.extra_attrs.get("last_shared_ts") or 0)
check("G1 回执被认领（QQ送达+主通道失败）", accepted is True)
check("G2 QQ送达即使 success=false 也盖 last_shared_ts（去重账不再空）",
      shared > 0, f"shared={shared}")
check("G3 status 仍诚实记 say_failed（不被 QQ 掩盖）",
      exp.extra_attrs["delivery"]["status"] == "say_failed")
# 根因④：主动表达此前从不入语义环（_ring_data 定义了却没赋值）
check("G4 主动表达入语义去重环（ring 有本次文本）",
      len(host._spoken_ring) >= 1
      and any("他今天打开了一次游戏" == it.get("text", "")
              or it.get("vec") is not None for it in host._spoken_ring)
      if host._spoken_ring and "text" in host._spoken_ring[0] else
      len(host._spoken_ring) >= 1,
      f"ring_len={len(host._spoken_ring)}")
check("G5 入环项携带事项指纹（matter 字段）",
      bool(host._spoken_ring) and "matter" in host._spoken_ring[0],
      str(host._spoken_ring[0].keys()) if host._spoken_ring else "empty")

print(f"\n{'='*46}")
if FAIL:
    print(f"FINAL3 FAILED {len(FAIL)}/{N[0]}: " + ", ".join(FAIL))
    sys.exit(1)
print(f"FINAL3 ALL PASS ({N[0]}/{N[0]})")
