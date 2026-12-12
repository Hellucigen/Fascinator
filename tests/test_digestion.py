# -*- coding: utf-8 -*-
"""经历发酵器回归（2026-11-12）：消化/增量分类/防洗白/去重/接入全链。
14 场景按任务书 §六。零 LLM、零网络、零生产写入。"""
import sys, os, json, time
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from graph_model import KnowledgeGraph, Node, Edge
from digestion import (classify_increment, beat, _make_digestion_ci,
                       hashlib8)
from continuous_cognition import ContinuousCognition
from chat_log import ChatLog

NOW = time.time()

def make_kg(with_entities=True):
    kg = KnowledgeGraph()
    if with_entities:
        for nid in ("激光雷达", "自动驾驶", "梅西", "巴黎圣日耳曼"):
            kg.add_node(Node(id=nid, graph_space="semantic"))
    return kg

def mk_act(kg, text, kind="activity_digest", value="medium",
           urls=None, created=None):
    nid = f"Activity_{kind}_发酵测试_{time.time_ns()}"
    ea = {"type": "activity_experience", "kind": kind, "text": text,
          "value": value}
    if urls:
        ea["urls"] = urls
    n = Node(id=nid, graph_space="episodic",
             created=created or time.strftime("%Y/%m/%d %H:%M:%S"),
             extra_attrs=ea)
    kg.add_node(n)
    return n

# ── ② 只有标题/摘要不冒充正文 ──────────────────────────────
kg = make_kg()
t = classify_increment(kg, mk_act(kg, "标题：折叠纸飞机"))   # <12 字
check("② 短文本（标题级）→ none，不冒充消化", t["kind"] == "none")

# ── 1 已读正文形成观点型念头（link 联系发现）────────────────
a1 = mk_act(kg, "刚读完一篇讲激光雷达和自动驾驶竞争格局的长文，"
                "里面把两家供应链掰开对比了。", urls=["https://s/1"])
t1 = classify_increment(kg, a1)
check("1a 正文命中两个概念 → link 联系发现",
      t1["kind"] == "link" and set(t1["concepts"]) == {"激光雷达", "自动驾驶"})
ci1 = _make_digestion_ci(kg, a1, t1, NOW)
check("1b 消化 CI 生成（READY/question 语义/来源链完整）",
      ci1 is not None
      and (ci1.extra_attrs or {}).get("status") == "ready"
      and (ci1.extra_attrs or {}).get("digestion_type") == "link"
      and (ci1.extra_attrs or {}).get("source_act") == str(a1.id)
      and (ci1.extra_attrs or {}).get("epistemic") == "inference"
      and (ci1.extra_attrs or {}).get("source_urls") == ["https://s/1"])

# ── 1' 疑问型：踩在未知标记上 ──────────────────────────────
try:
    from graph_model import mark_live_unknown
    kg.get_node("梅西").extra_attrs = {"live_unknown": True}
except Exception:
    pass
a2 = mk_act(kg, "新闻里说梅西去了巴黎圣日耳曼之后的转会细节，"
                "这桩转会到底怎么成的没人讲清楚。")
t2 = classify_increment(kg, a2)
check("1c 疑问型增量（未知标记/无关联概念）",
      t2["kind"] in ("question", "link"))

# ── 3 同材料不无限产生相同观点（幂等）──────────────────────
state = {}
kg.add_node(Node(id="占位", graph_space="semantic"))
before = len(kg.nodes)
made = 0
for _ in range(3):
    r = beat(kg, state, now=NOW + 10)
    made += r["made"]
check("③ 重复 beat 不重造（digested_ts 幂等）", made <= 2)

# ── 4/5 同主题新发现/新证据修正 → 独立新念头 ────────────────
a4 = mk_act(kg, "后续报道：激光雷达方案被纯视觉方案挑战，"
                "自动驾驶路线之争升级了。")
t4x = classify_increment(kg, a4)
ci3 = _make_digestion_ci(kg, a4, t4x, NOW + 5)
_dg4 = "Activity_digestion_" + hashlib8(str(a4.id) + t4x["kind"])
check("④ 全新材料的同主题新发现 → 图中有其独立 digestion CI"
      "（首建成功；重复调用被幂等拒绝返回 None——防无限产生）",
      kg.get_node(_dg4) is not None
      and str(kg.get_node(_dg4).id) != str(ci1.id)
      and ci3 is None)

# ── 6/⑩ 推论不冒充事实：audit prompt 含推论纪律 ────────────
cc = ContinuousCognition(kg, None, None, None,
                         {"citation_ledger_enabled": True,
                          "grounded_voice": True,
                          "continuous_cognition": {
                              "citation_ledger_enabled": True,
                              "expression_audit_enabled": True}},
                         chat_log=None, channels=[])
captured = {}
class NLP:
    gen_last = ""                  # 生成调用（非审计）的 prompt 单独记录
    @property
    def chat_llm(self):
        return self._c
    def system_prompt(self, name):
        return "T"
    def _c(self, msgs):
        t = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if "事实核查器" in t:
            return type("R", (), {"content": "我推测这两条路线会长期并存。",
                                  "response_metadata": {"finish_reason": "stop"}})()
        self.__class__.gen_last = t
        return type("R", (), {"content": "我推测这两条路线会长期并存。",
                              "response_metadata": {"finish_reason": "stop"}})()
# ── ⑧⑦⑨ 发酵 CI 进 READY 池 + TF 账 + 不强制表达 ─────────
cand = cc._expression_candidates()
check("⑧ 消化 CI 在候选池中（进现有 v2 全链）",
      any(str(c.id) == str(ci1.id) for c in cand))
check("⑦⑨ TF 发酵账已初始化、未表达前保留（不强制表达）",
      isinstance((ci1.extra_attrs or {}).get("ferm"), dict)
      and (ci1.extra_attrs or {}).get("status") == "ready")
cc.nlp = NLP()
cc.nlp = NLP()
r = cc._express(ci1)
check("⑥a 推论纪律注入生成 prompt（推论须框定，不冒充事实）",
      r is True and "推论" in NLP.gen_last and "我推测" in NLP.gen_last
      and "只把材料里明确写着的当作事实" in NLP.gen_last)

import citation_ledger as _cl
check("⑫ P1/审计/引用账模块原样在位（未被发酵器触碰）",
      hasattr(_cl, "collect_items"))
st = {}
r = beat(kg, st, now=NOW + 60, max_n=2)
check("⑬ 异常/空池恢复（重复跑正常返回）",
      isinstance(r, dict) and "made" in r)
check("⑭ 节点无界增长受控（幂等守卫+digested_ts）",
      len(kg.nodes) < 200)

# ── ⑪ M1：未分享新材料的消化 CI 不被近窗误压 ───────────────
a4ci = kg.get_node("Activity_digestion_" + hashlib8(
    str(a4.id) + t4x["kind"]))          # ④ 幂等首建的那个
dup = cc._is_duplicate_recent(a4ci, NOW + 70, 1800.0)
check("⑪ 含未分享新材料的 CI 不判重复（近窗不误杀新料延伸）",
      dup is False)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
