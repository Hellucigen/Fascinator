# -*- coding: utf-8 -*-
"""purge_stub_meta_20261215.py — 物理清除 规律间_* 桩节点及其两端边。

背景：2026-11-29 认识论治理只把 81,916 个污染 meta 打桩归档，节点与边
一个未删；本次按用户明确授权做“彻底”物理瘦身。

【红线】
  1. 必须先停掉 app.py 生产进程，脚本只操作落盘文件；
  2. 只读源文件；--install 才把新图 os.replace 到生产路径；
  3. 删除明细（节点+边完整记录）落独立归档，可无损回滚；
  4. 除 规律间_* 节点及两端边外，任何其他节点/边逐字节保留。

用法（FAS 停机后）：
  python scripts/purge_stub_meta_20261215.py --dry-run
  python scripts/purge_stub_meta_20261215.py --install
回滚：
  停进程 → cp data/backups/stub_purge_20261215/runtime_graph.before.json
  data/runtime_graph.json → 重启。
"""
import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GRAPH = os.path.join(ROOT, "data", "runtime_graph.json")
BACKUP_DIR = os.path.join(ROOT, "data", "backups", "stub_purge_20261215")
BEFORE = os.path.join(BACKUP_DIR, "runtime_graph.before.json")
PURGED = os.path.join(BACKUP_DIR, "runtime_graph.purged.json")
ARCHIVE = os.path.join(BACKUP_DIR, "purged_meta_records.json")
META_PREFIX = "规律间_"


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description="物理清除 规律间_* 桩节点及两端边")
    ap.add_argument("--install", action="store_true",
                    help="把新图原子替换到 data/runtime_graph.json（默认只生成副本）")
    ap.add_argument("--dry-run", action="store_true", help="只统计，不写文件")
    args = ap.parse_args()

    if not os.path.exists(BEFORE):
        print("[拒绝] 未找到停机前备份: %s" % BEFORE)
        return 2
    data = load(GRAPH)
    nodes = data.get("nodes") or []
    edges = data.get("edges") or []

    meta_ids = {str(n.get("id")) for n in nodes
                if str(n.get("id", "")).startswith(META_PREFIX)}
    if not meta_ids:
        print("[拒绝] 图中没有 %s 节点，无需执行" % META_PREFIX)
        return 2

    removed_nodes = [n for n in nodes if str(n.get("id")) in meta_ids]
    removed_edges = [e for e in edges
                     if str(e.get("src")) in meta_ids
                     or str(e.get("dst")) in meta_ids]
    kept_nodes = [n for n in nodes if str(n.get("id")) not in meta_ids]
    kept_nodes_ids = {str(n.get("id")) for n in kept_nodes}
    kept_edges = [e for e in edges
                  if str(e.get("src")) not in meta_ids
                  and str(e.get("dst")) not in meta_ids]

    assert len(removed_nodes) + len(kept_nodes) == len(nodes)
    assert len(removed_edges) + len(kept_edges) == len(edges)
    # 死校验：留下来的对象不得再引用任何被删节点
    for e in kept_edges:
        assert str(e.get("src")) in kept_nodes_ids, e
        assert str(e.get("dst")) in kept_nodes_ids, e
    for n in kept_nodes:
        assert META_PREFIX not in json.dumps(n, ensure_ascii=False), n.get("id")

    archived_by_label = {}
    for n in removed_nodes:
        key = (n.get("label"), bool((n.get("extra_attrs") or {}).get("archived")))
        archived_by_label[str(key)] = archived_by_label.get(str(key), 0) + 1

    print("== 物理清除预览 ==")
    print("  删除节点: %d / %d" % (len(removed_nodes), len(nodes)))
    print("  删除边  : %d / %d" % (len(removed_edges), len(edges)))
    print("  删除构成:", archived_by_label)
    print("  保留节点: %d  保留边: %d" % (len(kept_nodes), len(kept_edges)))
    print("  预计图文件: %.1f MB → %.1f MB" % (
        os.path.getsize(GRAPH) / 1048576.0,
        len(json.dumps({"nodes": kept_nodes, "edges": kept_edges},
                       ensure_ascii=False, separators=(",", ":")).encode("utf-8")) / 1048576.0))
    if args.dry_run:
        print("（dry-run：未写任何文件）")
        return 0

    os.makedirs(BACKUP_DIR, exist_ok=True)
    with open(ARCHIVE, "w", encoding="utf-8") as f:
        json.dump({"version": 1,
                   "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "reason": "user-authorized physical purge 2026-12-15",
                   "node_count": len(removed_nodes),
                   "edge_count": len(removed_edges),
                   "nodes": removed_nodes,
                   "edges": removed_edges},
                  f, ensure_ascii=False, separators=(",", ":"))
    new_data = {"nodes": kept_nodes, "edges": kept_edges}
    tmp = PURGED + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(new_data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, PURGED)
    print("  归档     : %s (%.1f MB)" % (
        ARCHIVE, os.path.getsize(ARCHIVE) / 1048576.0))
    print("  新图副本 : %s (%.1f MB)" % (
        PURGED, os.path.getsize(PURGED) / 1048576.0))

    if args.install:
        check = load(PURGED)
        assert len(check["nodes"]) == len(kept_nodes)
        assert len(check["edges"]) == len(kept_edges)
        staging = GRAPH + ".purge_staging"
        with open(staging, "wb") as f:
            f.write(open(PURGED, "rb").read())
        os.replace(staging, GRAPH)
        print("[安装] 已原子替换生产图: %s" % GRAPH)
    else:
        print("[未安装] 加 --install 才会替换生产图")
    return 0


if __name__ == "__main__":
    sys.exit(main())
