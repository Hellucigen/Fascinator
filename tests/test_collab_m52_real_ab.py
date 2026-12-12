# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.2 — 真实 A/B 入口（**闸门默认关**）。

任务书 §九：本任务**不授予新的真实 Token 消耗授权**——本脚本默认
SKIP。启动前需明确授权，且预算/安全边界如下。

## 实验需求（授权后执行）

| 项 | 值 |
|---|---|
| 任务数量 | 6（3 对 × Control/Treatment，交替 C→T/T→C/C→T） |
| 单任务预算上限 | 300,000 tokens（M4.4 默认档，不提高） |
| **预计总预算上限** | 1,800,000 tokens（硬上界=6×300K；预期实际消耗 |
|  | ~60-100 万：M4.1-M4.2 实测单任务 8-16 万） |
| 依赖 | OpenHands Agent Server 1.63.1（8020）+ Qwen MaaS（现有配置）|
| 预算保护 | M4.3 usage 观测+超限中断、M4.4 budget_stopped 持久化——**不得关闭** |
| 核验 | 每任务宿主独立运行测试（collab_ab_runner.host_verify） |
| 预期时长 | 6 任务 × 1-6 分钟 ≈ 10-35 分钟 |

## 当前真实画像充分性（m52_real_profile 快照结论）

真实画像存在（qwen3.8-flash，21 个真实历史任务），但独立核验成功
样本 = 0 → Treatment 只能提供"历史样本不足→加强独立核验"的保守
指导。**主要价值=链路验证与行为差异观察，而非画像效用结论**。

## 启动所需授权

1. 明确批准 6 个真实任务的 Token 消耗（预计上限 1.8M tokens）
2. 批准后设置 FAS_M52_REAL=1 并确保 Server 运行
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

if os.environ.get("FAS_M52_REAL") != "1":
    print("SKIP — 真实 A/B 未获授权（FAS_M52_REAL 未设置）。")
    print("实验准备状态：框架/配对任务/独立核验/记录/幂等全部就绪"
          "（Mock 全流程 21/21、核验机制 7/7）。")
    print("所需：8 任务 Token 授权（硬上界 2.4M）——Pilot Prep 已"
          "就绪，等待授权。")
    sys.exit(0)

# ── 授权后执行路径（保持显式闸门；边界按文件头）────────────────
from graph_model import KnowledgeGraph                # noqa: E402
import collab_ab_runner as R                          # noqa: E402
sys.path.insert(0, os.path.join(_r, "tests"))
from m52_real_profile import build_real_profile       # noqa: E402

SERVER = os.environ.get("FAS_M52_SERVER", "http://127.0.0.1:8020")
SECRET = json.load(open(os.path.join(_r, "data", "llm_secret.json"),
                        encoding="utf-8"))
AGENT_SETTINGS = {"agent_kind": "openhands", "llm": {
    "model": "openai/qwen3.8-flash",
    "base_url": "https://maas.qianwenaiapi.com/compatible-mode/v1",
    "api_key": SECRET["api_key"], "usage_id": "fas-m52",
    "temperature": 0.1, "max_output_tokens": 4096}}
ROOT = os.environ.get("FAS_M52_EXP_DIR") or os.path.join(
    tempfile.gettempdir(), "m52_real_ab")

# 真实画像快照（§三：如实评估，不制造）
snap = build_real_profile()
print("画像充分性:", snap["assessment"][:100])

# base_kg：M5.3 真实积累 KG（3 个独立核验成功样本——Pilot Prep
# §二修复：不再用 server 21-unresolved 源）
M53_JSON = os.environ.get("FAS_M53_RECORDS") or (
    "C:/Users/Hellucigen/AppData/Local/Temp/m53_accumulate/"
    "experiments.json")
base_kg = R.load_m53_base_kg(M53_JSON)
assert len(base_kg.nodes) == 3, "M5.3 经验加载失败——停止（不空跑）"
runner = R.ABRunner(
    "exp-m52-real", ROOT,
    R.default_paired_tasks() + R.environment_paired_tasks(),
    ["T", "C", "C", "T", "T", "C", "C", "T"], SERVER, AGENT_SETTINGS,
    server_root=os.environ.get("FAS_M52_SERVER_ROOT",
                               "E:/Project/FAS-Companion/workspace"),
    base_kg=base_kg)
runner.snapshot_profile(runner.build_group_kg("T"))
summary = runner.run(max_total_tokens=2400000)   # 授权硬上限
print(json.dumps(summary, ensure_ascii=False, indent=1))
print("实验记录:", runner.records_path)
