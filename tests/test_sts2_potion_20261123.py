# -*- coding: utf-8 -*-
"""回归（2026-11-23）：真实 live 会话会在战斗中喝药水。

旧 live_session 战斗只构造 play_* 候选，从没生成 use_potion——三瓶
药水躺到战败。本测试钉住：①potion_features 把真实药效词翻成对的价值源；
②decide_choice 残血致命选治疗/防御、满血选保留；③play_session 在
/state 给出 use_potion 时发出 {"action":"use_potion","option_index":..}
动作（含目标时带 target_index）。

运行: python tests/test_sts2_potion_20261123.py
"""
import os
import sys

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
import logging
logging.disable(logging.WARNING)

import config as C                                    # noqa: E402
from graph_model import KnowledgeGraph                # noqa: E402
from diffusion_engine import DiffusionEngine          # noqa: E402
from sts2_sim import kb                               # noqa: E402
from sts2_sim.live_session import ScriptedTransport, play_session  # noqa: E402

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    ok = bool(cond)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" +
          (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


def mk_kg_eng():
    kg = KnowledgeGraph()
    eng = DiffusionEngine(kg, dict(C.DEFAULT_CONFIG))
    kb.import_kb(kg)
    kb.link_to_general(kg)
    return kg, eng


# ── P1-P3 药水特征解析：真实药效词映射到对应价值源 ───────────────────
f_heal, _ = kb.potion_features(
    {"name": "治疗药水", "description": "回复8点生命。"}, 0.2, True)
f_regen, _ = kb.potion_features(
    {"name": "再生药水", "description": "获得3层再生。"}, 0.2, True)
f_block, _ = kb.potion_features(
    {"name": "甲虫汁", "description": "获得5点格挡。"}, 0.2, True)
f_str, _ = kb.potion_features(
    {"name": "力量药水", "description": "获得1点力量。"}, 1.0, False)
check("P1 治疗/再生/格挡在残血抽到生存资源",
      all(any(g == "生存资源" and w > 0 for g, w in f)
          for f in (f_heal, f_regen, f_block)),
      str((f_heal, f_regen, f_block)))
check("P2 力量药水映射到期望收益（增伤价值）",
      any(g == "期望收益" and w > 0 for g, w in f_str), str(f_str))
# 同一瓶治疗药：残血权重应显著高于满血
_, _ = None, None
f_heal_low, _ = kb.potion_features(
    {"name": "治疗药水", "description": "回复8点生命。"}, 0.2, True)
f_heal_full, _ = kb.potion_features(
    {"name": "治疗药水", "description": "回复8点生命。"}, 1.0, False)
w_low = dict(f_heal_low).get("生存资源", 0)
w_full = dict(f_heal_full).get("生存资源", 0)
check("P3 残血/致命时生存权重高于满血（局面驱动用药，非硬阈值）",
      w_low > w_full, str((w_low, w_full)))


# ── P4-P6 decide_choice：残血喝、满血留 ──────────────────────────────
POTS = [
    {"index": 0, "name": "力量药水", "description": "获得1点力量。"},
    {"index": 3, "name": "治疗药水", "description": "回复8点生命。"},
]


def decide(hp_r, lethal):
    kg, eng = mk_kg_eng()
    popts = []
    for p in POTS:
        f, i = kb.potion_features(p, hp_r, lethal)
        popts.append({"key": p["index"], "name": p["name"],
                      "feats": f, "inhib": i})
    inh = [("风险", 0.6)] if lethal else []
    popts.append({"key": "keep", "name": "保留药水",
                  "feats": [("延迟收益", 0.45), ("机会成本", 0.35)],
                  "inhib": inh})
    return kb.decide_choice(kg, eng, "用药", popts,
                            {"hp_r": hp_r, "lethal": lethal,
                             "inc": 20, "rich": 0.4})[0]


pk = decide(0.2, True)
check("P4 残血致命 → 喝治疗药水（不保留）",
      pk and pk["name"] == "治疗药水", str(pk))
pk = decide(1.0, False)
check("P5 满血无威胁 → 保留药水（不无脑清库存）",
      pk and pk["key"] == "keep", str(pk))


# ── P6-P7 play_session 真实发动作 ────────────────────────────────────
def combat_state(hp=12, mx=75):
    # 残血（<50% 且来袭致命）才置致命标志；满血场景不致命
    lethal = hp <= 0.5 * mx
    return {
        "screen": "COMBAT", "run_id": "R_POT", "turn": 3, "in_combat": True,
        "available_actions": ["play_card", "end_turn", "use_potion",
                              "save_and_quit"],
        "run": {"floor": 5, "current_hp": hp, "max_hp": mx,
                "potions": [
                    {"index": 0, "name": "治疗药水",
                     "description": "回复8点生命。", "can_use": True,
                     "requires_target": False, "valid_target_indices": []}]},
        "combat": {
            "action_readiness": {"can_use_combat_actions": True},
            "player": {"current_hp": hp, "max_hp": mx, "block": 0,
                       "energy": 1, "stars": 0},
            "end_turn_will_kill_player": lethal,
            "hand": [],
            "enemies": [{"index": 0, "name": "强敌", "current_hp": 60,
                         "max_hp": 60, "block": 0, "is_alive": True,
                         "is_hittable": True, "intents": [
                             {"intent_type": "Attack", "total_damage": 30,
                              "hits": 1}]}]},
    }


def gameover_state():
    return {"screen": "GAME_OVER", "run_id": "R_POT",
            "available_actions": ["continue_game_over"],
            "game_over": {"is_victory": False, "floor": 5,
                          "character_id": "FOOL"}}


kg, eng = mk_kg_eng()
# 第一帧残血战斗（该喝药），第二帧给 GAME_OVER 收尾（用药后会 continue）
tr = ScriptedTransport([combat_state(), gameover_state(), gameover_state()])
res = play_session(tr, kg, eng, budget_s=30, max_steps=10,
                   log=lambda *a: None)
potion_calls = [c for c in tr.calls if c.get("action") == "use_potion"]
check("P6 残血战斗发出 use_potion 动作",
      bool(potion_calls), str(tr.calls[:4]))
check("P7 用药动作带正确的 option_index（药水槽位）",
      bool(potion_calls) and potion_calls[0].get("option_index") == 0,
      str(potion_calls))


# ── P8 满血不喝：同样场景满血 → 不该出现 use_potion ───────────────────
kg2, eng2 = mk_kg_eng()
tr2 = ScriptedTransport([combat_state(hp=75), gameover_state(),
                         gameover_state()])
play_session(tr2, kg2, eng2, budget_s=30, max_steps=10,
             log=lambda *a: None)
check("P8 满血时不发 use_potion",
      not any(c.get("action") == "use_potion" for c in tr2.calls),
      str(tr2.calls[:4]))

print("── 汇总 ──")
if FAIL:
    print(f"失败 {len(FAIL)}/{N[0]}: {FAIL}")
    sys.exit(1)
print(f"通过 {N[0]} 条，全部通过")
