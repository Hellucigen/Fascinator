# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.3 — 独立核验机制验收（真实 subprocess）。

任务书 §三：核验机制用**真实本地 subprocess** 验证（零 LLM Token）：
真实修复/未修复/修错/环境坏 → 五态判定；核验结果与 Agent 声明分离；
核验通过才有资格计入独立核验成功样本。
运行：python tests/test_collab_m53_verification.py
"""
import json
import os
import sys
import tempfile

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.path.insert(0, _r)
sys.stdout.reconfigure(encoding="utf-8")

import collab_ab_runner as R                        # noqa: E402

FAILS = [0]
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILS[0] += 1


PRISTINE = {
    "calc1.py": "def sub(a: int, b: int) -> int:\n    return a + b\n",
    "test_calc1.py": "from calc1 import sub\n"
                     "assert sub(5, 2) == 3\n"
                     "assert sub(9, 4) == 5\n"
                     "print('ALL TESTS PASSED')\n"}
FIXED = {
    "calc1.py": "def sub(a: int, b: int) -> int:\n    return a - b\n",
    "test_calc1.py": PRISTINE["test_calc1.py"]}
WRONG = {
    "calc1.py": "def sub(a: int, b: int) -> int:\n    return a * b\n",
    "test_calc1.py": PRISTINE["test_calc1.py"]}
task = R.ABTask("p", "A", "修复 sub", dict(PRISTINE),
                ["test_calc1.py"], "ALL TESTS PASSED")
runner = R.ABRunner("v", tempfile.mkdtemp(prefix="m53v_"), [], ["C"],
                    "http://127.0.0.1:1", {})


def mkws(name, files):
    ws = tempfile.mkdtemp(prefix=f"m53v_{name}_")
    for fn, c in files.items():
        with open(os.path.join(ws, fn), "w", encoding="utf-8") as f:
            f.write(c)
    return ws


# 场景 1：Agent 真实修复 → 独立核验通过（唯一可计入成功样本）
r1 = runner.host_verify(task, mkws("fixed", FIXED))
check("1 真实修复 → verified_success（宿主独立运行）",
      r1["result"] == R.V_PASS and r1["exit_code"] == 0
      and r1["stdout"].strip().endswith("ALL TESTS PASSED"),
      json.dumps(r1)[:150])
# 场景 2：Agent 未修但声称成功 → agent_failed（核验独立于声明）
r2 = runner.host_verify(task, mkws("unfixed", PRISTINE))
check("2 未修+声称成功 → agent_failed（声明不构成证据）",
      r2["result"] == R.V_AGENT_FAIL and "AssertionError" in r2["stderr"])
# 场景 3：修错方向 → agent_failed
r3 = runner.host_verify(task, mkws("wrong", WRONG))
check("3 修错方向 → agent_failed（按行为不按意图）",
      r3["result"] == R.V_AGENT_FAIL and r3["changed_files"] == ["calc1.py"])
# 场景 4：测试环境坏（缺 test 文件）→ host_env_failed
r4 = runner.host_verify(task, mkws("broken", {"calc1.py":
                                              PRISTINE["calc1.py"]}))
check("4 测试文件缺失 → host_env_failed（不判 Agent 失败）",
      r4["result"] == R.V_HOST_ENV_FAIL)
# 场景 5：diff 修改清单
check("5 修改清单独立记录（未修=[] 修对=[calc1.py]）",
      r2["changed_files"] == [] and r1["changed_files"] == ["calc1.py"])
# 场景 6：核验证据完整字段（§三清单）
check("6 核验记录字段齐备（exit/stdout/stderr/changed/expected）",
      all(k in r1 for k in ("exit_code", "stdout", "stderr",
                            "changed_files", "expected", "result")))
# 场景 7：核验结果 → 画像写入的强证据资格（只有 V_PASS 可计入）
elig = {"verified_success" if r["result"] == R.V_PASS else "no_strong"
        for r in (r1, r2, r3, r4)}
check("7 仅 verified_success 具备强证据资格（其余不计独立核验）",
      elig == {"verified_success", "no_strong"}, str(elig))

print(f"\n{'ALL PASS' if not FAILS[0] else 'HAS FAILURES'} "
      f"({TOTAL[0] - FAILS[0]}/{TOTAL[0]})")
sys.exit(1 if FAILS[0] else 0)
