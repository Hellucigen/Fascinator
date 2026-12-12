# -*- coding: utf-8 -*-
"""STS2 决策修复验收（2026-11-23）：让渡证据 / 看牌屏 / 商店 / 构筑协同 /
角色机制。零网络、零 LLM、全内存、确定性，不触碰游戏进程。
运行：python tests/test_sts2_decisions_20261123.py
"""
import os
import sys

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if _cog not in sys.path:
    sys.path.insert(0, _cog)

from graph_model import KnowledgeGraph, Node as _N        # noqa: E402
from diffusion_engine import DiffusionEngine              # noqa: E402
from sts2_sim import kb                                   # noqa: E402
from sts2_sim import live_session as LS                   # noqa: E402

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print("[%s] %s%s" % ("PASS" if cond else "FAIL", name,
                         (" | " + detail) if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


def mk():
    kg = KnowledgeGraph()
    kg.save = lambda *a, **k: None
    eng = DiffusionEngine(kg, {})
    kb.import_kb(kg)
    # 生产图谱由通用概念层提供这些价值源；测试内存图补建，
    # 否则 decide_shop 的机会成本边被丢弃 → 误判"空手离开最优"。
    for gc in ("GC:生存资源", "GC:延迟收益", "GC:机会成本", "GC:期望收益",
               "GC:威胁消除", "GC:风险"):
        if kg.get_node(gc) is None:
            kg.add_node(_N(id=gc, weight=0.5, label="declarative-semantic",
                           extra_attrs={"type": "strategic_concept"}))
    return kg, eng


class FakeTransport:
    def __init__(self, actions_ok=True):
        self.actions = []
        self.actions_ok = actions_ok

    def action(self, body):
        self.actions.append(body)
        return {"ok": self.actions_ok}

    def state(self):
        return {}

    def health(self):
        return True


print("── D1 让渡需要真实输入证据（修复 18:54 误判）──")
check("D1a 换屏+她没动，但用户没碰 → 不让渡",
      not LS.should_yield("COMBAT", "CARDS_VIEW", 5, False))
check("D1b 用户确实在游戏窗口操作 → 让渡（防抢控仍生效）",
      LS.should_yield("COMBAT", "CARDS_VIEW", 5, True))
check("D1c 用户碰了但画面没变 → 不让渡",
      not LS.should_yield("COMBAT", "COMBAT", 5, True))
check("D1d 画面变了但她刚发过动作(quiet小) → 不让渡",
      not LS.should_yield("COMBAT", "MAP", 1, True))

# 看牌浮层由 _advance_screen 主动关闭（不再干等积累 quiet）
kg, eng = mk()
t = FakeTransport()
view_state = {"screen": "CARDS_VIEW", "run": {},
              "available_actions": ["close_cards_view"]}
LS._advance_screen(t, view_state, kg, eng, {}, None)
check("D1e 看牌浮层被 close_cards_view 主动关闭",
      any(a.get("action") == "close_cards_view" for a in t.actions),
      str(t.actions))

print("── D2 商店买东西（修复接线）──")
opened_state = {
    "screen": "SHOP",
    "run": {"gold": 200, "current_hp": 70, "max_hp": 75,
            "character_id": "IRONCLAD", "deck": []},
    "shop": {"is_open": True,
             "cards": [{"index": 0, "name": "力量牌", "price": 60,
                        "enough_gold": True, "is_stocked": True,
                        "resolved_rules_text": "获得 2 点力量, 造成 8 点伤害"}],
             "relics": [], "potions": []},
    "available_actions": ["buy_card", "close_shop_inventory"],
}
kg, eng = mk()
t2 = FakeTransport()
LS._advance_shop(t2, opened_state, kg, eng)
check("D2a 可买商品被真正买下（不再直接 proceed 走人）",
      any(a.get("action") == "buy_card" for a in t2.actions),
      str(t2.actions))

closed_state = dict(opened_state)
closed_state["shop"] = dict(opened_state["shop"])
closed_state["shop"]["is_open"] = False
closed_state["available_actions"] = ["open_shop_inventory"]
kg, eng = mk()
t3 = FakeTransport()
LS._advance_shop(t3, closed_state, kg, eng)
check("D2b 库存面板未开时先 open_shop_inventory（v0.19.5 前提）",
      t3.actions and t3.actions[0].get("action") == "open_shop_inventory",
      str(t3.actions))

# 22:04 死锁：面板关着但 proceed 也在 avail（mod 开合过渡），必须直接
# 离店；否则 open 撞 409 把面板又关掉，无限循环烧光预算。
both_state = dict(closed_state)
both_state["available_actions"] = ["open_shop_inventory", "proceed"]
kg, eng = mk()
t3b = FakeTransport()
LS._advance_shop(t3b, both_state, kg, eng)
check("D2c 面板关着+proceed 在 avail → 直接离店（不撞 open 死循环）",
      t3b.actions and t3b.actions[0].get("action") == "proceed",
      str(t3b.actions))

print("── D3 构筑协同选牌 ──")
deck = [{"name": "打击", "resolved_rules_text": "造成 6 点伤害"},
        {"name": "重击", "resolved_rules_text": "造成 9 点伤害"},
        {"name": "力量", "resolved_rules_text": "获得 1 点力量"}]
prof = kb.deck_profile(deck)
check("D3a 牌组画像抽出攻击/力量机制计数",
      prof.get("M.attack_damage", 0) >= 2 and prof.get("M.strength", 0) >= 1,
      str(prof))
sf_attack, _ = kb.synergy_features("造成 8 点伤害", prof)
sf_heal, _ = kb.synergy_features("回复 6 点生命", prof)
check("D3b 命中现有构筑的攻击牌有协同增益，无关回血牌没有期望收益增益",
      bool(sf_attack) and not any(g == "GC:期望收益" for g, _ in sf_heal),
      "attack=%s heal=%s" % (sf_attack, sf_heal))

print("── D4 角色独特机制 ──")
check("D4a 六个角色画像齐备（含愚者，中文名/核心机制/招牌价值源）",
      set(kb.CHARACTER_PROFILES) ==
      {"IRONCLAD", "SILENT", "REGENT", "NECROBINDER", "DEFECT", "FOOL"})
poison_feat = kb.character_synergy("施加 3 层毒", "SILENT")
strength_feat = kb.character_synergy("获得 2 点力量", "IRONCLAD")
check("D4b 静默猎手对毒牌、铁甲战士对力量牌各有专属增益",
      bool(poison_feat) and bool(strength_feat),
      "poison=%s strength=%s" % (poison_feat, strength_feat))
check("D4c 未知角色不臆造机制（空增益）",
      kb.character_synergy("造成 5 点伤害", "UNKNOWN") == [])
check("D4d 从 /state 正确读出当前角色 id",
      kb.character_of({"run": {"character_id": "NECROBINDER"}})
      == "NECROBINDER")

print("── D5 主菜单冷启动空帧不弃权（修复 20:30 开而不玩）──")
kg5, eng5 = mk()
t5 = FakeTransport()
# 主菜单空帧：available_actions 还没填充 → 不许判"推进失败"弃权
empty = {"screen": "MAIN_MENU", "available_actions": [],
         "run": {"current_hp": 75, "max_hp": 75, "gold": 0}}
ok5 = LS._advance_screen(t5, empty, kg5, eng5, {}, None)
check("D5a 主菜单空帧返回 True（等填充，不弃权），且不发动作",
      ok5 is True and not t5.actions,
      "ret=%s actions=%s" % (ok5, t5.actions))
# 冷启动宽限：avail 只含 UI 动作时，前若干步应等待存档，不弃权
check("D5a2 冷启动 avial 无开局动作 → 前几步等待（非弃权）",
      LS.should_wait_menu(["switch_profile", "open_timeline"], 0)
      and LS.should_wait_menu([], 3)
      and not LS.should_wait_menu([], 12)
      and not LS.should_wait_menu(["continue_run"], 0))
# 选角/礼包转场宽限（21:14 开局 ok=False 误判实锤）
check("D5a3 选角转场 ok=False → 前几步等待（非弃权），非转场屏不等",
      LS.should_wait_transition("CHARACTER_SELECT", 0)
      and LS.should_wait_transition("BUNDLE_SELECTION", 5)
      and not LS.should_wait_transition("CHARACTER_SELECT", 8)
      and not LS.should_wait_transition("COMBAT", 0))
# avail 非空但确实没有开局/续局动作 → 真弃权
t5b = FakeTransport()
stuck = {"screen": "MAIN_MENU",
         "available_actions": ["switch_profile", "open_timeline"],
         "run": {"current_hp": 75, "max_hp": 75, "gold": 0}}
ok5b = LS._advance_screen(t5b, stuck, kg5, eng5, {}, None)
check("D5b 主菜单有动作但无开局/续局 → 真走不下去（False）",
      ok5b is False, "ret=%s" % ok5b)
# continue_run 可用 → 续上旧局（不是空帧误判）
t5c = FakeTransport()
resume = {"screen": "MAIN_MENU", "available_actions": ["continue_run"],
          "run": {"current_hp": 40, "max_hp": 75, "gold": 0}}
LS._advance_screen(t5c, resume, kg5, eng5, {}, None)
check("D5c 有 continue_run 时续局（发动作而非空转）",
      any(a.get("action") == "continue_run" for a in t5c.actions),
      str(t5c.actions))

print("── D6 愚者策略（v0.113.0+ 新角色，AI 正在玩）──")
check("D6a FOOL 画像含箭矢/旋律核心机制",
      kb.CHARACTER_PROFILES.get("FOOL", {}).get("name") == "愚者"
      and "箭矢" in kb.CHARACTER_PROFILES["FOOL"]["core"]
      and any(w in kb.CHARACTER_PROFILES["FOOL"]["core"]
              for w in ("Wah", "旋律")))
kg6, eng6 = mk()
kb.import_kb(kg6)
check("D6b M.arrow/M.melody 机制节点补建且非孤岛（接到价值源）",
      kg6.get_node("M.arrow") is not None
      and kg6.get_node("M.melody") is not None
      and kg6.get_edge("M.arrow", "GC:期望收益", "支持") is not None
      and kg6.get_edge("M.melody", "GC:机会成本", "支持") is not None)
_prof6 = kb.deck_profile([
    {"name": "愚蠢射击", "card_id": "FOOLISH_SHOT",
     "resolved_rules_text": "发射一支箭矢造成15点伤害。"},
    {"name": "哇 触碰", "card_id": "WAH_TOUCH",
     "resolved_rules_text": "造成6点伤害 给予1层易伤。"}])
check("D6c 牌组画像从卡面+card_id 抽出箭矢与旋律机制",
      _prof6.get("M.arrow", 0) >= 1 and _prof6.get("M.melody", 0) >= 1,
      str(_prof6))
_sf6 = kb.character_synergy(
    kb.card_text({"card_id": "WAH_TOUCH", "name": "哇 触碰",
                  "resolved_rules_text": "造成6点伤害"}), "FOOL")
check("D6d 愚者旋律牌拿到角色专属增益（不再返回空）", bool(_sf6), str(_sf6))
# 战斗快照播种：箭矢可用→M.arrow 点亮；箭矢全 away→回落
_snap_arrows = {"hp": 60, "max_hp": 77, "energy": 3, "enemies": [
    {"hp": 30, "intent_damage": 8, "intent_hits": 1, "status": {}}],
    "hand": [], "arrows": [{"index": 0, "status": "retrieved",
                            "available": True}],
    "melody": {"melodies_this_turn": 2}}
seeds6 = kb.situation_seed(kg6, _snap_arrows)
check("D6e 战斗快照的箭矢/旋律进入情势播种",
      any(s[0] == "M.arrow" for s in seeds6)
      and any(s[0] == "M.melody" for s in seeds6),
      str(seeds6[:8]))
_snap_empty = dict(_snap_arrows)
_snap_empty["arrows"] = [{"index": 0, "status": "away", "available": False}]
_snap_empty["melody"] = {}
seeds6b = kb.situation_seed(kg6, _snap_empty)
_arrow6b = next((s for s in seeds6b if s[0] == "M.arrow"), None)
check("D6f 箭矢耗尽→射击牌边际价值回落（能量<1.0）",
      _arrow6b is not None and _arrow6b[1] < 1.0, str(_arrow6b))

print("── 汇总 ──")
print("通过 %d 条，失败 %d 条" % (TOTAL[0] - len(FAILURES), len(FAILURES)))
if FAILURES:
    print("失败项：" + ", ".join(FAILURES))
    sys.exit(1)
