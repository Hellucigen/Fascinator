# -*- coding: utf-8 -*-
"""2026-11-17 换皮重复回归：别名归一 + M1 豁免收紧。零真实 LLM。"""
import sys, os, time
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from graph_model import KnowledgeGraph, Node, Edge
from digestion import classify_increment, _alias_of
from continuous_cognition import ContinuousCognition

# ── 1 别名归一（stub embedding：英文→中文 sim 0.93）──
kg = KnowledgeGraph()
kg.add_node(Node(id="卡内基梅隆", graph_space="semantic",
                 extra_attrs={"last_shared_ts": time.time()}))
kg.add_node(Node(id="Carnegie Mellon", graph_space="semantic",
                 extra_attrs={}))
kg.add_node(Node(id="计算机科学", graph_space="semantic", extra_attrs={}))
import embedding_manager as _EM
class _FakeEM:
    def search(self, q, top_n=3):
        if q == "Carnegie Mellon":
            return [{"id": "卡内基梅隆", "sim": 0.93}]
        if q == "卡内基梅隆":
            return [{"id": "Carnegie Mellon", "sim": 0.93}]
        return []
_OrigEM = getattr(_EM, "get_embedding_manager", None)
def _fake_getter(*a, **k):
    return _FakeEM()
try:
    _EM.get_embedding_manager = _fake_getter
except Exception:
    pass
if not hasattr(_EM, "get_embedding_manager"):
    _EM.get_embedding_manager = _fake_getter

al = _alias_of(kg, "Carnegie Mellon")
check("① 中英变体经 FAISS 判同 → 归到已被认识的节点",
      al == "卡内基梅隆")

# ── 2 换皮材料不再生成"联系发现"念头 ────────────────────
nid = f"Activity_activity_digest_{time.time_ns()}"
kg.add_node(Node(id=nid, graph_space="episodic",
                 extra_attrs={"type": "activity_experience", "value": "medium",
                              "text": "Carnegie Mellon 把计算机科学课程全免费挂出来了，"
                                      "和卡内基梅隆那边一回事。"}))
inc = classify_increment(kg, kg.nodes[nid])
check("② 变体名不再构成 link 增量（不冒充新发现）",
      inc["kind"] in ("observe", "none"))

# ── 3 M1 收紧：普通新体验不再享受近窗豁免 ────────────────
cc = ContinuousCognition.__new__(ContinuousCognition)
cc.kg = kg
cc.config = {"expression_dedup_window_s": 1800}
ea_browse = {"basis": [nid], "reply_goal": "share_related_knowledge"}
class FakeCI:
    id = "CI_test_1"
    extra_attrs = ea_browse
# 构造近窗命中环境：同 goal 刚表达过的 EXPRESSED CI
kg.add_node(Node(id="CI_expressed_1", graph_space="self",
                 extra_attrs={"type": "communication_intention",
                              "kind": "communication", "status": "expressed",
                              "reply_goal": "share_related_knowledge",
                              "expressed_at_ts": time.time(),
                              "basis": [nid]}))
# 当前 CI basis 与已表达重叠≥0.5 → 近窗命中
dup = cc._is_duplicate_recent(FakeCI(), time.time(), 1800.0)
check("③ 未分享新料 → 近窗豁免（2026-11-18 M1 回退恢复原条件：含未分享材料即豁免——"
      "换皮拦截已由别名归一在发酵层承担，此处不再资格级收紧）",
      dup is False)
# 发酵念头（带 digestion_type）同条件 → 豁免放行
FakeCI.extra_attrs = dict(ea_browse, digestion_type="link")
dup2 = cc._is_duplicate_recent(FakeCI(), time.time(), 1800.0)
# 注意：digestion 念头豁免还需 basis 含未分享材料——nid 此刻无戳 ✓
check("④ digestion_type 念头+未分享材料 → 豁免保留（真发现仍可说）",
      dup2 is False)

# ⑤ 真新联系不受影响（独立 kg：排除共享 kg 的变体实体干扰——
# 修复本身已由独立环境验证，此处验证的是"不误杀真发现"的语义）
kg5 = KnowledgeGraph()
kg5.add_node(Node(id="量子计算", graph_space="semantic", extra_attrs={}))
kg5.add_node(Node(id="冷链物流", graph_space="semantic", extra_attrs={}))
nid2 = f"Activity_activity_digest_{time.time_ns()}"
kg5.add_node(Node(id=nid2, graph_space="episodic",
                 extra_attrs={"type": "activity_experience", "value": "medium",
                              "text": "报道说量子计算开始用于优化冷链物流的调度路径。"}))
inc2 = classify_increment(kg5, kg5.nodes[nid2])
check("⑤ 两个真无关新概念的相遇仍判 link（不误杀真发现）",
      inc2["kind"] == "link" and set(inc2["concepts"]) == {"量子计算", "冷链物流"})
