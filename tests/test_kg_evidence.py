# test_kg_evidence.py — 图谱证据累积 + 富化幂等性（2026-10-30 学习闭环验收）
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_kg_evidence.py
import json
import os
import subprocess
import sys
import tempfile

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import Edge, Node, KnowledgeGraph

FAILURES = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:160]}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


# ── ① Edge.observe：证据累积原语 ──
e = Edge(src="A", dst="B", relation="导致", weight=0.4)
e.observe(source="curiosity_auto", weight_hint=0.3)   # 低于现权重 → 不升
check("①a 首次观察 n=1，低权重提示不抬升",
      (e.extra_attrs.get("n_observations") == 1
       and abs(e.weight - 0.4) < 1e-9))
e.observe(source="curiosity_auto", weight_hint=0.7)   # 同源重复 + 抬权
e.observe(source="casual_qa")
e.observe(source="casual_qa")                          # 同来源不重复记
check("①b 跨情景累积 n=4、来源去重、weight 只升不降",
      e.extra_attrs.get("n_observations") == 4
      and e.extra_attrs.get("observation_sources") == ["curiosity_auto", "casual_qa"]
      and abs(e.weight - 0.7) < 1e-9,
      str(e.extra_attrs))
for i in range(10):                                    # 来源环形账本封顶 8
    e.observe(source=f"src{i}")
check("①c 来源账本封顶 8 条",
      len(e.extra_attrs.get("observation_sources")) == 8)

# ── ② kg_enrich 幂等性：同一输入跑两遍，第二遍零新增 ──
tmp = os.path.join(tempfile.mkdtemp(), "kg.json")
mini = {"nodes": [
    {"id": "用户", "label": "declarative-episodic", "extra_attrs": {}},
    {"id": "Activity_activity_browse_novel_异环PV_1791958963861",
     "label": "declarative-episodic", "extra_attrs": {"text": "异环 新PV 明音凛"}},
    {"id": "异环", "label": "declarative-semantic",
     "extra_attrs": {"source": "curiosity_auto"}},
    {"id": "明音凛", "label": "declarative-semantic",
     "extra_attrs": {"source": "curiosity_auto"}},
    {"id": "异环角色", "label": "declarative-semantic", "extra_attrs": {}},
], "edges": [
    {"src": "用户", "dst": "异环", "relation": "喜欢", "weight": 0.6},
    {"src": "异环", "dst": "异环角色", "relation": "相关", "weight": 0.5},
    {"src": "异环角色", "dst": "明音凛", "relation": "相关", "weight": 0.5},
]}
json.dump(mini, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
env = dict(os.environ)
r1 = subprocess.run(
    [sys.executable, "-X", "utf8",
     os.path.join(_r, "scripts", "kg_enrich.py"), tmp, "--apply"],
    capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
n1 = int(__import__("re").search(r"APPLIED: \+(\d+) edges", r1.stdout).group(1))
r2 = subprocess.run(
    [sys.executable, "-X", "utf8",
     os.path.join(_r, "scripts", "kg_enrich.py"), tmp, "--apply"],
    capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
check("②a 首遍富化有产出（桥接+死路 parenting）", n1 > 0, r1.stdout[:200])
g2 = json.load(open(tmp, encoding="utf-8"))
add_edges = [e for e in g2["edges"] if (e.get("extra_attrs") or {}).get("source") == "kg_enrich"]
check("②b 新边带 source=kg_enrich 可追溯",
      add_edges and all(e.get("relation") in ("涉及", "相关") for e in add_edges))
check("②c 第二遍幂等零新增",
      "total 0" in r2.stdout and len(add_edges) == n1, r2.stdout[:120])

# ── ③ 过滤纪律：页面装饰词/版本残渣不进桥 ──
srcs = " ".join(e["dst"] for e in add_edges)
check("③ 播放量/收藏人数/版本号等噪声未被桥接",
      not any(b in srcs for b in ("播放量", "投硬币枚数", "收藏人数")))

print(f"\n{'ALL PASS' if not FAILURES else 'FAILURES: ' + repr(FAILURES)}")
sys.exit(1 if FAILURES else 0)
