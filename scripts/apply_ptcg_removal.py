# -*- coding: utf-8 -*-
"""apply_ptcg_removal.py — PTCG 出库 C2 收尾脚本（硬校验版）。

⚠️ 只能在这些条件全部满足时运行：
  1. docs/audits/ 存在 B 会话完成报告 HARU_GRAPH_ATOMICITY_*.md（硬校验）；
  2. FAS 处于停止状态（无 python app.py 进程，脚本自检）；
  3. data/ptcg_deletion_manifest.json 与当前 runtime_graph.json 的
     digest 一致（B 改过图则拒绝——须回 C1 重新导出刷新清单）。

步骤：备份 → 读清单 → 逐 id 删除（节点+两端边，等价
graph_model.remove_node 语义）→ 落盘 → 统计。幂等：清单中已不在图的
id 跳过。B 改过名的 PTCG id 记 missing 报告，绝不猜测。

运行：E:/Miniforge.envs/Fascinator/python.exe scripts/apply_ptcg_removal.py
"""
import glob
import hashlib
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GRAPH = os.path.join(ROOT, "data", "runtime_graph.json")
MANIFEST = os.path.join(ROOT, "data", "ptcg_deletion_manifest.json")
BACKUP_DIR = os.path.join(ROOT, "data", "backups")


def fail(msg):
    print("[C2-拒绝]", msg)
    sys.exit(1)


def main():
    # ── 硬校验 1：B 的完成报告在场 ──
    reports = glob.glob(os.path.join(
        ROOT, "docs", "audits", "HARU_GRAPH_ATOMICITY_*.md"))
    if not reports:
        fail("未找到 B 会话完成报告 HARU_GRAPH_ATOMICITY_*.md —— "
             "任务 B（节点原子化拆分）仍在运行或未交付。C2 必须等它完成后"
             "再执行（并发契约：B 拥有 runtime_graph.json 写入权）。")
    print("[C2] B 完成报告在场:", os.path.basename(reports[-1]))

    # ── 硬校验 2：FAS 停止（fail-closed：查不到/查失败=拒绝）──
    try:
        import subprocess
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" "
             "| Where-Object { $_.CommandLine -match 'app.py' }).Count"],
            capture_output=True, text=True, timeout=30)
        val = (out.stdout or "").strip()
        # 2026-11-12 实修：上一版查询异常时静默放行（out 非数字直接跳过
        # fail 分支）——FAS-A 活着被放行，删除后 15 秒内被其自动保存整体
        # 回滚。改为 fail-closed：任何无法确认为 0 的情况一律拒绝。
        if out.returncode != 0 or not val.isdigit() or int(val) != 0:
            fail(f"无法确认 FAS 已停止（rc={out.returncode}, "
                 f"count={val!r}）——fail-closed 拒绝执行。")
    except Exception as e:                        # noqa: BLE001
        fail(f"无法确认 FAS 进程状态: {e!r}")
    print("[C2] FAS 停止状态确认 ✓")

    # ── 硬校验 3：清单与当前图 digest 一致 ──
    if not os.path.exists(MANIFEST):
        fail("删除清单不存在——先跑 C1 导出。")
    man = json.load(open(MANIFEST, encoding="utf-8"))
    raw = open(GRAPH, "rb").read()
    digest_now = hashlib.md5(raw).hexdigest()
    if digest_now != man.get("graph_digest_at_export"):
        fail(f"图已变化（清单 digest {str(man.get('graph_digest_at_export'))[:12]}"
             f" ≠ 当前 {digest_now[:12]}）——B 或运行期写入已发生，"
             "回 C1 重新导出刷新清单后再来。")
    print("[C2] 图 digest 与清单一致 ✓")

    # ── 备份 ──
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak = os.path.join(BACKUP_DIR, f"runtime_graph_pre_ptcg_removal_{ts}.json")
    with open(bak, "wb") as f:
        f.write(raw)
    print(f"[C2] 已备份 → {os.path.basename(bak)} "
          f"({len(raw)//1024//1024} MB)")

    # ── 删除（按精确 id；模拟 graph_model.remove_node 语义）──
    d = json.loads(raw.decode("utf-8"))
    nodes = d.get("nodes") or []
    edges = d.get("edges") or []
    targets = set(man.get("node_ids") or [])
    kept_nodes = [n for n in nodes if str(n.get("id")) not in targets]
    removed_nodes = len(nodes) - len(kept_nodes)
    missing = sorted(targets - {str(n.get("id")) for n in nodes})
    kept_edges = [e for e in edges
                  if str(e.get("src")) not in targets
                  and str(e.get("dst")) not in targets]
    removed_edges = len(edges) - len(kept_edges)

    d["nodes"] = kept_nodes
    d["edges"] = kept_edges
    with open(GRAPH, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))

    print(f"[C2] 完成：删除节点 {removed_nodes}/{man.get('node_count')}，"
          f"删除两端边 {removed_edges}/{man.get('edge_count')}")
    if missing:
        print(f"[C2] missing（B 动过的 id，按契约不应发生，已跳过）: "
              f"{missing[:10]}{'…' if len(missing) > 10 else ''}")
    print("[C2] 下一步：重启 FAS → embedding refresh 自动检测漂移重建索引"
          "（死向量随既有机制清除）→ 验证 graph 200 + ptcg_store 抽卡 + "
          "FAISS top5 无 PTCG 条目。")


if __name__ == "__main__":
    main()
