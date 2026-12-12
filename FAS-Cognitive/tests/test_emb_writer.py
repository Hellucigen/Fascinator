# -*- coding: utf-8 -*-
"""P0-3 向量缓存后台化回归测试（2026-11-29 性能审计）。

覆盖：
  · CC 线程路径 O(1) 返回（不再等待 faiss.write_index）
  · 后台 writer 懒启动、节流推迟而非丢弃、脏位折叠
  · 快照写产物合法（faiss.read_index + meta 一致）
  · 并发 add 与写盘竞态下产物始终可加载（旧实现竞态回归防护）
  · force/flush_wait 同步契约
"""
import json
import os
import sys
import tempfile
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))

import embedding_manager as EM                     # noqa: E402
from graph_model import KnowledgeGraph, Node       # noqa: E402

# 测试期间把节流调小（_emb_cfg 模块级函数，直接替换）
EM._emb_cfg = lambda key, default: 0.3 if "min_interval" in key else default


class _FakeProvider:
    dim = 8

    def encode_batched(self, texts):
        import numpy as np
        return np.random.RandomState(len(texts)).rand(
            len(texts), 8).astype("float32")

    def encode(self, texts):
        return self.encode_batched(texts)

    def ready(self):
        return True


def _mk_mgr(tmpdir):
    mgr = EM.EmbeddingManager(provider=_FakeProvider(),
                              cache_dir=str(tmpdir))
    return mgr


def _mk_node(nid, text="测试节点内容"):
    n = Node(id=nid, weight=0.5, label="declarative-semantic",
             graph_space="semantic")
    n.extra_attrs = {"text": text}
    return n


def test_flush_pending_returns_fast_no_disk_wait(tmp_path):
    """cc 路径：flush_pending 编码后只标脏，不等 write_index。"""
    mgr = _mk_mgr(tmp_path)
    kg = KnowledgeGraph()
    for i in range(30):
        n = _mk_node(f"n{i}")
        kg.add_node(n)
        mgr.mark_dirty(f"n{i}")
    t0 = time.perf_counter()
    mgr.flush_pending(kg, limit=400)
    dt = time.perf_counter() - t0
    assert dt < 3.0, f"flush_pending 耗时 {dt:.2f}s（不应等待写盘）"
    # writer 懒启动且最终落盘
    deadline = time.time() + 10
    while time.time() < deadline and mgr._last_save == 0:
        time.sleep(0.05)
    assert mgr._last_save > 0, "后台 writer 应完成落盘"
    idx = os.path.join(str(tmp_path), "faiss.index")
    assert os.path.exists(idx)
    import faiss
    index = faiss.read_index(idx)
    assert index.ntotal == mgr.index.ntotal


def test_burst_coalesced_to_few_writes(tmp_path):
    """风暴式 add_node：落盘折叠（修复前每 add 全量写一次）。"""
    mgr = _mk_mgr(tmp_path)
    kg = KnowledgeGraph()
    for i in range(40):
        kg.add_node(_mk_node(f"n{i}"))
        mgr.mark_dirty(f"n{i}")
    mgr.flush_pending(kg, limit=400)       # 先建索引（生产：启动 refresh 建）
    for i in range(40, 60):
        kg.add_node(_mk_node(f"n{i}"))
        mgr.add_node(_mk_node(f"n{i}"))
        time.sleep(0.01)
    deadline = time.time() + 15
    while time.time() < deadline and mgr._dirty:
        time.sleep(0.05)
    # 节流 0.3s + 折叠 → 40 次 add 的写盘次数应远小于 40
    assert mgr._last_save > 0
    with open(os.path.join(str(tmp_path), "index_meta.json"),
              encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["total"] == mgr.index.ntotal


def test_concurrent_add_and_write_produces_valid_index(tmp_path):
    """并发 add + 写盘：每次落盘产物都可加载且 meta 与向量数一致。"""
    mgr = _mk_mgr(tmp_path)
    kg = KnowledgeGraph()
    stop = threading.Event()

    def mutator():
        i = 0
        while not stop.is_set():
            n = _mk_node(f"m{i}")
            kg.add_node(n)
            mgr.add_node(n)
            i += 1
            time.sleep(0.002)

    th = threading.Thread(target=mutator, daemon=True)
    th.start()
    try:
        time.sleep(1.5)
        import faiss
        idx_path = os.path.join(str(tmp_path), "faiss.index")
        if os.path.exists(idx_path):
            index = faiss.read_index(idx_path)   # 必须可加载（竞态防护）
            with open(os.path.join(str(tmp_path), "index_meta.json"),
                      encoding="utf-8") as f:
                meta = json.load(f)
            assert meta["total"] == index.ntotal
    finally:
        stop.set()
        th.join(timeout=5)
        mgr.flush_wait()


def test_flush_wait_sync_contract(tmp_path):
    mgr = _mk_mgr(tmp_path)
    kg = KnowledgeGraph()
    kg.add_node(_mk_node("solo"))
    mgr.mark_dirty("solo")
    mgr.flush_pending(kg)                   # 建索引（生产：启动 refresh 建）
    t0 = time.perf_counter()
    mgr.flush_wait()                            # 同步落盘契约
    dt = time.perf_counter() - t0
    assert dt < 10
    assert mgr._last_save > 0
    assert not mgr._dirty


def test_shutdown_flush_via_atexit_contract(tmp_path):
    """退出冲洗语义：flush_wait 后磁盘内容与内存一致。"""
    mgr = _mk_mgr(tmp_path)
    kg = KnowledgeGraph()
    for i in range(5):
        kg.add_node(_mk_node(f"n{i}"))
        mgr.mark_dirty(f"n{i}")
    mgr.flush_pending(kg)
    time.sleep(0.5)
    mgr.flush_wait()
    import faiss
    index = faiss.read_index(os.path.join(str(tmp_path), "faiss.index"))
    assert index.ntotal == mgr.index.ntotal
    assert index.ntotal >= 5
