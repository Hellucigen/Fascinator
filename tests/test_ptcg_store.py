# -*- coding: utf-8 -*-
"""PTCG 出库 C1 回归：导出完整性 / store 接口 / 清单一致性。
只读生产导出文件（data/ptcg_store.json），零图写入、零 LLM。"""
import sys, os, json, hashlib
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

import ptcg_store as PS

store = PS.get_store()
st = store.stats()

# ① 导出完整性：store 与删除清单一致（C2 已执行态）
man = json.load(open(os.path.join("data", "ptcg_deletion_manifest.json"),
                     encoding="utf-8"))
graph_now = json.load(open(os.path.join("data", "runtime_graph.json"),
                           encoding="utf-8"))
raw = open(os.path.join("data", "runtime_graph.json"), "rb").read()
digest_now = hashlib.md5(raw).hexdigest()
_c2_done = sum(1 for n in graph_now["nodes"] if str(n.get("id") or "").startswith("PTCG")) == 0
check("①a store 节点数=清单 node_count",
      st["nodes"] == man["node_count"] == len(man["node_ids"]))
check("①b store 边数=清单 edge_count", st["edges"] == man["edge_count"])
check("①c digest 一致（C2 前）或图已按清单删除（C2 后）",
      digest_now == man["graph_digest_at_export"] or _c2_done)
check("①d 全部节点确为 PTCG 前缀",
      all(str(n["id"]).startswith("PTCG") for n in store.nodes))

# ② 抽 5 张真实卡断言属性完整（id/text/name_en/家族）
cards = store.random_card(5, seed=20261112)
check("②a 随机抽卡 5 张", len(cards) == 5)
check("②b 卡属性完整（id+type+text）",
      all(str(c.get("id")).startswith("PTCG卡:")
          and (c.get("extra_attrs") or {}).get("type") == "ptcg_card"
          and str((c.get("extra_attrs") or {}).get("text") or "").strip()
          for c in cards))
check("②c get_by_id 与 get_attr 等价原图谱查询",
      all(store.get_by_id(str(c["id"])) is c
          and store.get_attr(str(c["id"]), "type") == "ptcg_card"
          for c in cards))

# ③ 枚举/搜索/家族
check("③a 家族枚举（卡/招式/类型）",
      len(store.cards()) > 1000 and len(store.moves()) > 1000
      and len(store.by_family("PTCG类型")) > 0)
hits = store.search("Helioptile")
check("③b 英文名搜索命中",
      bool(hits) and "Helioptile" in str(
          (hits[0].get("extra_attrs") or {}).get("text") or "") + str(
          hits[0].get("id")))
tags = store.by_type_tag("PTCG类型:能量-草")
check("③c 类型节点反查成员（能量-草）", isinstance(tags, list))
print("   （能量-草 成员数:", len(tags), "）")

# ④ 复述场景：策略知识可查（奖赏竞速）
s = store.search("奖赏竞速")
check("④ 策略知识可检索（奖赏竞速）", s and "奖赏" in str(
    (s[0].get("extra_attrs") or {}).get("text") or ""))

# ⑤ C2 执行后：生产图中 PTCG 零残留
check("⑤ 生产图 PTCG 残留 = 0",
      sum(1 for n in graph_now["nodes"]
          if str(n.get("id") or "").startswith("PTCG")) == 0)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
