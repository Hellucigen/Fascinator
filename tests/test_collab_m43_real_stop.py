# -*- coding: utf-8 -*-
"""FAS Collaborative Work M4.3 — 真实超限中断验证（一次受控，2026-11-21）。

默认跳过；真跑需 FAS_M43_REAL=1 且真实 Agent Server 可达。
设计（任务书 M3）：极低 token 阈值（默认 1500——agent 首次 LLM 调用
的 system prompt ≈15K 即超限）→ 预算闸触发 → interrupt → **验证
会话真实离开 running**（不是只标记 budget_stopped）。
真实消耗 ≈ 一次首次调用（~15K tokens，受控最小成本）。
运行：python tests/test_collab_m43_real_stop.py   （无 FAS_M43_REAL=1 → SKIP）
"""
import json
import os
import sys
import tempfile
import time
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")

from agent_env import AgentTaskEnv
from collab_bridge import AgentServerClient, CollabConfig

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""), flush=True)
    if not cond:
        FAILURES.append(name)


REAL = os.environ.get("FAS_M43_REAL") == "1"
SERVER = os.environ.get("FAS_M43_SERVER", "http://127.0.0.1:8020")
CAP = int(os.environ.get("FAS_M43_CAP", "1500"))   # 极低阈值（受控）
if not REAL:
    print("SKIP — set FAS_M43_REAL=1 且启动真实 OpenHands Agent Server 后运行")
    sys.exit(0)

cli = AgentServerClient(CollabConfig(
    base_url=SERVER,
    server_root=os.environ.get("FAS_M43_SERVER_ROOT",
                               "E:/Project/FAS-Companion/workspace")))
if not cli.ping():
    print(f"SKIP — 真实 Agent Server 不可达：{SERVER}")
    sys.exit(0)
print(f"REAL RUN — server {SERVER} ok, cap={CAP} tokens", flush=True)

_secret = json.load(open(os.path.join(_r, "data", "llm_secret.json"),
                         encoding="utf-8"))
AGENT_SETTINGS = {"agent_kind": "openhands", "llm": {
    "model": "openai/qwen3.8-flash",
    "base_url": "https://maas.qianwenaiapi.com/compatible-mode/v1",
    "api_key": _secret["api_key"], "usage_id": "fas-m43",
    "temperature": 0.1, "max_output_tokens": 100}}

WS = tempfile.mkdtemp(prefix="m43_real_")
env = AgentTaskEnv(cli, "委派任务：运行 echo hello 并报告输出。", WS,
                   poll_deadline_s=60.0, poll_interval_s=2.0,
                   agent_settings=AGENT_SETTINGS,
                   max_tokens_per_run=CAP)

# 提交（真实创建会话 + 自动开跑）
r_sub = env.execute({"name": "submit_agent_task", "args": {}})
check("S1 提交成功（真实会话创建）", r_sub.get("ok") is True, str(r_sub))
cid = env.conversation_id
print(f"    conversation={cid}", flush=True)

# 等待预算闸触发（agent 首次调用 ~15K tokens > 1500）
t0 = time.time()
r_await = None
for _ in range(30):
    r_await = env.execute({"name": "await_agent_result", "args": {}})
    if not r_await["ok"] and "budget" in r_await["reason"]:
        break
    time.sleep(1.0)
dur = time.time() - t0
print(f"    await={r_await} ({dur:.0f}s)", flush=True)
check("S2 预算闸真实触发（budget_tokens_exceeded）",
      r_await is not None and not r_await["ok"]
      and "budget_tokens_exceeded" in r_await["reason"], str(r_await))
check("S3 interrupt 得到验证（未出现 unconfirmed）",
      r_await is not None and "interrupt_unconfirmed"
      not in r_await["reason"], str(r_await))

# 独立复核：会话状态真实离开 running（server 端，非本地标记）
time.sleep(2.0)
info = cli.get_conversation(cid)
state = AgentServerClient.conv_state(info)
check("S4 会话真实停止（server 端 execution_status ≠ running）",
      state in ("paused", "idle", "finished", "error", "stuck"),
      f"state={state}")
check("S5 budget_stopped 本地终局（重试被拒）",
      env.execute({"name": "await_agent_result", "args": {}})
      == {"ok": False, "reason": "budget_tokens_exceeded"})
u = cli.get_usage(cid)
check("S6 用量真实记录且超限被截住（tokens > cap，但未失控增长）",
      u is not None and u["total_tokens"] >= CAP
      and u["total_tokens"] < CAP * 20,
      f"tokens={u and u.get('total_tokens')} cap={CAP}")

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})", flush=True)
sys.exit(1 if FAILURES else 0)
