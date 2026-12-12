# -*- coding: utf-8 -*-
"""核心修复冲刺（2026-11-10）定向回归：
① 分享饱只在真实成功后执行、只砍 semantic/self
② P5.37 三个 defer 出口全部盖 last_defer_ts（含本轮补的 hub_only）
③ self_ref 只给资格不给豁免（借道的外部事实仍被审计层拦）
全部 mock，零真实 LLM、零生产数据写入（ChatLog 落 tempdir）。"""
import json
import os
import sys
import tempfile
import time

ROOT = r"E:\Project\Repositories\Fascinator"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "FAS-Cognitive"))
sys.stdout.reconfigure(encoding="utf-8")
import logging
logging.basicConfig(level=logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from graph_model import KnowledgeGraph, Node
from continuous_cognition import ContinuousCognition
import expression_audit as EA

TMP = tempfile.mkdtemp(prefix="core_repair_")

def make_cc(extra_nodes=()):
    kg = KnowledgeGraph()
    kg.add_node(Node(id="用户", weight=0.9, label="self", graph_space="self",
                     activation=0.5, extra_attrs={}))
    for nid, space, act in extra_nodes:
        kg.add_node(Node(id=nid, weight=0.5, graph_space=space,
                         activation=act, extra_attrs={}))
    from chat_log import ChatLog
    cl = ChatLog(path=os.path.join(TMP, f"cl_{time.time_ns()}.json"))
    for i in range(2):                                # ledger hints
        cl.record(user_input=f"探针{i}", system_response=f"答{i}")
    cfg = {"grounded_voice": True,
           "continuous_cognition": {"citation_ledger_enabled": True,
                                    "expression_audit_enabled": True}}
    return ContinuousCognition(kg, None, None, None, cfg, chat_log=cl,
                               channels=[]), kg

def make_ci(cc, basis):
    n = Node(id=f"CI_TEST_{time.time_ns()}", weight=0.5, label="intention",
             graph_space="self",
             extra_attrs={"type": "communication_intention",
                          "kind": "communication", "status": "ready",
                          "activation": 0.9, "score": 0.9,
                          "rehearsal_base": 0.9, "basis": basis, "goal": None,
                          "illocutionary_act": None, "dialogue_act": None,
                          "reply_goal": None, "explain": {}, "created": "t",
                          "born_ts": time.time(),
                          "last_change_ts": time.time(), "born_pulse": 1})
    cc.kg.add_node(n)
    return n

class StubNLP:
    def __init__(self, audit_out):
        self.audit_out = audit_out
    @property
    def chat_llm(self):
        return self._call
    def system_prompt(self, name):
        return "（测试模板）"
    def _call(self, msgs):
        txt = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if "事实核查器" in txt:
            if isinstance(self.audit_out, Exception):
                raise self.audit_out
            return type("R", (), {"content": self.audit_out})()
        return type("R", (), {"content":
            "刚说了句话。"})()

PASS_JSON = json.dumps({"claims": [
    {"s": "说了句话", "kind": "factual", "source": "E1", "grounded": True}],
    "verdict": "pass"}, ensure_ascii=False)
VETO_JSON = json.dumps({"claims": [
    {"s": "说了句话", "kind": "factual", "source": None, "grounded": False}],
    "verdict": "veto"}, ensure_ascii=False)

DRAFT = "刚说了句话。"

# ── ① 分享饱 ─────────────────────────────────────────────
def _run_satiety(audit_out):
    cc, kg = make_cc(extra_nodes=[("概念甲", "semantic", 0.8),
                                  ("旧事乙", "episodic", 0.9)])
    ci = make_ci(cc, ["用户", "概念甲", "旧事乙"])
    cc.nlp = StubNLP(audit_out)
    res = cc._express(ci)
    acts = {nid: round(float(kg.nodes[nid].activation), 4)
            for nid in ("用户", "概念甲", "旧事乙")}
    return res, acts

# 【2026-11-11 更新】分享饱（basis 激活×0.5）已被并行审查 C-1 撤销
# （会无差别砍"用户/Self"身份枢纽——越说越冷；防复读由既有三层负责：
# _stamp_shared/_has_new_evidence/_is_duplicate_recent）。以下断言锁定
# 撤销后的语义：表达**不改写** basis 激活——若有人重新引入激活改写，
# 这里报警。
res, acts = _run_satiety(PASS_JSON)
check("①a 成功表达不改写 basis 激活（C-1 撤销饱和机制；防复发护栏）",
      res is True and acts["用户"] == 0.5 and acts["概念甲"] == 0.8)
check("①b episodic basis 不动（记忆不因被提起而淡化）",
      acts["旧事乙"] == 0.9)
res2, acts2 = _run_satiety(VETO_JSON)
check("①c veto 路径激活同样不动",
      res2 is False and acts2["用户"] == 0.5 and acts2["概念甲"] == 0.8)
res3, acts3 = _run_satiety(RuntimeError("裁判故障"))
check("①d 裁判故障 fail-open 发出且激活不动",
      res3 is True and acts3["用户"] == 0.5)

# ── ② P5.37 出口盖戳完整性（静态+运行级）────────────────
src = open(os.path.join(ROOT, "FAS-Cognitive", "continuous_cognition.py"),
           encoding="utf-8").read()
elig_blk = src[src.find('"deferred_no_evidence"'):]
check("②a eligibility 出口盖 last_defer_ts",
      'ea["last_defer_ts"] = now' in elig_blk[:400])
hub_blk = src[src.find('"reason": "hub_only_basis"'):]
check("②b hub_only 出口盖 last_defer_ts（本轮补）",
      'ea["last_defer_ts"] = now' in hub_blk[:600])
main_blk = src[src.find("P5.37 退避锚点"):]
check("②c 主 defer 出口盖 last_defer_ts（既有）",
      'ea["last_defer_ts"] = now' in main_blk[:300])
check("②d 退避跳过条件含新证据解除（last_change_ts 比较）",
      "last_change_ts" in src[src.find("P5.37 defer 退避"):src.find(
          "P5.37 defer 退避") + 900])

# ── ③ self_ref 只给资格不给豁免 ─────────────────────────
check("③a self_ref 仅存在于证据普查与资格闸（不进审计/惩罚逻辑）",
      src.count("self_ref") >= 4
      and "self_ref" not in src[src.find("_REWRITE_SYS"):]
      and src.count('ev.get("self_ref")') == 1)
# 跨层防线：借道 self_ref 的外部事实断言在审计层仍被拦（确定性假裁判
# 判定本身即规则演示——判据来自 prompt 语义而非 self_ref 通道）
led = EA.build_reply_ledger("然后呢", "")
check("③b 回复审计证据不含 self_ref 通道引用（资格与证据两体系独立）",
      "self_ref" not in led and "没有窗户" in led)
check("③c WORLD_BRIEF 只描述边界不提供万能事实（含'没做过'判定语）",
      "清单里没有的她就没做过" in EA.WORLD_BRIEF)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
