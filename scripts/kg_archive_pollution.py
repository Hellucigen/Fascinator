# -*- coding: utf-8 -*-
"""kg_archive_pollution.py — 归纳污染隔离工具（阶段F，2026-11-29）。

【红线】本工具**永不修改输入文件**。分析只读；--apply 只写显式给出的
--out 输出路径（新文件）。生产数据直接执行迁移必须由用户另行明确授权。

功能：
  1. 默认 analyze：统计 规律间_*（meta_link）节点与"涉及"边的规模、
     占比、见证边结构（P5.19 审计方法论：先还原事实再动数据）。
  2. --apply：产出一份**隔离后的图谱副本**（新文件）：
     · meta_link 节点降为"桩节点"（同 id 保留、weight=0.05、
       extra_attrs.archived=True、statement 留 40 字）——图引用完整性
       不破坏（所有"涉及"边保留），扩散经桩节点时几乎无能量传递；
     · 全量归档明细写 <out>.archive.json（statement/pair/evidence 等完整
       attrs 保留，可回溯、可恢复）。
     · 幂等：已是桩的节点跳过。

用法：
  python scripts/kg_archive_pollution.py --in data/runtime_graph.json
  python scripts/kg_archive_pollution.py --in <副本> --apply --out data/runtime_graph.archived.json
"""
import argparse
import json
import os
import sys
import time

META_PREFIX = "规律间_"
STUB_WEIGHT = 0.05
STUB_KEEP_KEYS = ("statement", "pair", "bases", "subtype", "epistemic",
                  "created", "source", "claim", "archived", "archived_from")


def load_graph(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def analyze(data):
    nodes = data.get("nodes") or []
    edges = data.get("edges") or []
    meta_nodes = [n for n in nodes
                  if str(n.get("id", "")).startswith(META_PREFIX)]
    meta_ids = {n["id"] for n in meta_nodes}
    # "涉及"边分类：见证边（经历→规律）与元边（规律↔规律）
    witness_edges = 0
    meta_meta_edges = 0
    involved_total = 0
    for e in edges:
        if str(e.get("relation")) != "涉及":
            continue
        involved_total += 1
        s, d = str(e.get("src")), str(e.get("dst"))
        if s in meta_ids or d in meta_ids:
            if s in meta_ids and d in meta_ids:
                meta_meta_edges += 1
            else:
                witness_edges += 1
    superseded = sum(1 for n in meta_nodes
                     if (n.get("extra_attrs") or {}).get("epistemic")
                     == "superseded")
    already_stub = sum(1 for n in meta_nodes
                       if (n.get("extra_attrs") or {}).get("archived"))
    return {
        "nodes_total": len(nodes),
        "edges_total": len(edges),
        "meta_nodes": len(meta_nodes),
        "meta_superseded": superseded,
        "meta_already_stub": already_stub,
        "involved_total": involved_total,
        "meta_witness_edges": witness_edges,
        "meta_meta_edges": meta_meta_edges,
        "meta_ids": sorted(meta_ids),
        "meta_node_list": meta_nodes,
    }


def apply_stub(data, archive_path):
    """产出隔离副本：meta 节点 → 桩（不删边、不删节点，引用完整）。
    返回 (stubbed, entries, meta_ids)——meta_ids 供 faiss 向量清除。"""
    rep = analyze(data)
    stubbed = 0
    archive_entries = []
    meta_ids = set(rep["meta_ids"])
    for n in data.get("nodes") or []:
        if not str(n.get("id", "")).startswith(META_PREFIX):
            continue
        ea = n.get("extra_attrs") or {}
        if ea.get("archived"):
            continue                     # 幂等
        archive_entries.append({"id": n.get("id"),
                                "extra_attrs": ea,
                                "weight": n.get("weight"),
                                "label": n.get("label"),
                                "graph_space": n.get("graph_space")})
        new_ea = {k: ea.get(k) for k in STUB_KEEP_KEYS if ea.get(k) is not None}
        new_ea["archived"] = True
        new_ea["archived_ts"] = time.strftime("%Y/%m/%d %H:%M:%S")
        st = str(ea.get("statement") or "")[:40]
        new_ea["statement"] = st
        new_ea["value"] = st
        new_ea["evidence"] = (ea.get("evidence") or [])[:3]
        n["extra_attrs"] = new_ea
        n["weight"] = STUB_WEIGHT
        n["activation"] = 0.0
        n["label"] = "infrastructure"
        stubbed += 1
    with open(archive_path, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "stubbed": stubbed,
                   "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "entries": archive_entries}, f, ensure_ascii=False, indent=1)
    return stubbed, len(archive_entries), meta_ids


def isolate_faiss(faiss_dir: str, out_dir: str, meta_ids: set):
    """从 FAISS 索引中移除被隔离节点的全部向量（IDMap2 真删除），
    写到 out_dir（新目录，绝不触碰输入）。meta(node2ids/node_sig) 同步裁剪。"""
    import faiss
    import numpy as np
    idx_path = os.path.join(faiss_dir, "faiss.index")
    meta_path = os.path.join(faiss_dir, "index_meta.json")
    index = faiss.read_index(idx_path)
    with open(meta_path, encoding="utf-8") as f:
        meta = json.load(f)
    node2ids = meta.get("node2ids") or {}
    remove_internal = []
    removed_nodes = 0
    for nid in meta_ids:
        ids = node2ids.get(nid)
        if not ids:
            continue
        remove_internal.extend(int(i) for i in ids)
        node2ids.pop(nid, None)
        removed_nodes += 1
    sig = meta.get("node_sig") or {}
    for nid in meta_ids:
        sig.pop(nid, None)
    n_before = int(index.ntotal)
    if remove_internal:
        sel = np.array(sorted(set(remove_internal)), dtype=np.int64)
        index.remove_ids(sel)
    os.makedirs(out_dir, exist_ok=True)
    faiss.write_index(index, os.path.join(out_dir, "faiss.index"))
    new_meta = {"version": meta.get("version", 2),
                "next_id": meta.get("next_id", 0),
                "total": int(index.ntotal),
                "node2ids": node2ids,
                "node_sig": sig}
    with open(os.path.join(out_dir, "index_meta.json"), "w",
              encoding="utf-8") as f:
        json.dump(new_meta, f, ensure_ascii=False)
    return n_before, int(index.ntotal), removed_nodes


def main():
    ap = argparse.ArgumentParser(description="归纳污染隔离工具（只读/写显式输出）")
    ap.add_argument("--in", dest="src", required=True, help="输入图谱 JSON（只读）")
    ap.add_argument("--apply", action="store_true", help="执行隔离（需 --out）")
    ap.add_argument("--out", default=None, help="隔离副本输出路径（--apply 必填）")
    ap.add_argument("--archive", default=None, help="归档明细输出路径（默认 <out>.archive.json）")
    ap.add_argument("--faiss-dir", default=None, help="输入 faiss 目录（只读，配合 --apply）")
    ap.add_argument("--faiss-out", default=None, help="隔离后索引输出目录")
    args = ap.parse_args()

    if not os.path.exists(args.src):
        print(f"输入不存在: {args.src}")
        return 2
    if args.apply and (not args.out or os.path.abspath(args.out) ==
                       os.path.abspath(args.src)):
        print("--apply 需要一个不同于输入的 --out 路径（本工具永不改写输入）")
        return 2

    data = load_graph(args.src)
    rep = analyze(data)
    print("== 归纳污染分析 ==")
    print(f"  节点总数: {rep['nodes_total']}  边总数: {rep['edges_total']}")
    print(f"  规律间(meta_link)节点: {rep['meta_nodes']}"
          f"（其中 superseded {rep['meta_superseded']}，已是桩 {rep['meta_already_stub']}）")
    print(f"  涉及边总数: {rep['involved_total']}"
          f"（见证边 {rep['meta_witness_edges']} + 元边 {rep['meta_meta_edges']}"
          f" + 其他 {rep['involved_total'] - rep['meta_witness_edges'] - rep['meta_meta_edges']}）")
    share = (rep["meta_nodes"] / max(1, rep["nodes_total"])) * 100
    print(f"  污染占比: 节点 {share:.1f}%")

    if args.apply:
        out = args.out
        archive_path = args.archive or (out + ".archive.json")
        stubbed, entries, meta_ids = apply_stub(data, archive_path)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        print(f"== 隔离完成 ==")
        print(f"  打桩节点: {stubbed}（输出副本 {out}）")
        print(f"  归档明细: {entries} 条 → {archive_path}")
        if args.faiss_dir:
            if not args.faiss_out:
                print("--faiss-dir 需要 --faiss-out（新目录，不触碰输入索引）")
                return 2
            n0, n1, rn = isolate_faiss(args.faiss_dir, args.faiss_out, set(meta_ids))
            print(f"  FAISS: {n0} → {n1} 向量（移除 {n0-n1}，涉及 {rn} 个被隔离节点）"
                  f" → {args.faiss_out}")
        print(f"  输入文件未改动: {args.src}")
    else:
        print("（只读分析——加 --apply --out <新文件> 生成隔离副本）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
