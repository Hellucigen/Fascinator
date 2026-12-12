# embedding_manager.py — Embedding Retrieval Layer for Fascinator
# FAISS + BGE embeddings for semantic node lookup
# 只负责找到激活入口，不替代扩散引擎

import os
import json
import logging
import threading
import numpy as np
from typing import Optional

logger = logging.getLogger(__name__)

# faiss 在 import 时会先尝试加载 AVX2 版 SWIG 模块再回退，并把这两步都打成
# INFO。faiss-cpu 的 Windows wheel 里只有 swigfaiss（无 swigfaiss_avx2），
# 所以每次启动都会出现"Loading faiss with AVX2 support." +
# "Could not load library with AVX2 support due to: ModuleNotFoundError"
# ——看着像故障，其实是正常回退：回退后的构建功能完整（本图索引只有几千条
# 512 维向量，AVX2 与否无感）。这里按掉这条噪音，warning/error 仍照常输出。
logging.getLogger("faiss.loader").setLevel(logging.WARNING)



def _resolve_local_model_path() -> str:
    """Resolve BGE model path: E:/Models > env var > HuggingFace fallback.

    P5.34 升级：bge-small-zh → bge-base-zh-v1.5（768 维，检索区分度显著
    更高）。bge-base 在场则优先；不在时回退 bge-small（旧索引随之失效，
    refresh 检测 dim 不匹配会自动全量重建——不静默错配）。"""
    central = "E:/Models/bge-base-zh-v1.5"
    if os.path.isdir(central) and any(os.path.exists(os.path.join(
            central, w)) for w in ("model.safetensors", "pytorch_model.bin")):
        return os.path.abspath(central)
    legacy = "E:/Models/bge-small-zh-v1.5"
    if os.path.isdir(legacy):
        return os.path.abspath(legacy)
    env_path = os.environ.get("BGE_MODEL_PATH")
    if env_path and os.path.isdir(env_path):
        return os.path.abspath(env_path)
    return "BAAI/bge-base-zh-v1.5"

def _resolve_embedding_device() -> str:
    """嵌入推理设备：config.embedding_device = auto | cpu | cuda。

    默认 auto（有 CUDA 就用 GPU）。选择理由与实测（RTX 4070 Laptop，
    bge-small-zh，789 条节点文本）：
      全量索引重建：GPU 1.25s vs CPU 8s（GPU 快 6 倍，受益明显）
      单条查询：    GPU 8ms   vs CPU 17ms
    但 GPU 走 WDDM 时首次调用要等显卡从低功耗态唤醒（可到数十秒），
    启动即重建索引的进程会把这笔开销算进启动时间。想稳就显式写 cpu。
    """
    choice = "auto"
    try:
        import config as _cfg
        choice = str(_cfg.DEFAULT_CONFIG.get("embedding_device", "auto")).lower()
    except Exception:
        pass
    if choice == "cpu":
        return "cpu"
    if choice in ("cuda", "gpu"):
        return "cuda"
    try:
        import torch
        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


def _emb_cfg(key, default):
    """运行配置优先（app 对 config 模块就地合并覆盖层/热更新），
    其次 DEFAULT_CONFIG，最后内置默认——模块不 import app，降级安全。"""
    try:
        import config as _c
        try:
            v = _c.get(key)                      # app 的 config 是就地合并 dict
        except Exception:
            v = getattr(_c, "DEFAULT_CONFIG", {}).get(key)
        return default if v is None else v
    except Exception:
        return default


# 参与 embedding 的**稳定描述性属性**判据（2026-10-28 卡顿根因之一）：
# 旧版把 extra_attrs 全量编码进向量——status/last_change_ts/expressed_at_ts/
# basis 这类机器字段既污染向量（向量语义被时间戳噪声稀释），又让"内容没变
# 但节点被触摸过"的全局签名必变 → 每次启动都触发全量重建。
# 现在按类型与命名约定过滤（通用机制，零节点名特判）：只有字符串值的、
# 不在 volatile 名单、不以 _ts/_at 结尾、且不是纯数字/时间戳形态的属性
# 才参与编码与签名。
_VOLATILE_ATTR_KEYS = frozenset({
    "status", "created", "updated", "last_access", "last_change_ts",
    "confidence", "expressed_text", "expressed_at", "basis", "scene",
    "truncation_retries", "hallucination_flag", "activation", "priority",
    "retries", "attempts", "delivered", "seen", "target",
})


def _is_stable_descriptive(key, value) -> bool:
    if not isinstance(value, str):
        return False                 # 数字/布尔/列表/字典：易变且无语义增益
    if key in _VOLATILE_ATTR_KEYS:
        return False
    if key.endswith("_ts") or key.endswith("_at"):
        return False
    s = value.strip()
    if not (1 <= len(s) <= 160):
        return False
    if s.isdigit() or s.replace(".", "", 1).lstrip("-").isdigit():
        return False                 # 纯数值形态
    compact = (s[:19].replace("-", "").replace("/", "").replace(":", "")
               .replace(" ", "").replace("T", ""))
    if compact.isdigit():
        return False                 # 时间戳形态
    return True


class EmbeddingProvider:
    """Embedding 模型封装，未来可替换"""

    def __init__(self, model_name: str = None):
        self.model_name = model_name or _resolve_local_model_path()
        self._model = None
        self._device = _resolve_embedding_device()

        logger.info(f"[Embedding] Provider init: {self.model_name} (device={self._device})")

    @property
    def model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(self.model_name, device=self._device)
        return self._model

    @property
    def dim(self) -> int:
        return self.model.get_sentence_embedding_dimension()

    def encode(self, texts: list) -> np.ndarray:
        return self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False)

    def encode_single(self, text: str) -> np.ndarray:
        return self.encode([text])[0]

    # P5.34②：bge v1.5 官方检索用法——查询侧加指令前缀（s2p 场景），
    # 节点文本（passage 侧）不加。一行提升短查询的检索区分度。
    RETRIEVAL_QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："

    def encode_query(self, query: str) -> np.ndarray:
        """检索查询专用编码（带 bge v1.5 官方指令前缀）。"""
        return self.encode([self.RETRIEVAL_QUERY_INSTRUCTION + query])[0]

    def encode_batched(self, texts, batch=None, yield_s=None, threads=None):
        """大批量编码的分批+限流版（2026-10-28）。一次性 encode 数万条会
        让 torch 吃满全部核心数分钟——正是"电脑时不时卡一下"的主发作。
        分小批、批间主动让出 CPU、并把 torch 内部线程临时压到 threads
        （默认可由 embedding_rebuild_threads 配置），前台始终有余核。"""
        import time as _t
        batch = int(batch if batch is not None
                    else _emb_cfg("embedding_encode_batch", 256))
        yield_s = (float(yield_s if yield_s is not None
                         else _emb_cfg("embedding_batch_yield_s", 0.05)))
        if threads is None:
            threads = _emb_cfg("embedding_rebuild_threads", 2)
        prev = None
        try:
            import torch
            if threads:
                prev = torch.get_num_threads()
                torch.set_num_threads(max(1, int(threads)))
        except Exception:
            prev = None
        try:
            chunks = []
            n = max(1, batch)
            for i in range(0, len(texts), n):
                chunks.append(self.encode(texts[i:i + n]))
                if yield_s and i + n < len(texts):
                    _t.sleep(yield_s)
            if not chunks:
                return np.zeros((0, self.dim), dtype=np.float32)
            return (chunks[0] if len(chunks) == 1
                    else np.vstack(chunks)).astype(np.float32)
        finally:
            if prev is not None:
                try:
                    import torch
                    torch.set_num_threads(prev)
                except Exception:
                    pass


class EmbeddingManager:
    """节点 Embedding 索引管理器。

    2026-10-28 重写（"一开 FAS 电脑时不时卡一下"根因修复）：
      ① FAISS 换 IndexIDMap2(IndexFlatIP)——支持按 id 真删与原地重加，
         删除节点不再触发全量重建（旧 IndexFlatIP 不能摘向量，一删就重建
         数万条，正是 burst 元凶）。
      ② 编码全部走 encode_batched（分批+让核+线程帽），不再一次吃满全核。
      ③ 启动改按**每节点内容签名**增量对齐，只编码真变化的节点；volatile
         属性（status/时间戳/激活度…）不参与签名也不进向量，消除"每次启动
         必然全量重建"。
      ④ 缓存合并写盘（≥embedding_cache_min_interval_s 才落），不再每增一条
         就重写 101MB。
    """

    def __init__(self, provider: EmbeddingProvider = None, cache_dir: str = "data/faiss"):
        self.provider = provider or EmbeddingProvider()
        self.cache_dir = cache_dir
        self.index = None                       # IndexIDMap2(IndexFlatIP)
        self.node_mapping: list = []            # 兼容字段：现仅作 id→node_id 派生视图
        self._nid_by_id: dict = {}              # int64 faiss id → node_id
        self._ids_by_nid: dict = {}             # node_id → [faiss id, ...]
        self._next_id: int = 0                  # 单调递增 id 分配器
        self._node_sig: dict = {}               # node_id → 内容签名（仅稳定属性）
        self._epistemic: dict = {}              # ABR-2: node_id → 认识论状态
        self._pending: list[str] = []           # 待增量索引的节点 id（图写入侧登记）
        self._dirty: bool = False               # 有未落盘变更
        self._last_save: float = 0.0            # 上次写盘时刻（合并写盘用）
        self._lock = threading.RLock()
        # P0-3（2026-11-29 性能审计）：落盘后台化——
        #   · _disk_dirty：有待落盘变更（writer 唤醒条件）
        #   · _mut_epoch：索引结构变更计数（快照一致性判定）
        #   · _writer_thread：懒启动的后台写盘线程；CC tick 从此只做
        #     O(1) 标脏，faiss.write_index（862MB，~3-5s）全部在其上执行
        self._disk_dirty: bool = False
        self._mut_epoch: int = 0
        self._writer_cv = threading.Condition()
        self._writer_thread: threading.Thread = None

        os.makedirs(self.cache_dir, exist_ok=True)
        self._load_cache()

    # ── 构建统一文本 ──────────────────────────────────────

    @staticmethod
    def _build_node_text(node) -> str:
        """节点+属性 → 统一文本（参与 embedding）"""
        parts = [node.id]

        extra = getattr(node, "extra_attrs", {}) or {}
        aliases = extra.get("aliases", [])
        if isinstance(aliases, list):
            parts.extend(aliases)
        elif isinstance(aliases, str):
            parts.append(aliases)

        desc = extra.get("description", "")
        if desc:
            parts.append(desc)

        tags = extra.get("tags", [])
        if isinstance(tags, list):
            parts.extend(tags)
        elif isinstance(tags, str):
            parts.append(tags)

        return " ".join(str(p) for p in parts if p)

    @staticmethod
    def _build_attr_text(node_id: str, key: str, value) -> str:
        v = str(value) if value else ""
        if v and not v.startswith(str(node_id)):
            return f"{node_id} {key} {v}"
        return v

    # ── 索引构建 ──────────────────────────────────────────

    def build_index(self, graph):
        """全量重建 FAISS 索引（首建/损坏时用；日常对齐走 refresh 增量）。

        编码很慢（数万条），不能持有 emb 锁——先快照、再**分批限流编码**、
        最后原子换索引（2026-10-28：旧版一次 encode 全量吃满 10 线程数分钟）。
        """
        texts = []
        owners = []

        # 快照：持 kg 锁只做遍历取值，不动图
        kg_lock = getattr(graph, "_lock", None)
        if kg_lock is not None:
            kg_lock.acquire()
        try:
            nodes_snapshot = list(graph.nodes.values())
        finally:
            if kg_lock is not None:
                kg_lock.release()

        for node in nodes_snapshot:
            try:
                t, _i = self._node_texts(node)
            except Exception:
                continue
            texts.extend(t)
            owners.extend([str(getattr(node, "id", node))] * len(t))

        if not texts:
            logger.warning("[Embedding] 图谱为空（或无可编码文本），跳过索引构建")
            with self._lock:
                self._new_index_locked()
                self._nid_by_id, self._ids_by_nid, self._node_sig = {}, {}, {}
                self._next_id = 0
            return

        vectors = self.provider.encode_batched(texts)

        import faiss
        new_index = faiss.IndexIDMap2(faiss.IndexFlatIP(self.provider.dim))
        ids = np.arange(len(texts), dtype=np.int64)
        new_index.add_with_ids(vectors.astype(np.float32), ids)

        with self._lock:
            self.index = new_index
            self._nid_by_id = {int(i): nid for i, nid in zip(ids, owners)}
            self._ids_by_nid = {}
            for i, nid in zip(ids, owners):
                self._ids_by_nid.setdefault(nid, []).append(int(i))
            self._node_sig = {}
            for node in nodes_snapshot:
                try:
                    self._node_sig[str(getattr(node, "id", node))
                                   ] = self._node_content_sig(node)
                except Exception:
                    pass
            self._next_id = int(len(texts))
            self._pending.clear()
            self._dirty = True
            self._mut_epoch += 1
            self._save_cache(force=True)

        logger.info("[Embedding] 索引构建完成: %d 条目, %d 唯一节点",
                    len(texts), len(self._ids_by_nid))

    # ── 搜索 ──────────────────────────────────────────────

    def search(self, query: str, top_k: int = 20, min_similarity: float = 0.4) -> list:
        """搜索最相似的节点 (返回余弦相似度, 即 L2 归一化后内积)。

        IDMap2 检索返回的是**已删除节点会给出 -1 id**，须过滤；node_id 由
        _nid_by_id 反查（不再是位置下标）。"""
        if self.index is None or not self._nid_by_id:
            return []

        with self._lock:
            if self.index is None or self.index.ntotal == 0:
                return []
            vec = self.provider.encode_query(query).astype(np.float32).reshape(1, -1)  # P5.34②：查询带检索指令
            n_probe = min(top_k * 3, self.index.ntotal)   # 多取些以补被删的坑
            distances, ids = self.index.search(vec, n_probe)

            results = []
            seen = set()
            for _pos, (qid, dist) in enumerate(zip(ids[0], distances[0])):
                if qid < 0:                                # 已删除向量的空位
                    continue
                nid = self._nid_by_id.get(int(qid))
                if nid is None:
                    continue
                sim = float(dist)
                if sim < min_similarity or nid in seen:
                    continue
                # ABR-2：superseded（已被修正的假设）不再进入语义召回——
                # 认知影响力撤销的召回层传导（历史保留在图中可追溯）
                if self._epistemic.get(nid) == "superseded":
                    continue
                seen.add(nid)
                results.append({"node_id": nid, "similarity": round(sim, 4)})
                if len(results) >= top_k:
                    break
            return results

    def search_debug(self, query: str, top_k: int = 10) -> dict:
        """调试搜索：返回候选+距离详情"""
        raw = self.search(query, top_k=top_k, min_similarity=0.0)
        return {
            "query": query,
            "candidates": raw[:top_k],
            "top_hit": raw[0]["node_id"] if raw else None,
            "top_similarity": raw[0]["similarity"] if raw else 0.0,
        }

    # ── 增量对齐 ──────────────────────────────────────────

    def refresh(self, graph):
        """启动/周期性对齐：以**每节点内容签名**做差异对齐，只重编码
        真变化的部分（2026-10-28 根修）。

        旧版拿"全图一条大签名"比对——任何节点时间戳一跳签名就变，加上
        volatile 属性参与编码，启动几乎必然判定不一致 → 全量重建 4.9 万条
        → 开机卡几分钟。现在：
          新增节点 → 增量编码；文本变了 → 摘旧向量重加；图里没了 → remove_ids；
          全部零变化 → 直接复用缓存。只有无索引/首建/漂移比例超阈才全量重建。
        """
        kg_lock = getattr(graph, "_lock", None)
        if kg_lock is not None:
            kg_lock.acquire()
        try:
            nodes_snapshot = list(graph.nodes.values())
        finally:
            if kg_lock is not None:
                kg_lock.release()

        fresh = {}
        for n in nodes_snapshot:
            try:
                # P5.34③ 补丁（启动漂移误判根修）：引擎零件节点整族无文本
                # （_node_texts 已过滤）——它们既不该进索引、更不该在对齐
                # 比对里被算作"新增"：旧写法把 4502 个零件计入 added →
                # 漂移 40%>35% → 每次启动必然全量重建 46 分钟（11-09 11:22 实锤）。
                _texts, _ids = self._node_texts(n)
                if not _texts:
                    continue
                fresh[str(getattr(n, "id", n))] = (n, self._node_content_sig(n))
            except Exception:
                continue

        with self._lock:
            if self.index is None:
                first = True
                changed, added, gone = [], [], []
            else:
                first = False
                known = set(self._ids_by_nid)
                cur = set(fresh)
                gone = sorted(known - cur)
                added = [fresh[nid][0] for nid in sorted(cur - known)]
                changed = [fresh[nid][0] for nid in sorted(cur & known)
                           if self._node_sig.get(nid) != fresh[nid][1]]
                drift = len(added) + len(changed) + len(gone)
                ratio = drift / max(1, len(known))
                full = (self.index.ntotal == 0
                        or ratio > float(_emb_cfg(
                            "embedding_full_rebuild_ratio", 0.35)))
        if first:
            logger.info("[Embedding] 无索引（首建）→ 全量构建（分批限流）")
            self.build_index(graph)
            return True
        if full:
            logger.info("[Embedding] 漂移过大（+新%d ~变%d -删%d / 索引%d，阈值%.0f%%）→ 全量重建",
                        len(added), len(changed), len(gone),
                        len(known), 100 * float(_emb_cfg(
                            "embedding_full_rebuild_ratio", 0.35)))
            self.build_index(graph)
            return True
        if gone or added or changed:
            with self._lock:
                for nid in gone:
                    self._remove_nid_locked(nid)
                self._dirty = True
                self._mut_epoch += 1
                # ABR-2：对齐全量刷新认识论状态表（含未变化节点——
                # superseded 过滤在召回侧按此表判定）
                for nid in graph.nodes:
                    _gn = graph.nodes.get(nid)
                    if _gn is not None:
                        self._epistemic[nid] = str(
                            (_gn.extra_attrs or {}).get("epistemic") or "")
            done = self._sync_nodes(added + changed)
            logger.info("[Embedding] 增量对齐: 摘除%d / 重做%d（新增%d 变更%d）"
                        "，缓存直接复用", len(gone), done, len(added), len(changed))
            self._save_cache()
        else:
            logger.info("[Embedding] 索引命中缓存（签名逐节点一致）: %s", self.stats())
        self.flush_pending(graph)
        return False

    # ── 增量同步（图写入 → 索引跟随）──────────────────────

    def mark_dirty(self, node_id: str):
        """登记待索引节点。只记 id 不编码——图谱写路径不能被 embedding 阻塞。"""
        if not node_id:
            return
        with self._lock:
            self._pending.append(str(node_id))

    def flush_pending(self, graph, limit: int = 400):
        """把待索引节点增量同步进索引（启动时 + 持续认知循环周期性调用）。

        统一走 _sync_nodes（先摘后加）：节点文本改了也正确覆盖，不再像
        旧版 append-only 攒陈旧幽灵向量。**没有"全量重建"分支了**——
        IDMap2 删除是真删除。图谱是唯一真源；失败静默跳过，认知照常。
        """
        with self._lock:
            pending, self._pending = self._pending[:limit], self._pending[limit:]
        if not pending:
            return 0
        seen, todo, gone = set(), [], []
        for nid in pending:
            if nid in seen:
                continue
            seen.add(nid)
            node = graph.nodes.get(nid)
            if node is None:
                gone.append(str(nid))          # 图里已删 → 索引真删（remove_ids）
            else:
                todo.append(node)
        removed = 0
        if gone:
            with self._lock:
                for g in gone:
                    removed += self._remove_nid_locked(g)
        done = self._sync_nodes(todo) if todo else 0
        if done or removed:
            self._save_cache()                 # 合并写盘（间隔未到只是标脏）
            logger.info("[Embedding] 增量同步: 重做%d 摘除%d（待索引剩余 %d）",
                        done, removed, len(self._pending))
        return done + removed

    @staticmethod
    def _node_texts(node):
        """节点 → (文本列表, 对应 node_id 列表)。

        只有**稳定描述性**属性参与编码（见 _is_stable_descriptive）：
        volatile 机器字段进向量既稀释语义又让内容签名永远对不上。
        P5.34③：**引擎零件节点整族跳过**（is_content_scaffold 单一真源
        ——按键编译产物 按下W/W键、执行留痕 搜索记录_N、时间桶等）。
        它们作为语义词条只会污染检索（游戏时 top_k 一半被按键流水占掉），
        事件细节由时间轴承载，不进指纹字典。"""
        from graph_model import is_cognitive_visible as _visible
        nid = getattr(node, "id", str(node))
        # P5.34③：引擎零件（procedural 按键流水/infrastructure/disposition）
        # 与调制镜像不进指纹字典——单一真源复用 is_cognitive_visible。
        # （按键节点 label=procedural：内容缺席；事件细节由时间轴承载。）
        if not _visible(node):
            return [], []
        texts = [EmbeddingManager._build_node_text(node)]
        ids = [nid]
        extra = getattr(node, "extra_attrs", {}) or {}
        for k, v in extra.items():
            if k in ("aliases", "description", "tags"):
                continue
            if not _is_stable_descriptive(k, v):
                continue
            at = EmbeddingManager._build_attr_text(nid, k, v)
            if at.strip():
                texts.append(at)
                ids.append(nid)
        return texts, ids

    @staticmethod
    def _node_content_sig(node) -> str:
        """节点内容签名 = 其参与编码的全部文本之哈希。与 _node_texts 同源
        ——文本没变=节点没变，触摸时间戳不算变（启动对齐只重编码真变化）。"""
        import hashlib
        h = hashlib.sha1()
        for t in EmbeddingManager._node_texts(node)[0]:
            h.update(str(t).encode("utf-8"))
            h.update(b"\x1e")
        return h.hexdigest()

    # ── IDMap 原子（调用方须持 self._lock）──────────────────

    def _remove_nid_locked(self, nid: str) -> int:
        """按节点摘除其全部向量（IDMap2.remove_ids，无需重建）。"""
        ids = self._ids_by_nid.pop(str(nid), None)
        if not ids or self.index is None:
            self._node_sig.pop(str(nid), None)
            return 0
        import numpy as _np
        arr = _np.array(sorted(ids), dtype=_np.int64)
        try:
            self.index.remove_ids(arr)
        except Exception as e:
            logger.warning("[Embedding] remove_ids 失败（保留旧向量，"
                           "注入侧存在性校验兜底）: %s", e)
        for i in ids:
            self._nid_by_id.pop(i, None)
        self._node_sig.pop(str(nid), None)
        return len(ids)

    def _new_index_locked(self):
        import faiss
        self.index = faiss.IndexIDMap2(faiss.IndexFlatIP(self.provider.dim))

    @staticmethod
    def _texts_sig(texts) -> str:
        import hashlib
        h = hashlib.sha1()
        for t in texts:
            h.update(str(t).encode("utf-8"))
            h.update(b"\x1e")
        return h.hexdigest()

    def _sync_nodes(self, nodes) -> int:
        """给一组节点重做向量（先摘后加）。编码在**锁外**分批限流完成，
        锁内只做 id 分配与 add_with_ids——search 永不被大批编码阻塞。"""
        items = []
        for n in nodes:
            try:
                texts, _ids = self._node_texts(n)
            except Exception:
                continue
            if texts:
                items.append((str(getattr(n, "id", n)), texts))
        if not items:
            return 0
        all_texts = [t for _nid, ts in items for t in ts]
        vecs = self.provider.encode_batched(all_texts)
        import numpy as _np
        with self._lock:
            if self.index is None:
                self._new_index_locked()
            off = 0
            for nid, ts in items:
                self._remove_nid_locked(nid)
                k = len(ts)
                ids = list(range(self._next_id, self._next_id + k))
                self._next_id += k
                chunk = _np.ascontiguousarray(vecs[off:off + k], dtype=_np.float32)
                self.index.add_with_ids(
                    chunk, _np.array(ids, dtype=np.int64))
                off += k
                self._ids_by_nid[nid] = ids
                for i in ids:
                    self._nid_by_id[i] = nid
                self._node_sig[nid] = self._texts_sig(ts)
                # ABR-2：记录认识论状态——superseded 节点在召回侧过滤
                self._epistemic[nid] = str(
                    (getattr(n, "extra_attrs", {}) or {}).get("epistemic")
                    or "")
            self._dirty = True
            self._mut_epoch += 1
        return len(items)

    def add_node(self, node):
        """节点写入索引（图写入侧调用）。同名节点再次调用=原地替换（先摘后加），
        不再是旧版 append-only 的重复向量。"""
        if self.index is None:
            return                    # 未就绪：mark_dirty 已登记，flush 时补
        try:
            self._sync_nodes([node])
            self._save_cache()        # 合并写盘（间隔未到只标脏）
            logger.info(f"[Embedding] 同步节点: {getattr(node, 'id', '?')}")
        except Exception as e:
            logger.warning(f"[Embedding] add_node failed: {e}")

    def remove_node(self, node_id: str):
        """删除节点 → **真删除**（IndexIDMap2.remove_ids）。

        2026-10-28 根修：旧版 FlatIP 摘不掉向量，只能"标记待重建"，
        于是删节点这一常见操作周期性引爆全量重建（卡顿主源）。"""
        with self._lock:
            if self.index is None or str(node_id) not in self._ids_by_nid:
                return
            removed = self._remove_nid_locked(str(node_id))
            self._epistemic.pop(str(node_id), None)   # ABR-2 同步清理
        if removed:
            self._mark_disk_dirty()
            logger.info("[Embedding] 摘除节点: %s（%d 向量，无重建）",
                        node_id, removed)

    # ── 缓存 ──────────────────────────────────────────────
    # 合并写盘（2026-10-28）：faiss.index 已 100MB 级，旧版每增量/每删除都
    # 全量重写一遍——本身也是周期性 IO burst。非 force 写受
    # embedding_cache_min_interval_s 节流，脏位挂账由下一次写或 force 路径
    # （build/refresh 收尾）带出；进程崩溃丢掉的只是最近增量（图谱为真源，
    # 下次启动逐节点签名对齐自动补齐，可接受）。

    def _save_cache(self, force: bool = False):
        """P0-3 重构（2026-11-29 性能审计）：
        · force=True → 同步快照写（全量构建收尾/退出冲洗，原语义保留）
        · force=False → O(1) 标脏 + 唤醒后台 writer（懒启动）。CC tick
          调用方（flush_pending/add_node/remove_node）从此**永不等写盘**；
          节流（embedding_cache_min_interval_s）由 writer 实现为
          推迟而非丢弃，写盘期间新脏位折叠为下一次。
        并发一致性修复：旧实现在无锁状态下 write_index（并发 add_with_ids
        可产出损坏文件）。现在快照在锁内 clone（~0.5s@862MB memcpy），
        元数据映射与快照同批取出，序列化在锁外完成。"""
        if self.index is None:
            return
        if force:
            self._write_cache_snapshot_now()
        else:
            self._mark_disk_dirty()

    # ── 后台写盘（P0-3）───────────────────────────────────

    def _mark_disk_dirty(self):
        with self._writer_cv:
            self._disk_dirty = True
            self._writer_cv.notify()
        if self._writer_thread is None:
            self._writer_thread = threading.Thread(
                target=self._cache_writer_loop, daemon=True,
                name="emb-cache-writer")
            self._writer_thread.start()
        with self._writer_cv:
            self._writer_cv.notify()

    def flush_wait(self):
        """退出冲洗：强制同步落盘一次（atexit 用）。"""
        if self.index is not None:
            self._write_cache_snapshot_now()

    def _cache_writer_loop(self):
        import time as _t
        min_iv = float(_emb_cfg("embedding_cache_min_interval_s", 120))
        while True:
            with self._writer_cv:
                while not self._disk_dirty:
                    self._writer_cv.wait()
                # 标记已消费（后续新增脏位会重新置位并 notify）
            # 节流：推迟而非丢弃（期间到达的脏位折叠进本轮）
            while self._last_save and \
                    (gap := min_iv - (_t.time() - self._last_save)) > 0:
                _t.sleep(min(gap, 1.0))
            self._write_cache_snapshot_now()

    def _write_cache_snapshot_now(self):
        """锁内 clone 快照 + 锁外序列化（tmp + 原子替换）。"""
        import time as _t
        import faiss
        try:
            with self._lock:
                if self.index is None:
                    return
                if not self._dirty and self._last_save:
                    return                  # 自上次落盘无变更
                snap = faiss.clone_index(self.index)
                meta = {"version": 2,
                        "next_id": self._next_id,
                        "total": int(snap.ntotal),
                        "node2ids": dict(self._ids_by_nid),
                        "node_sig": dict(self._node_sig)}
                snap_epoch = self._mut_epoch
                snap_ntotal = int(snap.ntotal)
                snap_nnodes = len(self._ids_by_nid)
            idx_path = os.path.join(self.cache_dir, "faiss.index")
            tmp_idx = idx_path + ".tmp"
            faiss.write_index(snap, tmp_idx)
            os.replace(tmp_idx, idx_path)   # tmp+原子替换（崩溃安全：旧文件不被半写覆盖）
            del snap
            tmp = os.path.join(self.cache_dir, "index_meta.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False)
            os.replace(tmp, os.path.join(self.cache_dir, "index_meta.json"))
            self._last_save = _t.time()
            with self._lock:
                # 快照后又有结构变更 → 保持脏位，writer 下一轮再落
                self._dirty = (self._mut_epoch != snap_epoch)
                self._disk_dirty = self._dirty
            logger.info("[Embedding] 缓存已保存: %d 向量 / %d 节点",
                        snap_ntotal, snap_nnodes)
        except Exception as e:
            logger.warning(f"[Embedding] 缓存保存失败: {e}")

    def _load_cache(self):
        idx_path = os.path.join(self.cache_dir, "faiss.index")
        meta_path = os.path.join(self.cache_dir, "index_meta.json")
        map_path = os.path.join(self.cache_dir, "node_mapping.json")

        if not os.path.exists(idx_path) or not os.path.exists(meta_path):
            if os.path.exists(map_path):
                # v1 旧缓存（FlatIP+位置映射）：IDMap 无法回收位置 id，
                # 且旧向量里混着 volatile 属性噪声——不做半吊子迁移，
                # 直接作废；启动 refresh 会走一次**限流**全量重建并升 v2。
                logger.info("[Embedding] 检测到旧版(v1)索引缓存 → 作废，"
                            "首启将分批限流重建（一次性升级）")
            else:
                logger.info("[Embedding] 无缓存，将全量构建")
            return

        try:
            import faiss
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f) or {}
            if int(meta.get("version", 0)) < 2:
                logger.info("[Embedding] 索引缓存版本过旧(v%s) → 作废待重建",
                            meta.get("version", 1))
                return
            idx = faiss.read_index(idx_path)
            if not isinstance(idx, faiss.IndexIDMap2):
                logger.info("[Embedding] 缓存索引类型非 IDMap2 → 作废待重建")
                return
            node2ids = {str(k): [int(i) for i in v]
                        for k, v in (meta.get("node2ids") or {}).items()}
            id2node = {}
            for nid, ids in node2ids.items():
                for i in ids:
                    id2node[i] = nid
            if len(id2node) != int(idx.ntotal):
                logger.warning("[Embedding] 缓存元数据与索引向量数不一致(%d vs %d)"
                               " → 作废待重建", len(id2node), int(idx.ntotal))
                return
            self.index = idx
            self._ids_by_nid = node2ids
            self._nid_by_id = id2node
            self._node_sig = {str(k): str(v) for k, v in
                              (meta.get("node_sig") or {}).items()}
            self._next_id = int(meta.get("next_id") or 0)
            logger.info("[Embedding] 缓存已加载: %d 向量 / %d 节点",
                        len(id2node), len(node2ids))
        except Exception as e:
            logger.warning(f"[Embedding] 缓存加载失败: {e}")
            self.index = None
            self._nid_by_id, self._ids_by_nid, self._node_sig = {}, {}, {}
            self._next_id = 0

    # ── 状态 ──────────────────────────────────────────────

    def stats(self) -> dict:
        with self._lock:
            total = int(self.index.ntotal) if self.index is not None else 0
            return {
                "total_entries": total,
                "unique_nodes": len(self._ids_by_nid),
                "pending": len(self._pending),
                "index_dim": self.provider.dim,
                "model": self.provider.model_name,
                "cached": self.index is not None and os.path.exists(
                    os.path.join(self.cache_dir, "faiss.index")),
            }

    def ready(self) -> bool:
        with self._lock:
            return self.index is not None and len(self._ids_by_nid) > 0


# ── 全局单例 ──────────────────────────────────────────────

_embedding_manager: Optional[EmbeddingManager] = None


def get_embedding_manager() -> EmbeddingManager:
    global _embedding_manager
    if _embedding_manager is None:
        _embedding_manager = EmbeddingManager()
    return _embedding_manager
