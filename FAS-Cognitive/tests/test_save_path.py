# -*- coding: utf-8 -*-
"""P0-2 保存链修复的回归测试（2026-11-29 性能审计）。

覆盖：
  · 意外缩小保险 v2：基数基线触发备份；头部损坏拒绝保存；语义不回退
  · to_dict 锁范围：转换期间 kg._lock 可被其他线程获取（持锁≈引用快照）
  · SaveCoalescer：非阻塞投递/折叠/推迟而非丢弃/force 越流/wait 契约/
    失败不推进节流钟
  · 保存一致性：并发修改下 save 产物始终是合法 JSON 且节点数守恒
"""
import json
import os
import sys
import tempfile
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))            # FAS-Cognitive/

from graph_model import KnowledgeGraph, Node, Edge    # noqa: E402
from save_coalescer import SaveCoalescer              # noqa: E402


def _mk_kg(n_nodes=20):
    kg = KnowledgeGraph()
    for i in range(n_nodes):
        kg.add_node(Node(id=f"n{i}", weight=0.5,
                         label="declarative-semantic", graph_space="semantic"))
    for i in range(n_nodes - 1):
        kg.add_edge(Edge(src=f"n{i}", dst=f"n{i+1}", relation="涉及",
                         weight=0.35))
    return kg


# ── 缩小平保险 v2 ────────────────────────────────────────────────

def test_shrink_guard_backup_on_baseline_shrink(tmp_path):
    p = str(tmp_path / "g.json")
    kg = _mk_kg(100)
    kg._file_nodes_baseline = 100          # 模拟 load 时记录的旧文件基数
    assert kg.save(p) is not False
    # 内存图被清空（事故场景：空图覆写）
    kg.nodes.clear()
    kg.edges.clear()
    kg.rebuild_indexes()
    kg._file_nodes_baseline = 100
    kg.save(p)
    baks = [f for f in os.listdir(tmp_path) if ".bak.shrink_" in f]
    assert baks, "缩小保险应留副本"


def test_shrink_guard_no_false_positive_on_growth(tmp_path):
    p = str(tmp_path / "g.json")
    kg = _mk_kg(20)
    kg.save(p)
    for i in range(20, 120):               # 正常增长不触发备份
        kg.add_node(Node(id=f"n{i}", weight=0.5))
    kg.save(p)
    assert not [f for f in os.listdir(tmp_path) if ".bak.shrink_" in f]


def test_corrupt_head_rejects_save(tmp_path):
    p = str(tmp_path / "g.json")
    with open(p, "w", encoding="utf-8") as f:
        f.write("garbage not json")
    kg = _mk_kg(10)
    assert kg.save(p) is False             # 头部损坏 → 拒绝（留副本）
    baks = [f for f in os.listdir(tmp_path) if ".bak.unreadable_" in f]
    assert baks


def test_load_records_baseline(tmp_path):
    p = str(tmp_path / "g.json")
    kg = _mk_kg(100)
    assert kg.save(p) is not False
    kg2 = KnowledgeGraph.load(p)
    assert kg2._file_nodes_baseline == 100
    # 事故场景复现：classmethod 误用（load 结果被丢弃）→ 保存空图 → 备份
    KnowledgeGraph.load(p)                 # 返回值被丢弃（原事故写法）
    kg.nodes.clear()
    kg._file_nodes_baseline = 100
    kg.save(p)
    assert [f for f in os.listdir(tmp_path) if ".bak.shrink_" in f]


# ── to_dict 锁范围 ───────────────────────────────────────────────

def test_to_dict_does_not_hold_lock_during_conversion(tmp_path):
    """转换被人为拖慢时，其他线程仍能在短时间内拿到 kg._lock。"""
    kg = _mk_kg(300)
    orig = Node.to_dict
    def slow_to_dict(self):
        time.sleep(0.002)                  # 300 节点 × 2ms = 600ms 转换
        return orig(self)
    Node.to_dict = slow_to_dict
    try:
        lock_wait = {"s": None}

        def probe():
            time.sleep(0.05)               # 等 to_dict 进入转换段
            t0 = time.perf_counter()
            with kg._lock:
                lock_wait["s"] = time.perf_counter() - t0

        th = threading.Thread(target=probe, daemon=True)
        t0 = time.perf_counter()
        th.start()
        d = kg.to_dict()
        total = time.perf_counter() - t0
        th.join(timeout=5)
        assert len(d["nodes"]) == 300
        # 转换总耗时 ~600ms；旧实现锁会被持有 ~600ms → probe 等待同样量级。
        # 新实现持锁仅引用快照（<20ms），probe 应在 100ms 内拿到锁。
        assert total > 0.3, "拖慢补丁应生效"
        assert lock_wait["s"] is not None and lock_wait["s"] < 0.15, \
            f"to_dict 持锁时间过长: {lock_wait['s']}"
    finally:
        Node.to_dict = orig


# ── SaveCoalescer ───────────────────────────────────────────────

def test_coalescer_enqueue_is_nonblocking_and_writes():
    done = {"n": 0}
    cv = threading.Condition()
    def write_fn():
        with cv:
            done["n"] += 1
            cv.notify_all()
        return True
    sc = SaveCoalescer(write_fn, min_interval_s=0.0)
    sc.start()
    t0 = time.perf_counter()
    sc.enqueue()
    assert time.perf_counter() - t0 < 0.5, "enqueue 必须非阻塞"
    with cv:
        cv.wait(timeout=5)
    assert done["n"] == 1


def test_coalescer_defer_not_drop():
    """窗口内的非 force 请求：不丢弃，窗口结束后补写。"""
    writes = {"n": 0}
    cv = threading.Condition()
    def write_fn():
        with cv:
            writes["n"] += 1
            cv.notify_all()
        return True
    sc = SaveCoalescer(write_fn, min_interval_s=0.6)
    sc.start()
    sc.enqueue()                            # 立即写（首写不限）
    with cv:
        cv.wait(timeout=5)
    assert writes["n"] == 1
    sc.enqueue()                            # 窗口内 → defer（不丢弃）
    time.sleep(0.05)
    assert writes["n"] == 1                 # 窗口内确实没写
    with cv:
        cv.wait(timeout=3)                  # 窗口结束后补写
    assert writes["n"] == 2


def test_coalescer_coalesces_burst():
    """风暴式投递折叠为最少次数的写（而非每请求一写）。"""
    writes = {"n": 0}
    cv = threading.Condition()
    def slow_write_fn():
        time.sleep(0.2)                    # 写盘慢 → 折叠窗口打开
        with cv:
            writes["n"] += 1
            cv.notify_all()
        return True
    sc = SaveCoalescer(slow_write_fn, min_interval_s=0.0)
    sc.start()
    for _ in range(10):
        sc.enqueue()
        time.sleep(0.01)
    deadline = time.time() + 5
    while time.time() < deadline and sc.pending:
        time.sleep(0.02)
    assert 1 <= writes["n"] <= 4, writes    # 折叠生效（修复前=10）


def test_coalescer_force_wait_contract():
    done = {"n": 0}
    def write_fn():
        time.sleep(0.05)
        done["n"] += 1
        return True
    sc = SaveCoalescer(write_fn, min_interval_s=60.0)
    sc.start()
    t0 = time.perf_counter()
    sc.enqueue(force=True, wait=True)       # 越过节流 + 阻塞到写完
    dt = time.perf_counter() - t0
    assert dt >= 0.05 and done["n"] == 1


def test_coalescer_failure_keeps_retry_window():
    """写失败不推进节流钟 → 同窗口内重试不被节流挡住。"""
    state = {"fail": True, "n": 0}
    def flaky_fn():
        state["n"] += 1
        return not state["fail"]
    sc = SaveCoalescer(flaky_fn, min_interval_s=60.0)
    sc.start()
    sc.enqueue()
    deadline = time.time() + 3
    while time.time() < deadline and not state["n"]:
        time.sleep(0.02)
    assert state["n"] == 1                  # 首写失败
    sc.enqueue()
    deadline = time.time() + 3
    while time.time() < deadline and state["n"] < 2:
        time.sleep(0.02)
    assert state["n"] == 2                  # 失败后重试不被节流丢弃


# ── 并发保存一致性 ───────────────────────────────────────────────

def test_save_consistent_under_concurrent_mutation(tmp_path):
    """写盘期间持续增删节点：产物始终是合法 JSON；节点数与基线守恒语义。"""
    p = str(tmp_path / "g.json")
    kg = _mk_kg(200)
    stop = threading.Event()

    def mutator():
        i = 1000
        while not stop.is_set():
            kg.add_node(Node(id=f"m{i}", weight=0.5))
            if i % 3 == 0:
                kg.add_edge(Edge(src="n0", dst=f"m{i}", relation="涉及",
                                 weight=0.3))
            i += 1
            time.sleep(0.001)

    th = threading.Thread(target=mutator, daemon=True)
    th.start()
    try:
        for _ in range(3):
            n_before, e_before = len(kg.nodes), len(kg.edges)
            r = kg.save(p)
            assert r is not False
            with open(p, encoding="utf-8") as f:
                d = json.load(f)           # 必须始终是合法 JSON（崩溃安全）
            # 快照计数介于保存前与当前之间（mutator 单调增长，可能已再增）
            assert n_before <= len(d["nodes"]) <= len(kg.nodes)
            assert e_before <= len(d["edges"]) <= len(kg.edges)
            time.sleep(0.05)
    finally:
        stop.set()
        th.join(timeout=5)
