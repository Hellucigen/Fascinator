# -*- coding: utf-8 -*-
"""部署前五件备份（pre_expression_repair）。
教训固化（11-19 部署事故）：先 import 全部依赖再循环，复验读到字节>0。
运行中补齐窗口：copy2 + 可读验证；activities/chat_log 用 tmp+replace 原子写。
零 LLM 零记忆修改，只读生产数据文件。"""
import os, sys, json, shutil, time

sys.stdout.reconfigure(encoding="utf-8")

REPO = r"E:\Project\Repositories\Fascinator"
TS = time.strftime("%Y%m%d_%H%M%S")
DEST = os.path.join(REPO, "data", "backups", f"pre_expression_repair_{TS}")
os.makedirs(DEST, exist_ok=True)

FILES = [
    "data/runtime_graph.json",
    "data/activities_state.json",
    "data/living_ledger.json",
    "data/chat_log.json",
    "data/config_overlay.json",
]

results = []
for rel in FILES:
    src = os.path.join(REPO, rel)
    if not os.path.isfile(src):
        results.append((rel, "MISSING", 0))
        continue
    dst = os.path.join(DEST, os.path.basename(rel))
    tmp = dst + ".tmp"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)
    size = os.path.getsize(dst)
    ok = size > 0
    if rel.endswith(".json") and ok:
        try:
            json.load(open(dst, encoding="utf-8"))
        except Exception as e:
            ok = False
            print(f"  [WARN] {rel} 复验解析失败: {e}")
    results.append((rel, "OK" if ok else "VERIFY_FAIL", size))

print(f"备份目录: {DEST}")
for rel, st, size in results:
    print(f"  {st:12} {size:>10,} B  {rel}")
bad = [r for r in results if r[1] not in ("OK", "MISSING")]
print("ALL OK" if not bad else f"HAS FAILURES: {bad}")
sys.exit(0 if not bad else 1)
