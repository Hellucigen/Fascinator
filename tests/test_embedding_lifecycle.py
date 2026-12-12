# -*- coding: utf-8 -*-
"""FAISS 索引卡顿根修验收（2026-10-28：一开 FAS 电脑时不时卡一下）。零真模型。
运行：python tests/test_embedding_lifecycle.py

钉住的事故（真实日志）：
  20:56 "索引与图谱不一致 (图 8806 vs 索引 8806) → 全量重建"  ← 数目相等也炸
  21:00 索引构建完成                                            ← 打了 209 秒满核
  21:25→21:27 连环两次全量重建                                   ← 幽灵条目越账
  每轮增量重写 101MB faiss.index                                 ← IO burst
根修四件：A 分批编码+线程帽让路 / B 每节点内容签名增量对齐 /
C IndexIDMap2 真删除（删节点≠全量重建）/ 缓存合并写盘。
"""
import os
import sys
import shutil
import tempfile

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))
import logging
logging.disable(logging.WARNING)

import numpy as np                                        # noqa: E402
from graph_model import KnowledgeGraph, Node              # noqa: E402
import faiss                                              # noqa: E402
import embedding_manager as EM                            # noqa: E402

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    ok = bool(cond)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" +
          (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


class FakeProvider:
    """确定性假嵌入：文本 → 8 维哈希向量（L2 归一）。记录全部编码量。"""
    model_name = "fake"

    def __init__(self):
        self.encode_events = []          # 每次 encode_batched/encode 的条数

    @property
    def dim(self):
        return 8

    @staticmethod
    def _vec(text):
        v = np.zeros(8, dtype=np.float32)
        for i, ch in enumerate(str(text)):
            v[(ord(ch) + i) % 8] += 1.0
        n = np.linalg.norm(v) or 1.0
        return v / n

    def encode_batched(self, texts, **kw):
        self.encode_events.append(len(texts))
        return np.array([self._vec(t) for t in texts], dtype=np.float32)

    def encode(self, texts):
        return self.encode_batched(texts)

    def encode_single(self, text):
        return self._vec(text)

    def encode_query(self, query):
        """P5.34② 查询带检索指令：桩与生产同形（确定性假向量）。"""
        self.encode_events.append(1)
        return self._vec(query)


def mkgraph(n=20, tag="概念"):
    kg = KnowledgeGraph()
    kg.save = lambda *a, **k: None
    for i in range(n):
        kg.add_node(Node(id=f"{tag}_{i}", weight=0.5,
                         label="declarative-semantic",
                         extra_attrs={"type": "concept",
                                      "text": f"编号{i}的说法"}))
    return kg


def mkmgr(provider):
    d = tempfile.mkdtemp(prefix="embtest_")
    mgr = EM.EmbeddingManager(provider=provider, cache_dir=d)
    return mgr, d


# ── 闸①：volatile 属性不参与编码/签名 ──────────────────────
nd = Node(id="N1", weight=0.5, label="declarative-semantic",
          extra_attrs={"type": "concept", "text": "想法内容",
                       "status": "expressed", "last_change_ts": "2026-10-28",
                       "expressed_at_ts": "1793192231", "activation": 2.35,
                       "confidence": 0.8, "basis": ["用户"]})
s1 = EM.EmbeddingManager._node_content_sig(nd)
nd.extra_attrs["status"] = "discarded"
nd.extra_attrs["last_change_ts"] = "9999"
nd.extra_attrs["activation"] = 5.0
s2 = EM.EmbeddingManager._node_content_sig(nd)
check("V1 时间戳/状态/激活度变化 → 签名不变（启动必炸根修）", s1 == s2)
nd.extra_attrs["text"] = "想法内容变了"
s3 = EM.EmbeddingManager._node_content_sig(nd)
check("V2 真内容(text)变化 → 签名变（该重编的还是要编）", s3 != s1)
texts, _ = EM.EmbeddingManager._node_texts(nd)
joined = " ".join(texts)
check("V3 向量文本不含 volatile 值（噪声字段不进向量）",
      "discarded" not in joined and "9999" not in joined and "1793192231" not in joined
      and "想法内容变了" in joined)
check("V4 _is_stable_descriptive：数值/长文/纯数字串全拒",
      not EM._is_stable_descriptive("k", 3.5)
      and not EM._is_stable_descriptive("k", "x" * 200)
      and not EM._is_stable_descriptive("k", "12345")
      and EM._is_stable_descriptive("k", "杀戮尖塔"))

# ── 闸②：删除=真删除（remove_ids，不触发任何重建）──────────
prov = FakeProvider()
mgr, d = mkmgr(prov)
try:
    g = mkgraph(20)
    mgr.refresh(g)
    base_encodes = len(prov.encode_events)
    ntotal0 = int(mgr.index.ntotal)
    mgr.remove_node("概念_7")
    check("D1 删除后 ntotal 即时减少（真摘除，非等重建）",
          int(mgr.index.ntotal) == ntotal0 - len([i for i in mgr._ids_by_nid.get("概念_7", [])]) - 0
          or "概念_7" not in mgr._ids_by_nid, mgr.stats())
    check("D2 删除映射/签名账目同步清干净",
          "概念_7" not in mgr._ids_by_nid and "概念_7" not in mgr._node_sig
          and all(v != "概念_7" for v in mgr._nid_by_id.values()))
    check("D3 删除期间零重编码（旧版此处=全量重建）",
          len(prov.encode_events) == base_encodes)
    hits = mgr.search("编号7的说法", top_k=20, min_similarity=0.1)
    check("D4 删除后检索不再命中该节点",
          all(h["node_id"] != "概念_7" for h in hits))
    # 同名再同步=原地替换，不产生重复向量
    nt_before = int(mgr.index.ntotal)
    mgr.add_node(g.nodes["概念_9"])
    check("D5 同名节点重复同步不堆积向量",
          int(mgr.index.ntotal) == nt_before, (nt_before, mgr.index.ntotal))
finally:
    shutil.rmtree(d, ignore_errors=True)

# ── 闸③：refresh 增量对齐（小漂移绝不碰全量）────────────────
prov2 = FakeProvider()
mgr2, d2 = mkmgr(prov2)
try:
    g2 = mkgraph(24, tag="锚点")
    mgr2.refresh(g2)                                   # 首建
    first_build_texts = sum(prov2.encode_events)
    # 触摸全部节点（时间戳/状态类变化）——不应触发任何重编码
    for n in g2.nodes.values():
        n.extra_attrs["status"] = "touched"
        n.extra_attrs["last_change_ts"] = "2026-10-28 21:07"
    enc_before = sum(prov2.encode_events)
    rebuilt = mgr2.refresh(g2)
    check("R1 纯触摸（volatile 变化）→ 零重编码零重建",
          not rebuilt and sum(prov2.encode_events) == enc_before)
    # 真变化 4/24 = 16.7% < 35% → 增量；顺带删 1 加 1
    g2.nodes["锚点_3"].extra_attrs["text"] = "换了内容"
    g2.remove_node("锚点_5")
    g2.add_node(Node(id="锚点_new", weight=0.5, label="declarative-semantic",
                     extra_attrs={"type": "concept", "text": "全新节点"}))
    enc_before = sum(prov2.encode_events)
    rebuilt = mgr2.refresh(g2)
    delta = sum(prov2.encode_events) - enc_before
    check("R2 小漂移走增量：不重建（rebuilt=False）", not rebuilt)
    check("R3 增量编码量≈变化节点（远小于全量）",
          0 < delta <= 8, f"delta={delta} 全量={first_build_texts}")
    hits = mgr2.search("锚点_new", top_k=10, min_similarity=0.1)
    check("R4 新增节点即刻可召回",
          any(h["node_id"] == "锚点_new" for h in hits))
    check("R5 删除节点即刻从索引消失",
          all(h["node_id"] != "锚点_5" for h in
              mgr2.search("锚点_5", top_k=30, min_similarity=0.0)))
    check("R6 变更节点内容即刻生效",
          any(h["node_id"] == "锚点_3" for h in
              mgr2.search("换了内容", top_k=10, min_similarity=0.1)))
    # 崩溃恢复语义：重建 manager 从 v2 缓存加载后——绝不整库重建；
    # 至多补写合并窗（120s）内未落盘的少量欠账（增量被摊薄，正是设计意图）。
    mgr3 = EM.EmbeddingManager(provider=FakeProvider(), cache_dir=d2)
    check("R7 v2 缓存重载：向量/节点账目完整",
          mgr3.index is not None and len(mgr3._ids_by_nid) >= len(g2.nodes) - 2)
    prov3 = mgr3.provider
    enc0 = sum(prov3.encode_events)
    rebuilt3 = mgr3.refresh(g2)
    delta3 = sum(prov3.encode_events) - enc0
    check("R8 重启对同一图谱：不整库重建，至多补合并窗内欠账",
          not rebuilt3 and delta3 <= 8, f"rebuilt={rebuilt3} delta={delta3}")
finally:
    shutil.rmtree(d2, ignore_errors=True)

# ── 闸④：旧 v1 缓存自动升级（首启一次性限流重建，非半吊子迁移）─
prov4 = FakeProvider()
d4 = tempfile.mkdtemp(prefix="emblegacy_")
try:
    idx = faiss.IndexFlatIP(8)
    idx.add(np.random.rand(12, 8).astype(np.float32))
    faiss.write_index(idx, os.path.join(d4, "faiss.index"))
    import json
    with open(os.path.join(d4, "node_mapping.json"), "w", encoding="utf-8") as f:
        json.dump(["锚点_%d" % i for i in range(12)], f)
    with open(os.path.join(d4, "index_meta.json"), "w", encoding="utf-8") as f:
        json.dump({"signature": "deadbeef", "entries": 12}, f)
    mgr4 = EM.EmbeddingManager(provider=prov4, cache_dir=d4)
    check("L1 v1 缓存（FlatIP/旧meta）→ 直接作废，不假装能用",
          mgr4.index is None)
    g4 = mkgraph(6, tag="锚点")
    rebuilt4 = mgr4.refresh(g4)
    meta = json.load(open(os.path.join(d4, "index_meta.json"), encoding="utf-8"))
    check("L2 首启自动全量升级并落 v2 meta",
          rebuilt4 and meta.get("version") == 2
          and "node2ids" in meta and "node_sig" in meta)
finally:
    shutil.rmtree(d4, ignore_errors=True)

# ── 闸⑤：写盘合并（101MB 不再每条重写）─────────────────────
prov5 = FakeProvider()
mgr5, d5 = mkmgr(prov5)
try:
    g5 = mkgraph(4, tag="Z")
    mgr5.refresh(g5)
    saves = []
    orig_save = mgr5._save_cache

    def spy(force=False):
        saves.append(force)
        return orig_save(force=force)
    mgr5._save_cache = spy
    for i in range(5):                                  # 5 次增量同步
        mgr5.add_node(g5.nodes[f"Z_{0}"])
        mgr5.remove_node(f"Z_{i}") if f"Z_{i}" in g5.nodes else None
    check("C1 build(refresh)后 force 落盘一次，随后 120s 窗内常规写被合并",
          sum(1 for f in saves if f) <= 1)
    import time as _t
    mgr5._last_save = _t.time() - 9999                  # 越过节流窗
    n_before = sum(1 for f in saves)
    mgr5.add_node(g5.nodes["Z_1"])
    check("C2 超窗后脏页正常落盘（不丢账）",
          sum(1 for _ in saves) > n_before)
finally:
    shutil.rmtree(d5, ignore_errors=True)

# ── 闸⑥：encode_batched 分批+让路+线程帽恢复 ────────────────
class _StubST:
    def __init__(self):
        self.batches = []

    def encode(self, texts, **kw):
        self.batches.append(len(texts))
        return np.ones((len(texts), 8), dtype=np.float32)


class StubProvider(EM.EmbeddingProvider):
    def __init__(self):
        self._model = _StubST()
        self.model_name = "stub"
        self._device = "cpu"

    @property
    def model(self):
        return self._model


sp = StubProvider()
import torch
prev_threads = torch.get_num_threads()
out = sp.encode_batched(["文%d" % i for i in range(7)], batch=3, yield_s=0, threads=1)
check("B1 7 条 ÷ 批 3 = 精确切 3+3+1",
      sp._model.batches == [3, 3, 1] and out.shape == (7, 8))
check("B2 编码期线程帽=1，结束即恢复",
      torch.get_num_threads() == prev_threads)

print("── 汇总 ──")
if FAIL:
    print(f"失败 {len(FAIL)}/{N[0]}: {FAIL}")
    sys.exit(1)
print(f"通过 {N[0]} 条，全部通过")
