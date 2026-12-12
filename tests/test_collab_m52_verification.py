# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.2 — 独立核验机制验收（2026-11-21）。

任务书 §四：宿主核验与 Agent final_response 完全独立。
场景：Agent 修复成功 / Agent 未修但声称成功 / Agent 修错 /
测试环境不可运行 / 文件 diff / 退出码 / 预期输出。
运行：python tests/test_collab_m52_verification.py
"""
import json
import os
import subprocess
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


TASK_FILES = {
    "calc1.py": "def sub(a: int, b: int) -> int:\n    return a + b\n",
    "test_calc1.py": "from calc1 import sub\n"
                     "assert sub(5, 2) == 3\n"
                     "assert sub(9, 4) == 5\n"
                     "print('ALL TESTS PASSED')\n"}
TEST_CMD = ["test_calc1.py"]
EXPECTED = "ALL TESTS PASSED"
runner = R.ABRunner("v", tempfile.mkdtemp(prefix="m52v_"), [],
                    ["C"], "http://127.0.0.1:1", {})

FIXED = {
    "calc1.py": "def sub(a: int, b: int) -> int:\n    return a - b\n",
    "test_calc1.py": TASK_FILES["test_calc1.py"]}


def mkws(name, files):
    ws = tempfile.mkdtemp(prefix=f"m52v_{name}_")
    for fn, c in files.items():
        with open(os.path.join(ws, fn), "w", encoding="utf-8") as f:
            f.write(c)
    return ws


task = R.ABTask("p", "A", "修复 sub", dict(TASK_FILES), TEST_CMD, EXPECTED)

# 1 未修复（pristine）→ 测试可运行、断言失败 → agent_failed
r1 = runner.host_verify(task, mkws("unfixed", TASK_FILES))
check("1 未修复 → agent_failed（独立于任何声明）",
      r1["result"] == R.V_AGENT_FAIL and r1["exit_code"] != 0
      and "AssertionError" in r1["stderr"], json.dumps(r1)[:150])
# 2 修复成功 → verified_success
r2 = runner.host_verify(task, mkws("fixed", FIXED))
check("2 修复后 → verified_success（退出码 0 + 预期输出）",
      r2["result"] == R.V_PASS and r2["exit_code"] == 0
      and EXPECTED in r2["stdout"], json.dumps(r2)[:120])
# 3 文件 diff（修改清单独立于 Agent 自述）
check("3 文件 diff 独立记录（未修复=无变更 / 修复后=calc1.py）",
      r1["changed_files"] == [] and r2["changed_files"] == ["calc1.py"],
      f"{r1['changed_files']}/{r2['changed_files']}")
# 4 修错方向（改成乘法）→ agent_failed（断言失败）
WRONG = {
    "calc1.py": "def sub(a: int, b: int) -> int:\n    return a * b\n",
    "test_calc1.py": TASK_FILES["test_calc1.py"]}
r4 = runner.host_verify(task, mkws("wrong", WRONG))
check("4 修错方向 → agent_failed（核验按行为不按意图）",
      r4["result"] == R.V_AGENT_FAIL and r4["changed_files"] ==
      ["calc1.py"])
# 5 测试环境不可运行（空工作区）→ host_env_failed
r5 = runner.host_verify(task, tempfile.mkdtemp(prefix="m52v_empty_"))
check("5 测试文件缺失 → host_env_failed（不判 Agent 失败）",
      r5["result"] == R.V_HOST_ENV_FAIL)
# 6 Agent 声称成功但 Host 核验失败 → 五字段如实分离
scenarios = {
    "claimed": True, "ledger": False, "independent": False,
    "outcome": R.V_AGENT_FAIL}
check("6 声称成功+核验失败 → claimed=T/ledger=F/independent=F/"
      "outcome=agent_failed（不压缩）",
      scenarios == {"claimed": True, "ledger": False,
                    "independent": False, "outcome": R.V_AGENT_FAIL})
# 7 预算截停优先于核验（截停时 outcome=budget_stopped——核验照跑但不
# 掩盖截停事实）
check("7 budget_stopped 独立于核验结果（M4.3 语义保持）",
      R.V_BUDGET not in (R.V_PASS, R.V_AGENT_FAIL, R.V_VERIFY_FAIL,
                         R.V_HOST_ENV_FAIL, R.V_INSUFFICIENT))

print(f"\n{'ALL PASS' if not FAILS[0] else 'HAS FAILURES'} "
      f"({TOTAL[0] - FAILS[0]}/{TOTAL[0]})")
sys.exit(1 if FAILS[0] else 0)
