# -*- coding: utf-8 -*-
"""kg_activation_probe.py — M4 验收探针：回填后的图能否被 spreading
activation 重新点亮黄仁勋链（NVIDIA 显卡 → 英伟达 → 黄仁勋/辞职事件）。

用法：python scripts/kg_activation_probe.py data/backups/runtime_graph_backfill_*.json
只读，不写任何文件。
"""
import glob
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "FAS-Cognitive"))

from graph_model import KnowledgeGraph          # noqa: E402
from diffusion_engine import DiffusionEngine    # noqa: E402


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else None
    if not path:
        cands = sorted(glob.glob(os.path.join(
            _ROOT, "data", "backups", "runtime_graph_backfill_*.json")))
        if not cands:
            print("找不到回填副本（data/backups/runtime_graph_backfill_*.json）")
            return 1
        path = cands[-1]
    print(f"[probe] 载入 {path}")
    kg = KnowledgeGraph.load(path)

    # 用户问 "NVIDIA 显卡" → 图上种子：英伟达 / RTX 5090显卡 / NVIDIA RTX…
    seeds = [nid for nid in ("英伟达", "RTX 5090显卡", "NVIDIA")
             if kg.get_node(nid)]
    print(f"[probe] 种子: {seeds}")
    engine = DiffusionEngine(kg, {})
    engine.reattach_graph(kg)
    # 模拟**新查询会话**：全场激活清零（图快照带上一会话的遗留激活，
    # 不清零会把 top-k 全被遗留高激活枢纽占据——M5 审计结论），
    # 然后按生产同款注入种子 + 多拍 diffuse_step。
    for _n in kg.nodes.values():
        _n.activation = 0.0
    engine._active_nodes.clear()
    engine.activate_from_inputs(seeds, [])
    for _ in range(4):
        engine.diffuse_step()
    topk, _ = engine.get_topk(k=40)
    ids = [str(getattr(t, "id", t)) for t in topk]
    print("[probe] top-15:", ids[:15])
    huang = [h for h in ("黄仁勋", "Jensen Huang") if h in ids]
    evts = [e for e in ids if e.startswith("事件_")]
    ranks = {h: ids.index(h) for h in huang}
    print(f"[probe] 人物进 top-40: {huang} (rank={ranks})")
    print(f"[probe] 事件进 top-40: {evts}")

    # 机制级验收：回填新边是否真的参与扩散（对照=拿掉回填边再测）
    targets = [n for n in ("黄仁勋", "Jensen Huang", "事件_黄仁勋辞职",
                           "事件_JensenHuang辞职", "事件_黄仁勋辞职于英伟达")
               if kg.get_node(n)]
    act_with = {t: float(kg.nodes[t].activation or 0) for t in targets}
    grown_edges = [e for e in kg.edges
                   if (e.extra_attrs or {}).get("claim")
                   or (e.extra_attrs or {}).get("method") == "grow_alias"
                   or (e.src.startswith(("话语_chatlog_", "行动_chatlog_"))
                       and e.relation == "涉及")]
    for e in grown_edges:
        kg._drop_edge_from_indexes(e)
    kg.edges = [e for e in kg.edges if e not in grown_edges]
    for t in targets:
        kg.nodes[t].activation = 0.0
    engine.reattach_graph(kg)
    engine.activate_from_inputs(seeds, [])
    engine.diffuse_from(seeds, steps=3)
    act_without = {t: float(kg.nodes[t].activation or 0) for t in targets}
    print(f"[probe] 回填后激活: "
          f"{json.dumps({k: round(v, 3) for k, v in act_with.items()}, ensure_ascii=False)}")
    print(f"[probe] 移除回填边后: "
          f"{json.dumps({k: round(v, 3) for k, v in act_without.items()}, ensure_ascii=False)}")
    used = any(act_with[t] > act_without.get(t, 0) + 1e-4 for t in targets)
    print(f"[probe] 新知识是否真被 spreading activation 使用: "
          f"{'YES' if used else 'NO'}")
    # 事实边回溯：从点亮人物沿事实边找关系
    for h in ("黄仁勋", "Jensen Huang"):
        if kg.get_node(h) is None:
            continue
        for e in kg.get_out_edges(h) + kg.get_in_edges(h):
            if (e.extra_attrs or {}).get("fact"):
                print(f"[probe] 事实 {h} -[{e.relation}]-> "
                      f"{e.dst if e.src == h else e.src}")
    ok = used
    print("[probe] M4 验收:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
