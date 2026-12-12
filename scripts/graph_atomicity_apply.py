# -*- coding: utf-8 -*-
"""图谱原子化安全执行器（FAS 停止时运行）。

  python scripts/graph_atomicity_apply.py            # dry-run（默认）
  python scripts/graph_atomicity_apply.py --apply    # 落盘

流程：核验 FAS 已停 → 强制备份 → 加载 → 审计 → 逐项处置（幂等）→
compact 写回 → 打印前后对比。绝不触碰 时点_*/PTCG 节点。
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "FAS-Cognitive"))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8")

GRAPH = os.path.join(ROOT, "data", "runtime_graph.json")
BACKUP_DIR = os.path.join(ROOT, "data", "backups")


def fas_running() -> bool:
    import subprocess
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
         "Where-Object { $_.CommandLine -match 'app.py' }).Count"],
        capture_output=True, text=True).stdout.strip()
    try:
        return int(out or "0") > 0
    except ValueError:
        return True                                  # 判不了→按在跑处理


def main(apply: bool):
    if fas_running():
        print("[ABORT] 检测到 FAS (python app.py) 在运行——图手术必须停机执行。")
        sys.exit(2)
    ts = time.strftime("%Y%m%d_%H%M%S")
    os.makedirs(BACKUP_DIR, exist_ok=True)
    bak = os.path.join(BACKUP_DIR, f"runtime_graph_{ts}.json")
    with open(GRAPH, "rb") as f:
        raw = f.read()
    with open(bak, "wb") as f:
        f.write(raw)
    print(f"[备份] {GRAPH} → {bak} ({len(raw)//1024} KB)")

    from graph_model import KnowledgeGraph
    kg = KnowledgeGraph.load(GRAPH)
    n0, e0 = len(kg.nodes), sum(len(v) for v in kg._out_index.values())

    import graph_atomicity as GA
    plans = GA.audit_semantic_nodes(kg)
    by_kind = {}
    for p in plans:
        by_kind.setdefault(p["kind"], []).append(p)
    print(f"[审计] 语义非原子候选 {len(plans)}："
          + "，".join(f"{k}×{len(v)}" for k, v in by_kind.items()))
    for p in plans:
        print(f"  [{p['kind']}] {p['id'][:44]} — {p['detail']}")

    if not apply:
        print("\n[dry-run] 未落盘。确认清单后加 --apply 执行。")
        return

    print("\n[执行]")
    for p in plans:
        print("  ", GA.apply_plan(kg, p))
    kg.save(GRAPH)
    n1 = len(kg.nodes)
    e1 = sum(len(v) for v in kg._out_index.values())
    print(f"\n[对比] 节点 {n0} → {n1}（原子化新增 {n1-n0}）｜ "
          f"边 {e0} → {e1}")
    print(f"[幂等] 再次运行本脚本应报 0 候选。备份可回滚：{bak}")


if __name__ == "__main__":
    main(apply="--apply" in sys.argv)
