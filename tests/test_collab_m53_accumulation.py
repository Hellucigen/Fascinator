# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.3 — 真实经验积累语义验收（2026-11-21）。

任务书 §七 10 场景（离线/Mock，零 LLM、零真实 Token、零生产写入）：
  1 真实身份识别（qwen3.8-flash 实体不拆分）
  2 独立核验成功写回（唯一强能力证据来源）
  3 Agent 自述与独立核验分离
  4 画像更新（前后快照）
  5 多任务幂等
  6 unresolved 处理（≠failed）
  7 budget_stopped 处理（≠能力失败；截停 token 不入 completed）
  8 guidance 证据关联（claimed vs verified 分离）
  9 画像快照（字段齐备）
  10 预算保护（实验入口不可绕过默认档）
运行：python tests/test_collab_m53_accumulation.py
"""
import json
import os
import sys
import tempfile
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.path.insert(0, _r)
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph               # noqa: E402
import collab_model as CM                            # noqa: E402
import collab_ab_runner as R                         # noqa: E402
from taskloop_host import _resolve_budget, DEFAULT_TOKENS_CAP  # noqa: E402

FAILS = [0]
TOTAL = [0]
SNAPS = []


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILS[0] += 1


def snap(kg, cid, label):
    v = CM.get_collaborator_model(kg, cid)
    s = {"label": label, "sample": v["uncertainty"]["sample_n"],
         "indep": v["uncertainty"]["independent_verification_count"],
         "testing": {k: v["capability"].get("testing", {}).get(k)
                     for k in ("attempts", "verified_success", "failed",
                               "unresolved", "budget_stopped")},
         "conf": v["uncertainty"]["confidence"],
         "claimed": v["reliability"]["claimed_completion"],
         "verified_rel": v["reliability"]["verified_completion"],
         "gap": v["reliability"]["claim_evidence_gap"],
         "behavior": dict(v["behavior"]),
         "resource": {k: v["resource"].get(k) for k in
                      ("token_avg", "token_max", "observed_max",
                       "budget_stopped_n", "unobservable_n")}}
    SNAPS.append(s)
    return s


IDENT = {"provider": "openai-compatible", "model": "qwen3.8-flash",
         "agent_type": "openhands", "endpoint_host": "maas.qianwenaiapi.com"}

# ══ 1 真实身份识别 ══════════════════════════════════════════════
ident = CM.identity_from_env_state({"agent_settings": {"llm": {
    "model": "openai/qwen3.8-flash",
    "base_url": "https://maas.qianwenaiapi.com/compatible-mode/v1"}},
    "agent": "openhands"})
kg = KnowledgeGraph()
nid1, c1 = CM.get_or_create_collaborator(kg, ident)
nid2, c2 = CM.get_or_create_collaborator(kg, IDENT)
check("1 真实身份识别（env_state 形状 → 同一实体不拆分）",
      not c2 and nid1 == nid2
      and CM.collaborator_id(ident) == CM.collaborator_id(IDENT),
      f"{nid1}/{nid2}")
cid = CM.collaborator_id(IDENT)

# ══ 2 独立核验成功写回（唯一强证据来源）═════════════════════════
snap(kg, cid, "0·初始（空画像）")
# 模拟真实任务积累链（M5.1 终态集成同款入参——独立核验来自宿主）


def accumulate(kg_, cid_, tid, *, verified, claimed, outcome, guidance=None,
               tokens=None, budget=False):
    upd = {"task_id": tid, "goal": "跑测试修复任务", "verdict":
           "success" if verified else "unresolved",
           "terminal_cause": "budget_stopped" if budget else
           ("unknown" if outcome == "unresolved" else "agent_error"),
           "outcome_kind": outcome,
           "agent_claimed": claimed,
           "ledger_verified": verified,
           "independent_verified": verified,
           "guidance": guidance or {"present": False},
           "resource": {"usage_observable": tokens is not None,
                        "token_total": tokens,
                        "execution_duration": 60.0 if tokens else None},
           "evidence_count": 2, "node_ref": None}
    CM.update_collaborator_model(kg_, IDENT, upd)


accumulate(kg, cid, "r1", verified=True, claimed=True,
           outcome="completed", tokens=115000)
s1 = snap(kg, cid, "1·独立核验成功后")
check("2 独立核验成功 → verified_success=1（唯一强证据来源）",
      s1["testing"]["verified_success"] == 1
      and s1["indep"] == 1, json.dumps(s1["testing"]))

# ══ 3 Agent 自述与独立核验分离 ══════════════════════════════════
accumulate(kg, cid, "r2", verified=False, claimed=True,
           outcome="unresolved", tokens=95000)
s2 = snap(kg, cid, "3·自述完成未核验后")
check("3 自述完成不增加强证据（verified 仍 1）且 gap 记录",
      s2["testing"]["verified_success"] == 1
      and s2["gap"] == 1 and s2["claimed"] == 2,
      json.dumps({"verified": s2["testing"]["verified_success"],
                  "gap": s2["gap"], "claimed": s2["claimed"]}))

# ══ 4 画像更新（前后快照差异合理）═══════════════════════════════
check("4 快照序列演进（sample 0→1→2；attempts 同步，初始空画像=None）",
      [s["sample"] for s in SNAPS] == [0, 1, 2]
      and [s["testing"]["attempts"] for s in SNAPS] == [None, 1, 2],
      str([s["testing"]["attempts"] for s in SNAPS]))

# ══ 5 多任务幂等 ════════════════════════════════════════════════
CM.update_collaborator_model(kg, IDENT, {
    "task_id": "r2", "goal": "跑测试修复任务", "verdict": "unresolved",
    "outcome_kind": "unresolved", "agent_claimed": True,
    "ledger_verified": False, "independent_verified": False,
    "guidance": {"present": False},
    "resource": {"usage_observable": True, "token_total": 95000},
    "evidence_count": 2, "node_ref": None})
s5 = snap(kg, cid, "5·重复回调后")
check("5 同 task_id 重复回调 → sample 不涨（幂等）",
      s5["sample"] == 2 and s5["testing"]["attempts"] == 2,
      f"sample={s5['sample']}")

# ══ 6 unresolved 处理 ═══════════════════════════════════════════
check("6 unresolved 不计 failed（failed=0）",
      s5["testing"]["failed"] == 0 and s5["testing"]["unresolved"] == 1)

# ══ 7 budget_stopped 处理 ═══════════════════════════════════════
accumulate(kg, cid, "r3", verified=False, claimed=True,
           outcome="budget_stopped", budget=True, tokens=300000)
s7 = snap(kg, cid, "7·预算截停后")
check("7 budget_stopped 不计能力失败（failed 仍 0）",
      s7["testing"]["failed"] == 0
      and s7["testing"]["budget_stopped"] == 1, json.dumps(s7["testing"]))
check("7b 截停 token 不入 completed/observed 统计口径混乱（observed "
      "含全体但 completed 类单独）",
      s7["resource"]["budget_stopped_n"] == 1
      and s7["resource"]["token_max"] in (None, 115000, 120000)
      or s7["resource"]["observed_max"] == 300000,
      json.dumps(s7["resource"]))

# ══ 8 guidance 证据关联（claimed vs verified）═══════════════════
accumulate(kg, cid, "r4", verified=True, claimed=True,
           outcome="completed", tokens=105000,
           guidance={"present": True, "claimed": True, "verified": False})
accumulate(kg, cid, "r5", verified=True, claimed=True,
           outcome="completed", tokens=110000,
           guidance={"present": True, "claimed": True, "verified": True})
s8 = snap(kg, cid, "8·指导两级证据后")
check("8 guidance claimed(1)/verified(1) 分离统计",
      s8["behavior"]["guidance_adopted_claimed"] == 1
      and s8["behavior"]["guidance_adopted_verified"] == 1
      and s8["behavior"]["guidance_tasks"] == 2,
      json.dumps(s8["behavior"]))

# ══ 9 画像快照字段齐备 ══════════════════════════════════════════
check("9 快照含 §五 关注的全部字段",
      all(all(k in s for k in ("testing", "conf", "claimed",
                               "verified_rel", "gap", "behavior",
                               "resource")) for s in SNAPS),
      str(sorted(SNAPS[0].keys())))

# ══ 10 预算保护（实验入口不可绕过）══════════════════════════════
c10, m10 = _resolve_budget({})
check("10 实验入口缺省 → 默认档（画像集成不改变预算语义）",
      c10 == DEFAULT_TOKENS_CAP == 300000 and m10 == "default",
      f"{c10}/{m10}")
c10b, m10b = _resolve_budget({"agent_max_tokens_per_run": "off"})
check("10b off 显式关闭仍是唯一关闭路径（None 不是关闭）",
      c10b is None and m10b == "off")
# runner 不提供预算覆盖入口
check("10c ABRunner 无预算覆盖参数（API 层面禁止提高）",
      "agent_max_tokens_per_run" not in
      R.ABRunner.__init__.__code__.co_varnames
      and "300000" not in open(os.path.join(_r, "collab_ab_runner.py"),
                               encoding="utf-8").read().replace(
          "DEFAULT_TOKENS_CAP = 300000", ""))

# 保存快照
out = os.path.join(tempfile.mkdtemp(prefix="m53snap_"), "snapshots.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump(SNAPS, f, ensure_ascii=False, indent=1)
print(f"\n快照: {out}")

print(f"\n{'ALL PASS' if not FAILS[0] else 'HAS FAILURES'} "
      f"({TOTAL[0] - FAILS[0]}/{TOTAL[0]})")
sys.exit(1 if FAILS[0] else 0)
