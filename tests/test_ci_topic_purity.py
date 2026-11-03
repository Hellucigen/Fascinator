# test_ci_topic_purity.py — CI 簇纯度过滤（2026-10-30 强行桥接根修）
# 钉住实锤：browse 热点与旧反思簇同拍热 → 同一 CI → 生成层"讲一个联想"把
# 路由器地址×杀戮尖塔缝在一起。根修=念头 basis 单主题（≤2 跳可达）。
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_ci_topic_purity.py
import os
import sys
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node, Edge
import continuous_cognition as CC

FAILURES = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:160]}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
# 簇A：A1-相关->A2（双向），A1-导致->A3（前向）
for nid in ("A1", "A2", "A3", "B1", "B2", "X"):
    kg.add_node(Node(id=nid, label="declarative-semantic", extra_attrs={}))
kg.add_edge(Edge(src="A1", dst="A2", relation="相关", weight=0.6))
kg.add_edge(Edge(src="A1", dst="A3", relation="导致", weight=0.6))
kg.add_edge(Edge(src="B1", dst="B2", relation="相关", weight=0.6))
kg.add_edge(Edge(src="A1", dst="X", relation="导致", weight=0.6))

o = types.SimpleNamespace(kg=kg)
o._cluster_filter_ids = CC.ContinuousCognition._cluster_filter_ids.__get__(o)

out = o._cluster_filter_ids("A1", ["A1", "A2", "A3", "B1", "B2"])
check("① 锚A1：本簇保留（前向出边+双向），B簇整簇剔除",
      out == ["A1", "A2", "A3"], str(out))

out = o._cluster_filter_ids("B1", ["A1", "A2", "A3", "B1", "B2"])
check("② 换锚B1：只留B簇（不同拍=不同念头）", out == ["B1", "B2"], str(out))

out = o._cluster_filter_ids("X", ["X", "A1"])
check("③ 前向入边不可逆行（A1-导致->X 的入边不是通路）",
      out == ["X"], str(out))

out = o._cluster_filter_ids("A2", ["A2", "A1", "A3", "B1"], hops=2)
check("④ 2跳内经锚中转可达（A2→A1→A3）", out == ["A2", "A1", "A3"], str(out))

out = o._cluster_filter_ids("A1", [])
check("⑤ 空候选回退为锚", out == ["A1"], str(out))

out = o._cluster_filter_ids("Z", ["Z", "A1"])   # Z 不在图
check("⑥ 锚不在图/无边 → 只回锚（宁漏拦不误杀）", out == ["Z"], str(out))

# 合并路径 smoke：源码中 merge 分支对 new_basis 也做纯度过滤
import inspect
_src = inspect.getsource(CC.ContinuousCognition._merge_or_form)
check("⑦ 合并分支同样应用簇纯度（外来热点不搭车）",
      "_cluster_filter_ids" in _src and "_top_id" in _src)

print(f"\n{'ALL PASS' if not FAILURES else 'FAILURES: ' + repr(FAILURES)}")
sys.exit(1 if FAILURES else 0)
