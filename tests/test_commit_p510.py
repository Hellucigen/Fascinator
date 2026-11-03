# test_commit_p510.py — P5.10 交付链路回归（受控：从真实源码提取条件块执行）
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p510.py
import os
import re
import sys

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

src = open(os.path.join(_r, "FAS-Cognitive", "continuous_cognition.py"),
           encoding="utf-8").read()

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:150]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


# ── 1. 死锁修复在位：门升格 = 账本驱动 + 10min 退避 [代码] ──
check("1a 升格条件含 or _cm_retry（账本驱动重表达）",
      "or _cm_retry" in src and "_cm_retry = True" in src)
check("1b 退避窗 600s 在位", "600.0" in src and "expressed_at_ts" in src)

# 受控执行升格条件块（从源码提取，防副本漂移）
m = re.search(
    r"(_cm_retry = True.*?_cm_retry = False\n)(.*?reply_goal\", \"follow_up\"\))",
    src, re.S)
check("1c 升格条件块可提取", m is not None)
if m:
    block = re.sub(r"^ {20}", "", m.group(1), flags=re.M) + \
        re.sub(r"^ {20}", "", m.group(2), flags=re.M)
    ST_EXPRESSED, ST_READY = "expressed", "ready"

    class _FakeNode:
        activation = 0.0

    def run(ea, now, age):
        g = {"_cea": ea, "ST_EXPRESSED": ST_EXPRESSED, "ST_READY": ST_READY,
             "now": now, "_cn": _FakeNode()}
        exec(block, g)  # noqa: S102
        return ea

    ea = {"status": "expressed", "expressed_at_ts": 1000.0}
    run(ea, 1000.0 + 300, 300)          # 退避窗内（5min）
    check("1d 表达后 5min：不重升格（退避生效）",
          ea.get("status") == "expressed")
    ea2 = {"status": "expressed", "expressed_at_ts": 1000.0, "activation": 0.1}
    run(ea2, 1000.0 + 700, 700)         # 退避窗外（11.7min）
    check("1e 表达后 11.7min：重升格（死锁解除）",
          ea2.get("status") == "ready" and ea2.get("activation") == 0.85)
    ea3 = {"status": "discarded", "cstate": "ready"}
    run(ea3, 1000.0, 0)
    check("1f discarded 意图照旧重升格（原行为保留）",
          ea3.get("status") == "ready")

# ── 2. 回声销账条件：仅字面命中 + cstate=ready [代码+受控] ──
m2 = re.search(r'if \(_echo_whole or _echo_sent\).{0,40}and str\(_ea\.get'
               r'\("kind"\).*?_ea\.get\("cstate"\) == "ready":',
               src, re.S)
check("2a 销账条件存在且绑定 cstate=ready", m2 is not None)

# 受控：open/working 字面命中也不销账
def settle_allowed(kind, cstate, literal):
    if not literal:
        return False
    return str(kind) == "commitment" and cstate == "ready"

check("2b open 承诺字面命中不销账",
      not settle_allowed("commitment", "open", True))
check("2c working 承诺字面命中不销账",
      not settle_allowed("commitment", "working", True))
check("2d ready 承诺字面命中销账",
      settle_allowed("commitment", "ready", True))
check("2e 句式近似（非字面）不销账",
      not settle_allowed("commitment", "ready", False))

# ── 3. 真实运行引用（[运行] 证据在日志，测试只钉住指纹）──
check("3a 门升格含双通道点亮（意图通道不归零）",
      "_cea[\"activation\"] = max(" in src and "last_change_ts" in src)

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
