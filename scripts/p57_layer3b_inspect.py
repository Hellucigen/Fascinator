# P5.7 层3方案b 前期盘点：只读，不改任何东西
import json, time, datetime

G = json.load(open("data/runtime_graph.json", encoding="utf-8"))
nodes = G.get("nodes", G.get("graph", {}).get("nodes", {}))
edges = G.get("edges", G.get("graph", {}).get("edges", []))
if isinstance(edges, dict):
    edges = list(edges.values())
print("nodes:", len(nodes), "edges:", len(edges))

KNOW = {"self_search", "evidence_extraction", "knowledge_exploration"}
survey = []
for nid, n in (nodes.items() if isinstance(nodes, dict) else [(x.get("id"), x) for x in nodes]):
    ea = n.get("extra_attrs") or {}
    if str(nid).startswith("调查记录_"):
        survey.append((nid, ea.get("for_commitment"), ea.get("result_status"),
                       str(ea.get("text") or "")[:40], n.get("activation")))
print("\n调查记录节点 %d 个:" % len(survey))
for s in survey:
    print("  ", s)

print("\n知识源概念盘点:")
items = nodes.items() if isinstance(nodes, dict) else [(x.get("id"), x) for x in nodes]
# 入边索引
in_e = {}
out_e = {}
for e in edges:
    src, dst = e.get("src") or e.get("source"), e.get("dst") or e.get("target")
    in_e.setdefault(dst, []).append((src, e.get("relation"), e.get("weight")))
    out_e.setdefault(src, []).append((dst, e.get("relation"), e.get("weight")))

for nid, n in items:
    ea = n.get("extra_attrs") or {}
    if str(ea.get("source") or "") not in KNOW:
        continue
    crt = ea.get("created")
    has_text = bool(str(ea.get("text") or ""))
    ins = in_e.get(nid, [])
    print(f"  {nid!r:45s} src={ea.get('source'):20s} act={float(n.get('activation') or 0):.3f} "
          f"text={'Y' if has_text else 'N'} created={crt!r} 入边={ins}")

# 承诺节点的 result_nodes
print("\n承诺节点账目:")
for nid, n in items:
    ea = n.get("extra_attrs") or {}
    if ea.get("kind") != "commitment":
        continue
    print(f"  {nid!r:20s} cstate={ea.get('cstate')} tkey={ea.get('target_key')!r} "
          f"disp={ea.get('target_disp')!r} result_nodes={ea.get('result_nodes')}")
