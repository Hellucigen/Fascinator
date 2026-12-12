# -*- coding: utf-8 -*-
"""2026-11-27 回归：把最初设计原则钉回代码。

1) 归纳念头必须挂在真实 episodic 见证上；用户话语/悬空证据不算。
2) 旧的无见证归纳 CI 被 _has_episodic_witness 判为无见证。
3) 活动经历把关键属性拆成陈述性节点并连边（时间另由 time_chain 负责）。
零网络零 LLM。运行: python tests/test_design_alignment_20261127.py
"""
import os
import sys
import logging
import tempfile

_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _root)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_root, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")
logging.disable(logging.CRITICAL)

import knowledge_grow as KGR                       # noqa: E402
import activities as A                             # noqa: E402
from graph_model import KnowledgeGraph, Node       # noqa: E402
from continuous_cognition import ContinuousCognition  # noqa: E402

OK = []


def check(name, cond, detail=""):
    OK.append(bool(cond))
    print(("[PASS] " if cond else "[FAIL] ") + name +
          ((" | " + str(detail)[:400]) if detail and not cond else ""))


def abstraction(kg, nid, evidence):
    kg.add_node(Node(
        id=nid, weight=0.5, label="declarative-semantic",
        graph_space="semantic",
        extra_attrs={
            "type": "abstraction", "subtype": "meta_link",
            "epistemic": "hypothesis", "confidence": 0.3,
            "statement": "两条规律兴起于同一批经历——还没证实。",
            "value": "两条规律兴起于同一批经历。",
            "evidence": list(evidence), "pair": [],
            "created": 1700000000.0, "updated": 1700000000.0,
            "source": "induction", "verified": False, "claim": "inference",
        }))


# ── A：无真实见证 → 不造归纳念头，且记账防重复 ──
kg = KnowledgeGraph()
abstraction(kg, "规律间_no_witness", [
    "话语_chatlog_2026-10-31T20:05:02",
    "话语_chatlog_2026-10-31T21:36:27",
    "话语_chatlog_2026-10-31T21:38:14",
])
r = KGR.ferment_abstractions(kg)
cis = [n for n in kg.nodes.values()
       if str((n.extra_attrs or {}).get("type") or "") ==
       "communication_intention"]
check("A1 悬空/用户话语见证不造 CI", r.get("created", 0) == 0 and not cis,
      {"r": r, "cis": [n.id for n in cis]})
check("A2 无见证也记账，避免每拍重试",
      (kg.nodes["规律间_no_witness"].extra_attrs or {}).get(
          "last_ci_evidence") == 3)

# ── B：有真实 episodic 见证 → 造 CI，basis 只挂见证不挂话语 ──
kg2 = KnowledgeGraph()
kg2.add_node(Node(id="Action_wit_1", label="declarative-episodic",
                  graph_space="episodic",
                  extra_attrs={"type": "activity_experience",
                               "text": "看到望远镜-related 的讨论"}))
abstraction(kg2, "规律间_with_witness", [
    "话语_chatlog_2026-10-31T20:05:02",
    "话语_chatlog_2026-10-31T21:36:27",
    "Action_wit_1",
])
r2 = KGR.ferment_abstractions(kg2)
cis2 = [n for n in kg2.nodes.values()
        if str((n.extra_attrs or {}).get("type") or "") ==
        "communication_intention"]
check("B1 有见证时照常造 CI", r2.get("created", 0) == 1 and len(cis2) == 1,
      {"r": r2, "cis": [n.id for n in cis2]})
if cis2:
    basis = [str(x) for x in (cis2[0].extra_attrs or {}).get("basis") or []]
    check("B2 basis 含真实见证且排除话语",
          "Action_wit_1" in basis and
          not any(str(x).startswith("话语_") for x in basis), basis)

# ── C：旧无见证 CI 被识破（存量清理判据）──
class _CC:
    _has_episodic_witness = ContinuousCognition._has_episodic_witness

    def __init__(self, kg):
        self.kg = kg


cc = _CC(kg)
check("C1 只有抽象 basis 的旧 CI 判为无见证",
      cc._has_episodic_witness(
          {"basis": ["规律间_0ce8ff055f", "规律间_99c6012f32"]}) is False)
check("C2 含真实见证的 CI 判为有见证",
      _CC(kg2)._has_episodic_witness(
          {"basis": ["规律间_with_witness", "Action_wit_1"]}) is True)

# ── D：活动经历把属性拆成陈述性节点 ──
_TD = tempfile.mkdtemp(prefix="fas_design_align_")
_OLD = os.environ.get("FAS_LIVING_DATA_DIR")
os.environ["FAS_LIVING_DATA_DIR"] = _TD
try:
    kg3 = KnowledgeGraph()

    class _Engine:
        def mark_active(self, *a, **k):
            return None

    ctx = {"kg": kg3, "engine": _Engine(), "save_fn": lambda: None}
    nid = A._note_experience(
        ctx,
        "随意逛了逛（memory）：看到「测试标题」——页面打开了，扫到一段：真的内容。",
        "activity_browse", text_limit=260)
    ep = kg3.get_node(nid) if nid else None
    kind_attr = kg3.get_node("活动类型:activity_browse")
    title_attr = kg3.get_node("标题:测试标题")
    check("D1 经历仍是 episodic", ep is not None and
          ep.graph_space == "episodic")
    check("D2 活动类型/标题落成陈述性节点",
          kind_attr is not None and title_attr is not None and
          kind_attr.graph_space == "semantic" and
          title_attr.graph_space == "semantic")
    check("D3 经历连到属性节点",
          nid is not None and
          kg3.get_edge(nid, "活动类型:activity_browse", "具有") is not None and
          kg3.get_edge(nid, "标题:测试标题", "关于") is not None)
finally:
    if _OLD is None:
        os.environ.pop("FAS_LIVING_DATA_DIR", None)
    else:
        os.environ["FAS_LIVING_DATA_DIR"] = _OLD

print("\n%d/%d passed" % (sum(OK), len(OK)))
sys.exit(0 if all(OK) else 1)
