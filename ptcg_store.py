# -*- coding: utf-8 -*-
"""ptcg_store.py — PTCG 卡知识出库后的查询接口（2026-11-12 C1）。

背景：卡库曾整包灌进认知图谱（约 3.2k 节点 + 1.28 万内部边，占图近半），
污染 FAISS 检索且 91% 死激活。C1 只读导出到 data/ptcg_store.json（完整
保留 extra_attrs——这是她的卡知识本体），C2 按清单从图中删除后，卡知识
改由本接口**按需查询**：问卡就查卡，不常驻认知记忆。

接口与原图谱查询等价：
  get_by_id / search(子串) / by_family / random_card / stats
数据形状：与 runtime_graph 节点/边同构（id/extra_attrs/weight/relation）。
"""
import json
import logging
import os
import random

logger = logging.getLogger("ptcg_store")

_DEFAULT_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data", "ptcg_store.json")

_STORE = None                     # 进程级单例（懒加载）


class PTCGStore:
    def __init__(self, path: str = None):
        self.path = path or _DEFAULT_PATH
        self.nodes = []            # 原样节点 dict 列表
        self.edges = []            # 双端 PTCG 的边
        self._by_id = {}
        self._loaded = False

    def load(self) -> "PTCGStore":
        if self._loaded:
            return self
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            self.nodes = d.get("nodes") or []
            self.edges = d.get("edges") or []
            self._by_id = {str(n.get("id")): n for n in self.nodes}
            self._loaded = True
        except Exception as e:                # noqa: BLE001
            logger.warning("[PTCG] store 加载失败（空库降级）: %r", e)
            self.nodes, self.edges, self._by_id = [], [], {}
            self._loaded = True
        return self

    def _family(self, prefix: str):
        return [n for n in self.load().nodes
                if str(n.get("id") or "").startswith(prefix)]

    # ── 与原图谱查询等价的接口 ──────────────────────────────
    def get_by_id(self, nid: str):
        """按精确 id 取节点（等价 kg.get_node）。"""
        return self.load()._by_id.get(str(nid))

    def get_attr(self, nid: str, key: str, default=None):
        n = self.get_by_id(nid)
        return (n.get("extra_attrs") or {}).get(key, default) if n else default

    def search(self, keyword: str, limit: int = 20):
        """按子串查（id 与 text/name_en 双通道，大小写不敏感）。"""
        kw = str(keyword or "").strip().lower()
        if not kw:
            return []
        out = []
        for n in self.load().nodes:
            ea = n.get("extra_attrs") or {}
            hay = " ".join((str(n.get("id") or ""), str(ea.get("text") or ""),
                            str(ea.get("name_en") or ""))).lower()
            if kw in hay:
                out.append(n)
                if len(out) >= limit:
                    break
        return out

    def cards(self):
        return self._family("PTCG卡:")

    def moves(self):
        return self._family("PTCG招式:")

    def by_family(self, family: str):
        """按家族枚举：PTCG卡/PTCG招式/PTCG类型/PTCG标签/PTCG策略/PTCG角色"""
        return self._family(str(family) + ":")

    def by_type_tag(self, type_tag: str):
        """按图上类型节点枚举其成员（如 'PTCG类型:能量-草' 的关联卡）。"""
        nid = str(type_tag)
        if not nid.startswith("PTCG"):
            nid = "PTCG类型:" + nid
        out = []
        for e in self.load().edges:
            if str(e.get("dst") or "") == nid:
                src = self._by_id.get(str(e.get("src")))
                if src:
                    out.append(src)
        return out

    def random_card(self, n: int = 1, seed=None):
        """随机抽卡（seed 可复现）。"""
        cards = self.cards()
        if not cards:
            return []
        rnd = random.Random(seed)
        return rnd.sample(cards, min(max(1, int(n)), len(cards)))

    def stats(self) -> dict:
        fam = {}
        for n in self.load().nodes:
            k = str(n.get("id") or "").split(":")[0]
            fam[k] = fam.get(k, 0) + 1
        return {"nodes": len(self.nodes), "edges": len(self.edges),
                "families": fam}


def get_store(path: str = None) -> PTCGStore:
    global _STORE
    if _STORE is None or (path and _STORE.path != path):
        _STORE = PTCGStore(path)
    return _STORE.load()
