# -*- coding: utf-8 -*-
"""异常可观测性验收（R4 第一批，2026-11-20）。

原则：mock 注入异常，不污染真实图谱；logging handler 捕获验证留痕；
离线、零 LLM、零生产写入。

覆盖（任务书 §5）：
  T1 digestion 异常留痕（digest_beat 不抛 + warning 记录）
  T2 TF tick 异常：意图级隔离（不炸拍）+ exception 记录 + 计数累计
  T3 持久化拒绝不被误报成功（save 返回 False → _write_graph_once False）
  T4 可恢复异常 fallback 保持 + debug 留痕
  T5 正常路径零 ERROR 噪声
运行：python tests/test_exception_observability.py
"""
import ast
import json
import time
import logging
import os
import sys
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")
import logging
import logging.handlers

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


class Capture(logging.Handler):
    """挂 root logger 收集全部模块记录（模块 logger 默认向上传播）。"""

    def __init__(self, name=None):
        super().__init__(level=logging.DEBUG)
        self.records = []
        self.logger = logging.getLogger()   # root
        self.logger.addHandler(self)
        self.setLevel(logging.DEBUG)
        self.logger.setLevel(logging.DEBUG)

    def emit(self, record):
        self.records.append(record)

    def messages(self, level=None, contains=None):
        out = []
        for r in self.records:
            if level is not None and r.levelno < level:
                continue
            t = r.getMessage()
            if contains is not None and contains not in t:
                continue
            out.append(t)
        return out

    def close(self):
        self.logger.removeHandler(self)


# ══ T1 digestion 异常留痕（projects.digest_beat 不抛 + warning）═══
import projects as P
import activities as A

h_proj = Capture("projects")
kg1 = _mk_kg = None
from graph_model import KnowledgeGraph, Node
kg1 = KnowledgeGraph()
kg1.add_node(Node(id="激光雷达", graph_space="semantic"))
kg1.add_node(Node(id="自动驾驶", graph_space="semantic"))
# feed 空时 digest v2 会 no_topics 早退（走不到 digestion 调用点）——
# 喂一条真实 feed（正文由 stub 深读提供，零网络）
A._forum_items = lambda cfg: [{"title": "测试新闻标题：激光雷达路线进展",
                               "url": "https://fake/x", "src": "hn"}]
A._api_deep_read = lambda url: {"ok": True, "source": url,
                                "text": "激光雷达与自动驾驶的正文内容，"
                                        "涉及传感器方案进展。"}
ctx1 = {"kg": kg1, "config": {"activity_digest": True},
        "engine": None, "save_fn": lambda: None, "deliver_fn": None,
        "curiosity": None}
state1 = {}
_orig_dbeat = None
import digestion as _DG
_orig_dbeat = _DG.beat
_dg_calls = {"n": 0}


def _boom(kg, state):
    _dg_calls["n"] += 1
    raise RuntimeError("digestion 注入异常")


_DG.beat = _boom
try:
    r1 = P.digest_beat(ctx1, state1)
    t1_ok = True
except Exception as e:                              # noqa: BLE001
    t1_ok = False
    t1_err = f"{type(e).__name__}: {e}"
_DG.beat = _orig_dbeat
check("T1a digestion 异常不拦晨报（digest_beat 正常返回）", t1_ok,
      t1_err if not t1_ok else "")
check("T1b 异常留痕（WARNING + 模块标记）",
      any("Digestion" in m and "晨报消化批失败" in m
          for m in h_proj.messages(logging.WARNING)),
      str(h_proj.messages(logging.WARNING))[:200])
check("T1c digest 状态照记（last_day 幂等闸保持原语义）",
      state1.get("digest", {}).get("last_day") is not None)
h_proj.close()

# ══ T2 TF tick 异常：意图级隔离 + 留痕 + 计数 ═════════════════════
import thought_fermentation as TF
import continuous_cognition as CC
from diffusion_engine import DiffusionEngine
from chat_log import ChatLog

kg2 = KnowledgeGraph()
cfg2 = {"citation_ledger_enabled": False,
        "expression_decision_v2": False,
        "continuous_cognition": {"citation_ledger_enabled": False},
        "pulse_gate": {"min_field_change": 0.8, "max_interval_s": 25},
        "tick_seconds": 0.05, "thought_every_pulses": 99,
        "monitor_poll_every_ticks": 99, "index_sync_every_ticks": 99,
        "clock_every_ticks": 99,
        "expression_defer_max_s": 1800}
eng2 = DiffusionEngine(kg2, cfg2)
cl2 = ChatLog(path=os.path.join(_r, "data", f"cl_obs_{time.time_ns()}.json"))
cl2.record(user_input="探针", system_response="答")
cc = CC.ContinuousCognition(kg2, eng2, None, None, cfg2, chat_log=cl2,
                            channels=[])
ci = Node(id="CI_OBS", graph_space="self", extra_attrs={
    "type": "communication_intention", "kind": "communication",
    "status": CC.ST_READY, "activation": 1.0, "score": 1.0,
    "rehearsal_base": 1.0, "reply_goal": None, "born_ts": 1.0,
    "last_change_ts": 1.0, "basis": ["激光雷达"],
    "digestion_type": "link"})
kg2.add_node(ci)
TF.ensure(ci.extra_attrs, 1.0)
base_fail = cc._tf_fail_count

h_cc = Capture("FAS-Cognitive.continuous_cognition")
h_root = Capture(logging.root.name) if False else None
# root logger 也挂一个（TF 段 logger 是 cc 模块 logger）
boom = {"on": True}
_orig_tick = TF.tick


def _boom_tick(kg, n, ea, now=None):
    if boom["on"]:
        raise RuntimeError("TF 注入异常")
    return _orig_tick(kg, n, ea, now=now)


TF.tick = _boom_tick
t2_no_raise, t2_err = True, ""
try:
    for _i in range(4):                    # 轮转 (seq+hash(id))%4——4 拍必命中
        cc._pulse({})
except Exception as e:                              # noqa: BLE001
    t2_no_raise = False
    t2_err = f"{type(e).__name__}: {e}"
TF.tick = _orig_tick
check("T2a TF 异常不炸脉冲（意图级隔离）", t2_no_raise,
      t2_err if not t2_no_raise else "")
check("T2b 失败计数累计", cc._tf_fail_count == base_fail + 1,
      f"{cc._tf_fail_count} vs {base_fail}")
check("T2c exception 留痕（[TF] 发酵 tick 异常）",
      any("[TF] 发酵 tick 异常" in m
          for m in h_cc.messages(logging.ERROR)),
      str(h_cc.messages(logging.ERROR))[:200])
h_cc.close()

# ══ T3 持久化拒绝不被误报成功（save 返回 False）══════════════════
# 不 import app（app.py 模块级会装配生产）——ast 提取 _write_graph_once
# 函数体，exec 到受控 stub 全局。
app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
tree = ast.parse(app_src)
fn_src = None
for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef) and node.name == "_write_graph_once":
        fn_src = ast.get_source_segment(app_src, node)
        break
check("T3a 提取 _write_graph_once 源码", bool(fn_src))

class _StubKG:
    def __init__(self, save_ret):
        self._ret = save_ret
        self.save_calls = []

    def save(self, path):
        self.save_calls.append(path)
        return self._ret


class _StubPackMgr:
    def __init__(self, kg, path):
        self.runtime_graph = kg
        self.runtime_graph_path = path


stub_globals = {
    "kg": None, "pack_mgr": None, "config": {},
    "logger": logging.getLogger("stub_app_save"),
    "_last_save_time": 0.0, "_snap_last_ts": 0.0,
    "_rotate_graph_snapshot": lambda *a, **k: [0.0],
    "os": os, "_time": time,
}
mod = types.ModuleType("app_stub")
mod.__dict__.update(stub_globals)
exec(compile(fn_src, "_write_graph_once", "exec"), mod.__dict__)

stub_kg = _StubKG(save_ret=False)                    # 拒绝路径
mod.kg = stub_kg
mod.pack_mgr = _StubPackMgr(stub_kg, "/tmp/nonexistent_runtime_graph.json")
mod._last_save_time = 123.0
rc_false = mod._write_graph_once()
check("T3b save 拒绝 → 返回 False（不误报成功）", rc_false is False,
      str(rc_false))
check("T3c 拒绝时节流戳不刷新", mod._last_save_time == 123.0,
      str(mod._last_save_time))
stub_kg2 = _StubKG(save_ret=None)                    # 成功路径（save 无返回）
mod.kg = stub_kg2
mod.pack_mgr = _StubPackMgr(stub_kg2, "/tmp/nonexistent_runtime_graph.json")
rc_ok = mod._write_graph_once()
check("T3d save 正常 → True 且节流戳刷新", rc_ok is True
      and mod._last_save_time != 123.0)

# ══ T4 可恢复异常 fallback 保持 + debug 留痕 ═════════════════════
class _BadField:
    @property
    def drives(self):
        raise RuntimeError("场注入异常")

    @property
    def networks(self):
        return {}

    @property
    def tensions(self):
        return {}


class _BadEval:
    field = _BadField()


h_cc2 = Capture("FAS-Cognitive.continuous_cognition")
host = types.SimpleNamespace(drive_evaluator=_BadEval())
snap = CC.ContinuousCognition._cognitive_snapshot(host)
check("T4a 可恢复异常 fallback 保持（默认空快照）",
      snap == {"drive": {}, "network": {}, "tension": {}}, str(snap))
check("T4b debug 留痕（不升级 ERROR）",
      any("认知场信号快照失败" in m for m in h_cc2.messages(logging.DEBUG))
      and not any("认知场信号快照失败" in m
                  for m in h_cc2.messages(logging.ERROR)),
      str(h_cc2.messages(logging.DEBUG))[:200])
h_cc2.close()

# ══ T5 正常路径零 ERROR 噪声 ═════════════════════════════════════
boom["on"] = False
h_cc3 = Capture("FAS-Cognitive.continuous_cognition")
try:
    cc._pulse({})
    t5_run = True
except Exception as e:                              # noqa: BLE001
    t5_run = False
    t5_err = f"{type(e).__name__}: {e}"
check("T5a 正常脉冲无异常", t5_run, t5_err if not t5_run else "")
errs = h_cc3.messages(logging.ERROR)
check("T5b 正常路径零 ERROR（无噪声）",
      not any("[TF] 发酵 tick 异常" in m for m in errs),
      str(errs)[:200])
h_cc3.close()

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
