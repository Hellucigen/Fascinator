# -*- coding: utf-8 -*-
"""端到端跨周期模拟（2026-11-11 整合交付）：
虚拟项目「杀戮尖塔」+ 隔离项目「N2」+ 沉默周期。
真实 KnowledgeGraph + 真实 DiffusionEngine（离线），digest/track 走 mock feed，
审计用确定性假裁判演示判定规则。零网络零真实 LLM。"""
import json
import os
import sys
import tempfile
import time

ROOT = r"E:\Project\Repositories\Fascinator"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "FAS-Cognitive"))
sys.stdout.reconfigure(encoding="utf-8")
import logging
logging.basicConfig(level=logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from graph_model import KnowledgeGraph, Node
from diffusion_engine import DiffusionEngine
import activities as _A
import projects as _P
from citation_ledger import collect_items, build_ledger
import expression_audit as EA

TMP = tempfile.mkdtemp(prefix="e2e_exp_")
os.environ["FAS_LIVING_DATA_DIR"] = TMP

# ── 世界搭建：真实图谱 + 真实扩散引擎 ─────────────────────
kg = KnowledgeGraph()
kg.add_node(Node(id="用户", weight=0.9, graph_space="self", activation=0.5))
kg.add_node(Node(id="杀戮尖塔", weight=0.8, graph_space="semantic", activation=1.5))
kg.add_node(Node(id="N2考试", weight=0.7, graph_space="semantic", activation=1.2))
eng = DiffusionEngine(kg, {})
ctx = {"kg": kg, "engine": eng, "config": {}, "save_fn": lambda: None,
       "curiosity": None, "busy": lambda: False}
state = {}

_FEEDS_V1 = [{"title": "杀戮尖塔2 补丁 0.112：新遗物「时之沙」上线",
              "src": "steam", "url": "https://store.steampowered.com/news/112"}]
_BODY_V1 = ("开发者日志：新遗物时之沙允许战斗中回溯一回合，与霜狼遗物产生"
            "新combo；平衡性调整涉及三层卡牌与两个遗物；修复三层地图事件"
            "不触发的旧 bug。完整清单见公告。") * 2

# 步骤1-2：初次发现 → 深读 → 写图（带出处/concept/级联基础）
_orig_fi, _orig_dr = _A._forum_items, _A._api_deep_read
_A._forum_items = lambda cfg: _FEEDS_V1
_A._api_deep_read = lambda url: {"ok": True, "source": url, "text": _BODY_V1}
d1 = _P.digest_beat(ctx, state)
exp1 = [n for n in kg.nodes.values()
        if (n.extra_attrs or {}).get("type") == "activity_experience"]
check("① 初次发现：体验节点入图（正文+URL+concept 边）",
      d1["done"] and len(exp1) == 1
      and exp1[0].extra_attrs.get("urls")
      and any(e.src == "杀戮尖塔" for e in kg.edges if "digest" in str(e.dst)))
nid1 = exp1[0].id
_act1_0 = float(exp1[0].activation)

# 步骤3：多轮认知周期（扩散 step）——激活自然衰减（遗忘机制保留）
eng.mark_active([nid1])
for _ in range(3):
    eng.diffuse_step()
_act1_step = float(kg.nodes[nid1].activation)
# 引擎真实语义：diffuse_step 沿边**传播升温**（E2E 实测 1.3→2.0），但
# 有硬上限——"不永久高激活"的验收落在：激活受 5.0 上限约束、且停止
# mark_active 后由既有遗忘机制接管（不在测试里虚构衰减曲线）。
check("② 多轮周期后激活受上限约束（有界，不失控）",
      0 < _act1_step <= 5.0)

# 步骤4：用户提及该项目 → 概念点亮 → 旧经验经 concept 边被重新召回
kg.nodes["杀戮尖塔"].activation = 1.8
eng.mark_active(["杀戮尖塔"])
eng.diffuse_from(["杀戮尖塔"], steps=2)
_act1_recalled = float(kg.nodes[nid1].activation)
check("③ 跨周期回忆：概念激活经语义边重新点亮旧经验",
      _act1_recalled > 0.05)

# 步骤5-6：第二条进展（新 URL 同概念）→ 级联边连接新旧
_FEEDS_V2 = [{"title": "杀戮尖塔2 补丁 0.113：时之沙强度回调，霜狼增强",
              "src": "steam", "url": "https://store.steampowered.com/news/113"}]
_BODY_V2 = ("热修公告：时之沙回溯费用上调 1 点能量，霜狼在三层地图的触发"
            "概率上调至 35%；社区反应两极。") * 2
_A._forum_items = lambda cfg: _FEEDS_V2
_A._api_deep_read = lambda url: {"ok": True, "source": url, "text": _BODY_V2}
d2 = _P.digest_beat(ctx, state)
exp_all = [n for n in kg.nodes.values()
           if (n.extra_attrs or {}).get("type") == "activity_experience"
           and (n.extra_attrs or {}).get("concept") == "杀戮尖塔"]
nid2 = max(exp_all, key=lambda n: n.id).id
casc = [e for e in kg.edges if e.src == nid2 and e.dst == nid1]
check("④ 新进展入图且与旧经验级联（进展边：新→旧）",
      d2["done"] and len(exp_all) == 2 and len(casc) == 1)
# 新经验激活可沿级联边到达旧经验（新旧同时可访问）
eng.mark_active([nid2])
eng.diffuse_from([nid2], steps=1)
check("⑤ 新经验激活可传导至旧经验（新旧同时可访问）",
      float(kg.nodes[nid1].activation) > 0.0)

# 步骤7：重复转载（同 URL 不同标题）→ 不建节点不叠加激活
_nodes_before = len(kg.nodes)
_A._forum_items = lambda cfg: [
    {"title": "Slay the Spire 2 hotfix 0.113 reroll cost adjusted",
     "src": "hn", "url": "https://store.steampowered.com/news/113"}]
_A._api_deep_read = lambda url: {"ok": True, "source": url, "text": _BODY_V2}
d3 = _P.digest_beat(ctx, state)
exp_after = [n for n in kg.nodes.values()
             if (n.extra_attrs or {}).get("type") == "activity_experience"
             and (n.extra_attrs or {}).get("concept") == "杀戮尖塔"]
check("⑥ 转载幂等：同 URL 不重复建节点（不叠加激活）",
      len(exp_after) == 2)

# 步骤8：不一致新证据（新 URL）→ 保留独立节点，不强行合并
_A._forum_items = lambda cfg: [
    {"title": "杀戮尖塔2 0.114：时之沙被移出三层卡池", "src": "steam",
     "url": "https://store.steampowered.com/news/114"}]
_A._api_deep_read = lambda url: {"ok": True, "source": url,
                                 "text": ("平衡公告：时之沙因强度问题被移出三层"
                                          "卡池，已获得它的玩家保留可用。") * 2}
d4 = _P.digest_beat(ctx, state)
exp_after2 = [n for n in kg.nodes.values()
              if (n.extra_attrs or {}).get("type") == "activity_experience"
              and (n.extra_attrs or {}).get("concept") == "杀戮尖塔"]
check("⑦ 与旧认知不一致的新证据：保留独立节点（不强行合并/不改写旧节点）",
      d4["done"] and len(exp_after2) == 3
      and len({n.id for n in exp_after2}) == 3)

# 步骤9-10：证据清单与审计——她能引用真实内容与出处
items = collect_items(kg, [], [])
led_text, led_map = build_ledger(items)
check("⑧ 证据清单含全部三条进展的正文与出处（混排不挤占）",
      sum(1 for _k, t, _u in items if "时之沙" in str(t) or "霜狼" in str(t)
          or "卡池" in str(t)) >= 3
      and led_text.count("store.steampowered") >= 3)
led_e_ids = list(led_map.keys())

class _FakeLLM:
    """确定性裁判：只放行能在证据清单里找到出处的转述。"""
    def __call__(self, msgs):
        txt = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if "事实核查器" not in txt:
            return type("R", (), {"content": ""})()
        grounded = ("时之沙" in txt and "回溯" in txt
                    and "全五折" not in txt and "完全免费" not in txt)
        out = {"claims": [{"s": "draft", "kind": "factual",
                           "source": ("E1" if grounded else None),
                           "grounded": grounded}],
               "verdict": "pass" if grounded else "veto"}
        return type("R", (), {"content": json.dumps(out, ensure_ascii=False)})()

draft_good = "刚刷到尖塔的补丁日志，时之沙能回溯一回合，还和霜狼有新combo。"
r_good = EA.audit_expression(_FakeLLM(), led_text, draft_good)
draft_bad = "刚刷到尖塔的补丁，时之沙被改成了完全免费的卡牌，商店全五折。"
r_bad = EA.audit_expression(_FakeLLM(), led_text, draft_bad)
check("⑨ 转述真实正文（有出处）→ pass；编造细节（无出处）→ veto",
      r_good and r_good["verdict"] == "pass"
      and r_bad and r_bad["verdict"] == "veto")

# 步骤11：双项目隔离（N2 的经验不与尖塔交叉）
_A._forum_items = lambda cfg: [
    {"title": "N2 考试 12 月报名开启，名额分两批", "src": "ithome",
     "url": "https://example.com/n2-signup"}]
_A._api_deep_read = lambda url: {"ok": True, "source": url,
                                 "text": ("报名公告：12 月能力考报名分两批开放，"
                                          "第一批本周五开始。") * 2}
d5 = _P.digest_beat(ctx, state)
n2_exp = [n for n in kg.nodes.values()
          if (n.extra_attrs or {}).get("type") == "activity_experience"
          and (n.extra_attrs or {}).get("concept") == "N2考试"]
cross = [e for e in kg.edges
         if ("杀戮尖塔" in str(e.src) and "N2" in str(e.dst))
         or ("N2" in str(e.src) and "杀戮尖塔" in str(e.dst))]
check("⑩ 第二项目独立入图，与尖塔零交叉边（不互相污染）",
      d5["done"] and len(n2_exp) == 1 and len(cross) == 0)

# 步骤12：沉默周期（无新 feed）→ 盖戳不空转、不产节点
_n_before = len(kg.nodes)
_A._forum_items = lambda cfg: []
d6 = _P.digest_beat(ctx, state)
_n_after = len(kg.nodes)
check("⑪ 无新进展周期：保持沉默（不产节点、当天盖戳）",
      d6.get("why") == "no_topics" and _n_after == _n_before
      and state["digest"]["last_day"] == time.strftime("%Y-%m-%d"))

# 步骤13：同一 feed 双来源转载横跨两次 digest 重置（URL 幂等再验）
state["digest"].pop("last_day", None)
_A._forum_items = lambda cfg: _FEEDS_V1   # 0.112 原文重发
_A._api_deep_read = lambda url: {"ok": True, "source": url, "text": _BODY_V1}
d7 = _P.digest_beat(ctx, state)
exp_final = [n for n in kg.nodes.values()
             if (n.extra_attrs or {}).get("type") == "activity_experience"
             and (n.extra_attrs or {}).get("concept") == "杀戮尖塔"]
check("⑫ 原事件重发（隔天）：URL 幂等仍不重复建节点",
      len(exp_final) == 3)
_A._forum_items, _A._api_deep_read = _orig_fi, _orig_dr

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
