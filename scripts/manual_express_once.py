# manual_express_once.py — 手动激活一次完整主动表达（真实图谱 + 真实 LLM）
# 投递全部打桩：不写 chat_log、不落盘、不投 Charon/QQ、不进行动层——
# 只生成"这一句她会说什么"，用于观察簇纯度修复后的语言形态。
import os
import sys
import time
import types
from collections import deque

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                    format="%(message)s")
for noisy in ("urllib3", "httpx", "openai"):
    logging.getLogger(noisy).setLevel(logging.ERROR)

from graph_model import KnowledgeGraph
import continuous_cognition as CC
import llm_provider

KG_PATH = os.path.join(_r, "data", "runtime_graph.json")
kg = KnowledgeGraph.load(KG_PATH)
print(f"graph: {len(kg.nodes)} nodes / {len(kg.edges)} edges")


def cluster(keys, limit=6):
    hits = [n for nid, n in kg.nodes.items() if any(k in str(nid) for k in keys)]
    hits.sort(key=lambda n: -float(getattr(n, "activation", 0) or 0))
    return hits[:limit]


clus = cluster(["杀戮尖塔", "双发射手", "玩杀戮尖塔2"])
if len(clus) < 3:
    print("cluster too small"); sys.exit(1)
names = {n.id for n in clus}
print("basis 候选簇:", sorted(names)[:8])
for i, n in enumerate(clus):
    n.activation = 2.0 if i == 0 else 1.5

# ── 真实 LLM（与生产同一 qwen-flash 配置；密钥来源与 app 同链）──
import json as _json
_cfg = _json.load(open(os.path.join(_r, "data", "llm_config.json"),
                       encoding="utf-8"))
if not _cfg.get("api_key"):
    try:
        _sec = _json.load(open(os.path.join(_r, "data", "llm_secret.json"),
                               encoding="utf-8"))
        _cfg["api_key"] = _sec.get("api_key", "")
    except Exception:
        pass
backend = llm_provider.create_backend(
    provider=_cfg.get("provider") or "qwen",
    model=_cfg.get("model") or None,
    api_key=_cfg.get("api_key") or None)
chat_llm = getattr(backend, "_lc_model", None) or backend
print("chat_llm:", type(chat_llm).__name__)

o = types.SimpleNamespace()
o.kg = kg
o.cfg = {"form_threshold": 0.4, "reinforce_rise_eps": 0.1,
         "rehearsal_gap_s": 600, "max_active_per_kind": 10,
         "spoken_ring_size": 12, "spoken_ring_window_s": 3600,
         "semantic_repeat_sim": 0.86, "semantic_repeat_max": 2,
         "semantic_corebasis_sim": 0.6, "self_spoken_quiet_s": 1800}
o.config = {"grounded_voice": True}   # 对齐生产：include_body=False
o.drive_evaluator = None
o.chat_log = None                    # 不写对话日志
o._save_fn = None                    # 不落盘
o.buffer = None                      # 不进反思缓冲
o.channels = []                      # 不投 Charon/QQ
o._queue = deque(maxlen=20)
o._last_express_ts = 0.0
o._express_count_hour = deque(maxlen=200)
o._spoken_ring = deque(maxlen=12)
o._pulse_seq = 0
o._loop_cfg = {"max_active_per_kind": 10}
o._INTENTION_TYPES = CC.ContinuousCognition._INTENTION_TYPES
# 类级数据常量一并绑定（_GOAL_NAT 等）
for _name in dir(CC.ContinuousCognition):
    if _name.startswith("__") or _name.startswith("_cc_"):
        continue
    try:
        _v = getattr(CC.ContinuousCognition, _name)
    except Exception:
        continue
    if not callable(_v) and not isinstance(_v, (property, type(None))):
        if not hasattr(o, _name):
            setattr(o, _name, _v)
o.internal_state = None
o._evo = types.SimpleNamespace(note_node_updated=lambda *a, **k: None,
                               note_node_added=lambda *a, **k: None)
o.nlp = types.SimpleNamespace(chat_llm=chat_llm)   # 无 system_prompt 属性→走模板
o._propose_communicate = lambda *a, **k: None      # 不进行动层


class FakeEmb:
    class provider:
        @staticmethod
        def encode_single(t):
            return [0.0, 0.0, 1.0]


o._emb_mgr = FakeEmb()

for m in ("_merge_or_form", "_cluster_filter_ids", "_mod_th",
          "_active_intentions", "_merge_basis_deterministic", "_express",
          "_said_recent", "_recent_spoken", "_raw_dialog", "_life_events",
          "_spoken_ledger", "_has_new_evidence", "_core_basis",
          "_semantic_repeat_hit", "_node_born", "_embed_text",
          "_debug_graph_for", "build_proactive_user", "_stamp_shared",
          "_jaccard"):
    setattr(o, m, getattr(CC.ContinuousCognition, m).__get__(o))

before = set(kg.nodes.keys())
o._merge_or_form(list(clus), 0.8, "manual_express_once",
                 {"communication": 0.6}, {})
ci = None
for nid, n in kg.nodes.items():
    if nid in before:
        continue
    ea = n.extra_attrs or {}
    if ea.get("explain") == "manual_express_once" or \
            str(ea.get("type")) == "communication_intention":
        ci = n
if ci is None:
    print("FAIL: CI 未形成"); sys.exit(1)

basis = [str(b) for b in (ci.extra_attrs or {}).get("basis", [])]
print(f"CI: {ci.id} basis({len(basis)}): {basis}")
assert all(b in names for b in basis), "basis 混入簇外节点！"

ok = o._express(ci)
print(f"_express 返回: {ok} | 队列: {len(o._queue)}")
if o._queue:
    print("─" * 40)
    print("她说：")
    print(o._queue[-1]["text"])
    print("─" * 40)
else:
    print("（本拍未投递——看上方日志里弃权原因）")
sys.exit(0)
