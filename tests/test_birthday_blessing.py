# -*- coding: utf-8 -*-
"""生日祝福链路测试（2026-11-23）

覆盖：时间节点认知可见 / 生日事实播种 / 日期命中形成社交意图 /
幂等（同年一次、跨年复位）/ 总闸关闭 / 各类 fail-soft 边界。
"""
import sys
from datetime import datetime

import pytest

sys.path.insert(0, "FAS-Cognitive")

from graph_model import KnowledgeGraph, Node, is_cognitive_visible  # noqa: E402
import birthday_blessing as bb  # noqa: E402


def _kg():
    kg = KnowledgeGraph()
    for nid in ("Self", "用户"):
        if nid not in kg.nodes:
            kg.add_node(Node(id=nid, label="self", graph_space="self"))
    return kg


def _cfg(**over):
    c = {"birthday_blessing_enabled": True, "user_birthday": "12-20",
         "birthday_blessing_activation": 1.0}
    c.update(over)
    return c


def _clock(kg, date="2026/12/20", bucket="上午"):
    from temporal_awareness import STATE_NODE_ID, ensure_bucket_nodes
    ensure_bucket_nodes(kg)
    attrs = {"type": "temporal_state", "canon": "cognitive_state",
             "cognitive_visible": True, "date": date,
             "bucket": bucket, "time": "10:00"}
    if STATE_NODE_ID in kg.nodes:
        kg.nodes[STATE_NODE_ID].extra_attrs = attrs   # 覆盖以保持幂等
    else:
        kg.add_node(Node(
            id=STATE_NODE_ID, weight=0.5, label="declarative-semantic",
            graph_space="self", extra_attrs=attrs))


# ── 1. 时间节点认知可见 ────────────────────────────────────────────
def test_clock_state_node_cognitive_visible():
    kg = _kg()
    _clock(kg)
    sn = kg.nodes["当前作息感知"]
    assert is_cognitive_visible(sn) is True


def test_time_bucket_still_invisible():
    """防污染：时段桶仍不可言说（C1/C2 修复不被推翻）。"""
    kg = _kg()
    _clock(kg)
    assert is_cognitive_visible(kg.nodes["上午"]) is False


def test_legacy_clock_node_gets_marker_on_update():
    """升级路径：旧时钟节点（无标记）在 update_clock_state 后补授权标记。"""
    from temporal_awareness import STATE_NODE_ID, update_clock_state
    kg = _kg()
    kg.add_node(Node(id=STATE_NODE_ID, label="declarative-semantic",
                     graph_space="self",
                     extra_attrs={"type": "temporal_state",
                                  "canon": "cognitive_state"}))
    update_clock_state(kg, engine=None, now=datetime(2026, 11, 23, 14, 0))
    assert kg.nodes[STATE_NODE_ID].extra_attrs.get("cognitive_visible") is True
    assert is_cognitive_visible(kg.nodes[STATE_NODE_ID]) is True


# ── 2. 事实节点播种 ────────────────────────────────────────────────
def test_ensure_nodes_idempotent():
    kg = _kg()
    assert bb.ensure_nodes(kg, _cfg()) is True
    assert bb.ensure_nodes(kg, _cfg()) is False
    n = kg.nodes[bb.BIRTHDAY_NODE_ID]
    assert n.extra_attrs["type"] == bb.FACT_TYPE
    assert n.extra_attrs.get("cognitive_visible") is True
    assert is_cognitive_visible(n) is True


# ── 3. 命中生日 → 形成社交意图 ─────────────────────────────────────
def test_birthday_forms_communication_intention():
    kg = _kg()
    bb.ensure_nodes(kg, _cfg())
    _clock(kg, date="2026/12/20")
    ci = bb.beat(kg, engine=None, config=_cfg())
    assert ci is not None
    node = kg.nodes[ci]
    ea = node.extra_attrs
    assert ea["type"] == "communication_intention"
    assert ea["kind"] == "communication"
    assert ea["status"] == "ready"
    assert ea["reply_goal"] == "celebrate"
    assert bb.BIRTHDAY_NODE_ID in ea["basis"]
    assert "用户" in ea["basis"]
    assert ea["activation"] >= 0.62    # 过表达闸门阈值
    # 事实节点被抬高（过 evidence 闸）
    assert kg.nodes[bb.BIRTHDAY_NODE_ID].activation >= 1.0


def test_no_trigger_on_other_day():
    kg = _kg()
    bb.ensure_nodes(kg, _cfg())
    _clock(kg, date="2026/11/23")
    assert bb.beat(kg, engine=None, config=_cfg()) is None


def test_uses_injected_now_when_given():
    kg = _kg()
    bb.ensure_nodes(kg, _cfg())
    # 时钟节点是别的日期，但注入 now 命中生日
    _clock(kg, date="2026/11/23")
    ci = bb.beat(kg, engine=None, config=_cfg(),
                 now=datetime(2026, 12, 20, 9, 0))
    assert ci is not None
    assert kg.nodes[bb.BIRTHDAY_NODE_ID].extra_attrs["last_blessed_year"] == "2026"


# ── 4. 幂等 ────────────────────────────────────────────────────────
def test_once_per_year():
    kg = _kg()
    bb.ensure_nodes(kg, _cfg())
    _clock(kg, date="2026/12/20")
    assert bb.beat(kg, engine=None, config=_cfg()) is not None
    assert bb.beat(kg, engine=None, config=_cfg()) is None    # 同年再拍：拒绝


def test_cross_year_resets():
    kg = _kg()
    bb.ensure_nodes(kg, _cfg())
    _clock(kg, date="2026/12/20")
    assert bb.beat(kg, engine=None, config=_cfg()) is not None
    # 次年：需要清掉旧活跃 CI（模拟已表达），再拍
    for n in list(kg.nodes.values()):
        if str(n.id).startswith(bb.CI_ID_PREFIX):
            n.extra_attrs["status"] = "expressed"
    _clock(kg, date="2027/12/20")
    assert bb.beat(kg, engine=None, config=_cfg()) is not None
    assert kg.nodes[bb.BIRTHDAY_NODE_ID].extra_attrs["last_blessed_year"] == "2027"


# ── 5. 开关与边界 ──────────────────────────────────────────────────
def test_master_switch_off():
    kg = _kg()
    bb.ensure_nodes(kg, _cfg())
    _clock(kg, date="2026/12/20")
    assert bb.beat(kg, engine=None, config=_cfg(birthday_blessing_enabled=False)) is None


def test_empty_birthday_off():
    kg = _kg()
    bb.ensure_nodes(kg, _cfg())
    _clock(kg, date="2026/12/20")
    assert bb.beat(kg, engine=None, config=_cfg(user_birthday="")) is None


def test_no_nodes_fail_soft():
    kg = _kg()
    _clock(kg, date="2026/12/20")
    assert bb.beat(kg, engine=None, config=_cfg()) is None    # 未播种 → 静默


def test_no_clock_fail_soft():
    """无时钟节点：用系统日期判定，不会抛。"""
    kg = _kg()
    bb.ensure_nodes(kg, _cfg())
    assert bb.beat(kg, engine=None, config=_cfg(),
                   now=datetime(2026, 12, 20, 9, 0)) is not None


def test_normalization_variants():
    for s in ("12-20", "12/20", "12月20日", " 12.20 "):
        assert bb._normalize_mmdd(s) == "12-20", s
    for s in ("", "abc", "13-40", "x-y"):
        assert bb._normalize_mmdd(s) == "", s


# ── 6. 泛化：祝福不限于生日 ─────────────────────────────────────────
def test_custom_occasion_forms_blessing():
    """配置一个纪念日 → 命中同样形成 celebrate 意图。"""
    kg = _kg()
    cfg = _cfg(blessing_occasions={"05-20": "纪念日"})
    bb.ensure_nodes(kg, cfg)
    _clock(kg, date="2026/05/20")
    ci = bb.beat(kg, engine=None, config=cfg)
    assert ci is not None
    ea = kg.nodes[ci].extra_attrs
    assert ea["reply_goal"] == "celebrate"
    assert ea["occasion"] == "纪念日"
    assert "祝福场合_纪念日" in ea["basis"]


def test_event_blessing_direct_entry():
    """事件场合：对话层检测到喜讯时直接调 form_blessing()。"""
    kg = _kg()
    cfg = _cfg()
    bb.ensure_nodes(kg, cfg)
    # 事件场合节点不存在 → 先播种（模拟对话层注册）
    kg.add_node(Node(id="祝福场合_喜讯", label="declarative-semantic",
                     graph_space="semantic",
                     extra_attrs={"type": bb.FACT_TYPE,
                                  "occasion": "喜讯", "cognitive_visible": True}))
    ci = bb.form_blessing(kg, engine=None, config=cfg, occasion="喜讯",
                          now=datetime(2026, 11, 23, 10, 0))
    assert ci is not None
    assert kg.nodes[ci].extra_attrs["reply_goal"] == "celebrate"


def test_occasions_independent_idempotence():
    """不同场合各自独立幂等，互不干扰。"""
    kg = _kg()
    cfg = _cfg(blessing_occasions={"01-01": "元旦"})
    bb.ensure_nodes(kg, cfg)
    _clock(kg, date="2027/01/01")
    assert bb.beat(kg, engine=None, config=cfg) is not None
    assert bb.beat(kg, engine=None, config=cfg) is None      # 元旦同年不再
    for n in list(kg.nodes.values()):
        if str(n.id).startswith(bb.CI_ID_PREFIX):
            n.extra_attrs["status"] = "expressed"
    _clock(kg, date="2027/12/20")
    assert bb.beat(kg, engine=None, config=cfg) is not None  # 生日仍可触发


def test_new_master_switch_off():
    """新总闸 blessing_enabled=false 关闭全部场合。"""
    kg = _kg()
    cfg = _cfg(blessing_occasions={"05-20": "纪念日"},
               blessing_enabled=False)
    bb.ensure_nodes(kg, cfg)
    _clock(kg, date="2026/05/20")
    assert bb.beat(kg, engine=None, config=cfg) is None
