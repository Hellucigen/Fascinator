# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.1 — 真实 A/B 验证脚本（闸门默认关）。

任务书 §四：真实执行框架已就绪，但 **M5.1 未获 Token 授权**——
本脚本默认 SKIP；需要明确授权后才可运行（FAS_M51_REAL=1）。

运行前提（授权后）：
  1. 真实 OpenHands Server + Qwen MaaS（M4.1 验证配置）
  2. M4.4 默认预算与 M4.3 预算保护**不得关闭**
  3. 每组 N 次受控试验（建议 N=3 起步），任务=隔离 tmp 工作区的
     Python 测试修复（可独立核验、低风险）
  4. Control=无画像；Treatment=画像→profile_guidance 追加验证要求
  5. 全程记录：组别/collaborator_id/category/初始画像快照/brief/
     实际指导/终态/独立核验/tokens/时长

指标（§四）：verified_success_rate（主）、unresolved_rate、
claim_evidence_gap_rate、guidance adoption（执行级）、token_total、
duration。小样本不做显著性声明。
"""
import os
import sys

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")

if os.environ.get("FAS_M51_REAL") != "1":
    print("SKIP — 真实 A/B 需明确 Token 授权（FAS_M51_REAL=1）。"
          "M5.1 任务书未授权，框架就绪、不消耗。")
    sys.exit(0)

# 授权后的执行路径（与 M4.2 real_run 同构：真实 Server+Qwen、
# 默认预算闸 on、M3.4 证据链、E1 核对式 fact 采集）。
# 实现要点：
#   for group in ("control", "treatment"):
#       kg = KnowledgeGraph() if group == "control" else profile_kg
#       ctx = mk_ctx(...); res = TLH.propose_goal(...)   # 画像差异
#       TLH.handle("批准任务", ctx); drive_to_terminal(...)
#       host_verify(ws)                                   # 独立核验
#       cli.get_usage(cid)                                # 资源观测
#       记录 → experiments.json
# （详细实现与 M4.2 tests/test_collab_m42_real_run.py 同构，授权后补全）
print("授权后执行路径已注释说明——本脚本按闸门设计停止于消耗前。")
sys.exit(0)
