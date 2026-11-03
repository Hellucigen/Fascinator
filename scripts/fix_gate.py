import re

p = r'E:\Project\Repositories\Fascinator\FAS-Cognitive\continuous_cognition.py'
s = open(p, encoding="utf-8").read()
g0 = s.index("    def _commitment_gate(")
g1 = s.index("    def _semantic_repeat_hit(")

clean = r'''    def _commitment_gate(self, now: float = None):
        """持续承诺门最终版：认领→ready→升格→重点亮→富化(拆方法)。"""
        now = time.time() if now is None else now
        if now - float(getattr(self, "_commit_scan_ts", 0) or 0) < 30.0:
            return
        self._commit_scan_ts = now
        try:
            import comm_state as _cs
            commits = []
            with self.kg._lock:
                for n in self.kg.nodes.values():
                    ea = n.extra_attrs or {}
                    if ea.get("kind") == "commitment" \
                            and ea.get("cstate") in ("open", "working", "ready"):
                        commits.append((n, ea))
            if not commits:
                return
            # 认领（直达 + 通用）
            with self.kg._lock:
                for _cn, _cea in commits:
                    _ck = _cs.norm_key(str(_cea.get("target_key") or ""))
                    if not _ck:
                        continue
                    for n in list(self.kg.nodes.values()):
                        _nea = n.extra_attrs or {}
                        if _nea.get("result_of"):
                            continue
                        _direct = str(_nea.get("for_commitment") or "") == _cn.id
                        _nk = _cs.norm_key(str(n.id))
                        _tk = _cs.norm_key(str(_nea.get("text") or
                                               _nea.get("query") or ""))
                        _generic = (_ck in _tk or _ck == _nk) and \
                            str(n.id).startswith("搜索记录_")
                        if not _direct and not _generic:
                            continue
                        _nea["result_of"] = _cn.id
                        _cea.setdefault("result_nodes", [])
                        if n.id not in _cea["result_nodes"]:
                            _cea["result_nodes"].append(n.id)
                for _cn, _cea in commits:
                    if _cea.get("cstate") in ("open", "working") \
                            and _cea.get("result_nodes"):
                        _cea["cstate"] = "ready"
                        _cea["updated_at"] = now_str()
                        _cea["updated_ts"] = now
                        logger.info("[Commit] 结果就绪: %s", _cn.id)
            # 升格 + 重点亮
            for _cn, _cea in commits:
                if _cea.get("cstate") != "ready":
                    continue
                _rn = []
                with self.kg._lock:
                    for rid in (_cea.get("result_nodes") or []):
                        _nd = self.kg.nodes.get(str(rid))
                        if _nd is not None:
                            _nd.activation = max(
                                float(_nd.activation or 0), 0.8)
                            _rn.append(str(rid))
                    if str(_cea.get("status")) != ST_EXPRESSED:
                        _cea["status"] = ST_READY
                        _cn.activation = max(
                            float(_cn.activation or 0), 0.85)
                        _cea.setdefault("reply_goal", "follow_up")
                if _rn:
                    self.engine.mark_active(_rn)
            # 摘要/概念/命题（拆到独立方法避免干扰核心）
            self._commitment_enrich(commits)
        except Exception as _cge:                    # noqa: BLE001
            logger.warning(f"[Commit] 承诺门异常: {_cge!r}")

    def _commitment_enrich(self, commits):
        """摘要补建 + 概念创建（P4.4/P4.3，从真实搜索结果标题/snippet）。"""
        try:
            import comm_state as _cs
            for _cn, _cea in commits:
                if _cea.get("cstate") != "ready":
                    continue
                key = _cs.norm_key(str(_cea.get("target_key") or ""))
                if not key:
                    continue
                _have = any(str(x).startswith("调查记录_")
                            for x in (_cea.get("result_nodes") or []))
                if _have:
                    continue
                _srcs = []
                with self.kg._lock:
                    for rid in (_cea.get("result_nodes") or []):
                        _nd = self.kg.nodes.get(str(rid))
                        if _nd is not None and (_nd.extra_attrs or {}).get(
                                "results"):
                            _srcs.append(_nd)
                if not _srcs:
                    continue
                _src = _srcs[0]
                _res = (_src.extra_attrs or {}).get("results") or []
                if not _res:
                    continue
                _titles = "；".join(str(r.get("title") or "")[:40]
                                    for r in _res[:3])
                _sum_id = "调查记录_" + str(int(time.time() * 1000))
                _t_d = str(_cea.get("target_disp") or key)
                _sum_txt = (f"调查「{_t_d}」：找到 {len(_res)} 条相关"
                            f"资料（{_titles}）。")
                _ev = _cs.assess_evidence(
                    _res, str((_src.extra_attrs or {}).get("query") or key),
                    _t_d, _cea.get("aspects") or [],
                    question_text=str(_cea.get("question_text") or ""))
                _sum_txt += " " + _cs.evidence_note_text(_t_d, _ev, len(_res))
                with self.kg._lock:
                    self.kg.add_node(Node(
                        id=_sum_id, weight=0.5,
                        label="declarative-episodic",
                        graph_space="semantic",
                        extra_attrs={
                            "type": "activity_experience",
                            "text": _sum_txt,
                            "evidence": _ev,
                            "for_commitment": _cn.id,
                            "source_search": _src.id,
                            "result_status": str(
                                _cea.get("result_status") or ""),
                            "created": now_str()}))
                    self.kg.add_edge(Edge(src=_sum_id, dst=_src.id,
                                          relation="基于", weight=0.6))
                    _cea["result_nodes"].append(_sum_id)
                logger.info("[Commit] 摘要补建: %s (ev=%s)", _sum_id,
                            _ev.get("status"))
                # 概念节点（从结果标题提取）
                with self.kg._lock:
                    for _r in _res[:3]:
                        _t = str(_r.get("title", "")).split(" - ")[0]
                        _t = re.sub(r"[（(].*?[)）]", "", _t).strip()
                        if len(_t) < 3 or _t in self.kg.nodes:
                            continue
                        self.kg.add_node(Node(
                            id=_t[:30], weight=0.4,
                            label="declarative-semantic",
                            graph_space="semantic",
                            extra_attrs={
                                "type": "concept",
                                "text": str(_r.get("snippet") or "")[:120],
                                "source": "self_search",
                                "created": now_str()}))
                        self.kg.add_edge(Edge(
                            src=_cn.id, dst=_t[:30],
                            relation="关于", weight=0.4,
                            relation_category="cognitive_relation"))
                logger.info("[Commit] 概念创建完成: %s", _cn.id)
        except Exception as _ce:                     # noqa: BLE001
            logger.warning(f"[Commit] 富化异常: {_ce!r}")

'''

s = s[:g0] + clean + "\n" + s[g1:]
open(p, "w", encoding="utf-8").write(s)
import ast
ast.parse(s)
print("gate rebuilt clean, syntax OK")
