# -*- coding: utf-8 -*-
"""kg_backfill.py — 历史知识回填（2026-11-21 任务 M5）。

对历史经历（episodic 的 Activity_*/话语_*，有正文者）重跑知识生长管线，
把当年漏掉的实体/事实/事件/别名补进图谱。离线实验纪律：

  · **绝不写生产 data/runtime_graph.json**——默认纯内存 dry-run；
    --apply 输出到 data/backups/runtime_graph_backfill_<ts>.json。
  · 不清理、不重置任何历史记忆：只增（新节点/边/证据合并），原边原节
    点属性不动（缩小平保险由 graph_model.save 自带）。
  · 幂等：grow 哨兵 + 证据合并 + 确定性事件 id——重复执行零重复产物。
  · LLM 深度档可选：--llm 走 graph_expansion.llm_backend（MiMo 配置），
    --llm-limit 限量（按正文长度优先）；默认纯确定性（零网络）。

用法：
  python scripts/kg_backfill.py                     # dry-run 统计
  python scripts/kg_backfill.py --apply             # 落盘回填副本
  python scripts/kg_backfill.py --apply --llm --llm-limit 300
  python scripts/kg_backfill.py --grep 黄仁勋        # 只看该案例的回填
"""
import argparse
import json
import os
import shutil
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "FAS-Cognitive"))

from graph_model import KnowledgeGraph          # noqa: E402
import knowledge_grow as KGR                    # noqa: E402

LIVE_GRAPH = os.path.join(_ROOT, "data", "runtime_graph.json")


def _chatlog_targets(kg):
    """chat_log.json 里的历史对话回填源（M5"历史对话"）。

    只收**图里还没有**的话（全文未出现在任何既有节点）——图上已有的
    话语_/行动_ 节点由主收集器处理。用户的话→话语_chatlog_*（用户转述）；
    Haru 的话→行动_chatlog_*（系统复述，最弱档）。
    补建节点是**加法**：黄仁勋案例实锤，她 12:09 那句"英伟达的黄仁勋辞职"
    只活在 chat_log 里——没有图节点就没有 涉及 边，扩散永远到不了。
    """
    path = os.path.join(_ROOT, "data", "chat_log.json")
    try:
        with open(path, encoding="utf-8") as f:
            entries = json.load(f)
        if isinstance(entries, dict):
            entries = entries.get("entries") or entries.get("log") or []
    except Exception as e:                     # noqa: BLE001
        print(f"[backfill] chat_log.json 读取失败（跳过对话回填）: {e}")
        return []
    # 既有文本全集（含 行动_.params.text）
    existing = set()
    for n in kg.nodes.values():
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        t = str(ea.get("text") or ea.get("content") or "")
        p = (ea.get("params") or {}) if isinstance(ea.get("params"), dict) \
            else {}
        t2 = str(p.get("text") or "")
        for seg in (t, t2):
            if seg.strip():
                existing.add(" ".join(seg.split()))
    from graph_model import Node
    out = []
    for i, ent in enumerate(entries):
        if not isinstance(ent, dict):
            continue
        ts = str(ent.get("time") or f"idx{i}")
        for field, nid_t, claim in (
                ("user_input", "话语_chatlog_", KGR.CLAIM_USER),
                ("system_response", "行动_chatlog_", KGR.CLAIM_ECHO)):
            txt = " ".join(str(ent.get(field) or "").split())
            if len(txt) < 8 or txt in existing or txt == "(主动)":
                continue
            nid = f"{nid_t}{ts}"
            if kg.get_node(nid) is not None:
                continue
            ea = {"type": "chatlog_backfill", "text": txt[:400],
                  "chat_ts": ts, "claim": claim, "source": "chat_log.json"}
            kg.add_node(Node(id=nid, label="declarative-episodic",
                             graph_space="episodic", weight=0.4,
                             extra_attrs=ea))
            existing.add(txt)
            out.append((nid, txt, [], claim, len(txt)))
    return out


def migrate_event_time(kg):
    """存量事件的时间迁移（M2，幂等）：world_event 无 event_time 时，
    从其来源经历的正文抽显式日期（相对词按经历创建时刻锚定）。
    绝不用报道时间充当事件时间——抽不到就留空。返回 {"filled": n}。"""
    filled = 0
    for nid, n in list(kg.nodes.items()):
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        if (ea.get("type") != "world_event") or ea.get("event_time"):
            continue
        anchor_ts = 0.0
        try:
            import datetime as _dtm
            anchor_ts = _dtm.datetime.strptime(
                str(getattr(n, "created", ""))[:19],
                "%Y/%m/%d %H:%M:%S").timestamp()
        except (ValueError, TypeError):
            pass
        for eid in (ea.get("sources") or [])[:2]:
            src = kg.nodes.get(eid)
            if src is None:
                continue
            sea = src.extra_attrs if isinstance(src.extra_attrs, dict) else {}
            txt = str(sea.get("text") or ea.get("excerpt") or "")
            et = KGR.extract_event_time(txt, anchor_ts or None)
            if et.get("date") and et.get("basis") in (
                    "explicit", "relative_resolved"):
                ea["event_time"] = et["date"]
                ea["event_time_basis"] = et["basis"]
                ea.setdefault("reported_at", "")
                try:
                    import datetime as _dtm
                    ea["reported_at"] = _dtm.datetime.fromtimestamp(
                        anchor_ts).strftime("%Y-%m-%d %H:%M") if anchor_ts \
                        else ""
                except (ValueError, TypeError):
                    pass
                n.extra_attrs = ea
                filled += 1
                break
    return {"filled": filled}


def collect_targets(kg):
    """回填对象：episodic 经历（有正文、无 grow 哨兵）。
      · Activity_*  → 来源声称（claim=source_claim）
      · 话语_*      → 用户转述（claim=user_report）
      · 行动_* communicate → Haru 的复述（claim=self_restatement，最弱档）
        ——黄仁勋案例实锤：她说过三遍"黄仁勋辞职"，中文人名只活在她说
        出口的话里。复述主张独立入账（证据=她的话），不与外部新闻混级。
      · chat_log.json 独立源（图上没有的话，补建节点）
    """
    out = []
    for nid, n in list(kg.nodes.items()):
        sid = str(nid)
        if not sid.startswith(("Activity_", "话语_", "行动_")):
            continue
        if n.graph_space != "episodic":
            continue
        ea = n.extra_attrs if isinstance(n.extra_attrs, dict) else {}
        txt = ""
        if sid.startswith("行动_"):
            # 她的表达行动：params.text 是她说过的话（复述主张）
            if str(ea.get("action_type") or "") != "communicate":
                continue
            params = ea.get("params") or {}
            txt = str((params or {}).get("text") or "").strip()
            if not txt or len(txt) < 8:
                continue
            claim = KGR.CLAIM_ECHO
            urls = []
        else:
            txt = str(ea.get("text") or ea.get("content") or "").strip()
            if not txt or ea.get("grow_ts"):
                continue
            claim = (KGR.CLAIM_USER if sid.startswith("话语_")
                     else KGR.CLAIM_SOURCE)
            urls = [str(u) for u in (ea.get("urls") or []) if u][:3]
        out.append((sid, txt, urls, claim, len(txt)))
    out.extend(_chatlog_targets(kg))
    return out


def build_llm(limit):
    """graph_expansion 离线后端（配置读**根仓** data/llm_*.json——
    graph_expansion 默认找 FAS-Cognitive/data，本仓布局下凭证在根 data/）。
    配置缺失返回 None 并说明。"""
    api_key = base_url = model = ""
    try:
        with open(os.path.join(_ROOT, "data", "llm_secret.json"),
                  encoding="utf-8") as f:
            api_key = str(json.load(f).get("api_key") or "").strip()
        with open(os.path.join(_ROOT, "data", "llm_config.json"),
                  encoding="utf-8") as f:
            _c = json.load(f)
            base_url = str(_c.get("base_url") or "").strip()
            model = str(_c.get("model") or "").strip()
    except Exception as e:                     # noqa: BLE001
        print(f"[backfill] LLM 配置读取失败（纯确定性回填）: {e}")
        return None
    if not api_key:
        print("[backfill] 无 api_key（纯确定性回填）")
        return None
    try:
        import graph_expansion as GE
        be = GE.llm_backend(api_key=api_key,
                            base_url=base_url or None,
                            model=model or None)
        return be
    except Exception as e:                     # noqa: BLE001
        print(f"[backfill] LLM 后端构建失败（纯确定性回填）: {e}")
        return None


class _RateLimited:
    """包装后端：硬限调用次数（--llm-limit），超出抛异常→fail-open 跳过。"""

    def __init__(self, backend, limit):
        self._be = backend
        self.left = int(limit)

    def invoke(self, msgs):
        if self.left <= 0:
            raise RuntimeError("llm budget exhausted")
        self.left -= 1
        return self._be.invoke(msgs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true",
                    help="把回填结果写入 data/backups/ 副本（不动生产图）")
    ap.add_argument("--llm", action="store_true", help="启用 LLM 深度抽取档")
    ap.add_argument("--llm-limit", type=int, default=200)
    ap.add_argument("--limit", type=int, default=0,
                    help="最多处理 N 条经历（0=全部）")
    ap.add_argument("--grep", default="",
                    help="只处理正文含此关键词的经历（逗号分隔多词，"
                         "案例验证用）")
    ap.add_argument("--graph", default=LIVE_GRAPH, help="源图谱文件")
    args = ap.parse_args()

    print(f"[backfill] 载入 {args.graph}")
    kg = KnowledgeGraph.load(args.graph)
    if getattr(kg, "_load_failed", False):
        print("[backfill] 源文件损坏（_load_failed）——拒绝回填")
        return 1
    n0, e0 = len(kg.nodes), len(kg.edges)
    targets = collect_targets(kg)
    if args.grep:
        terms = [s.strip() for s in args.grep.split(",") if s.strip()]
        targets = [t for t in targets if any(s in t[1] for s in terms)]
    if args.limit:
        targets = sorted(targets, key=lambda t: -t[4])[:args.limit]
    total_text = sum(t[4] for t in targets)
    print(f"[backfill] 图 {n0} 节点 / {e0} 边；待回填 {len(targets)} 条经历"
          f"（正文共 {total_text} 字）")

    llm = None
    if args.llm:
        be = build_llm(args.llm_limit)
        if be is not None:
            llm = _RateLimited(be, args.llm_limit)
            print(f"[backfill] LLM 深度档开（上限 {args.llm_limit} 次调用）")

    fuzzy_match, semantic_match = KGR.build_default_matchers(kg)

    agg = {"entities_created": 0, "entities_merged": 0, "facts": 0,
           "facts_merged": 0, "events": 0, "aliases": 0, "processed": 0}
    t0 = time.time()
    for i, (sid, txt, urls, claim, _ln) in enumerate(targets, 1):
        try:
            r = KGR.grow_from_text(kg, None, sid, txt, urls=urls,
                                   claim=claim,
                                   fuzzy_match=fuzzy_match,
                                   semantic_match=semantic_match,
                                   llm=llm, emb_fn=None)
        except Exception as e:                 # noqa: BLE001
            print(f"[backfill] {sid[:48]} 生长异常（跳过）: {e!r}")
            continue
        agg["processed"] += 1
        for k in ("entities_created", "entities_merged", "facts",
                  "facts_merged", "events", "aliases"):
            agg[k] += r.get(k, 0)
        if args.grep and (r.get("facts") or r.get("events")):
            print(f"  [{sid[:52]}]")
            print(f"    {json.dumps({k: v for k, v in r.items()
                                      if k != 'skipped'}, ensure_ascii=False)}")
        if i % 200 == 0:
            print(f"  … {i}/{len(targets)}  累计 {json.dumps(agg)}")
    dt = time.time() - t0

    n1, e1 = len(kg.nodes), len(kg.edges)
    # M2 时序迁移：存量事件补 event_time/reported_at（幂等）
    try:
        _mt = migrate_event_time(kg)
        print(f"  事件时间迁移: {json.dumps(_mt, ensure_ascii=False)}")
    except Exception as e:                     # noqa: BLE001
        print(f"  事件时间迁移失败（跳过）: {e!r}")
    # M3 跨经历归纳：稳定共现 → 候选假设（hypothesis 起步，防枢纽化）
    try:
        _ind = KGR.induction_batch(kg, llm=llm)
        print(f"  归纳批: {json.dumps(_ind, ensure_ascii=False)}")
    except Exception as e:                     # noqa: BLE001
        print(f"  归纳批失败（跳过）: {e!r}")
    # M2：别名桥接（LLM 显式证据判定，跨语言/跨写法）→ 事件归并
    if llm is not None:
        try:
            br = KGR.llm_bridge_aliases(kg, llm, max_pairs=32)
            print(f"  别名桥接: {json.dumps(br, ensure_ascii=False)}")
        except Exception as e:                 # noqa: BLE001
            print(f"  别名桥接失败（跳过）: {e!r}")
    try:
        ev = KGR.merge_duplicate_events(kg)
        print(f"  事件归并: {json.dumps(ev, ensure_ascii=False)}")
    except Exception as e:                     # noqa: BLE001
        print(f"  事件归并失败（跳过）: {e!r}")
    print("\n[backfill] ===== 回填结果 =====")
    print(f"  处理经历: {agg['processed']} 条（{dt:.1f}s）")
    print(f"  新建实体: {agg['entities_created']}  复用挂接: {agg['entities_merged']}")
    print(f"  新事实边: {agg['facts']}  证据合并: {agg['facts_merged']}")
    print(f"  新事件:   {agg['events']}  别名归并: {agg['aliases']}")
    print(f"  图规模:   {n0}→{n1} 节点，{e0}→{e1} 边")

    # 幂等自证：对同一批再跑一遍，产物应全为 0（异常不阻断 --apply）
    agg2 = {"entities_created": 0, "facts": 0, "events": 0, "aliases": 0}
    try:
        for sid, txt, urls, claim, _ln in targets:
            r = KGR.grow_from_text(kg, None, sid, txt, urls=urls, claim=claim,
                                   fuzzy_match=fuzzy_match,
                                   semantic_match=semantic_match,
                                   llm=None, emb_fn=None)
            for k in agg2:
                agg2[k] += r.get(k, 0)
    except Exception as e:                     # noqa: BLE001
        print(f"  幂等复跑异常（不阻断落盘）: {e!r}")
    print(f"  幂等复跑（应全 0）: {json.dumps(agg2)}")

    if args.apply:
        out_dir = os.path.join(_ROOT, "data", "backups")
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, "runtime_graph_backfill_%s.json"
                           % time.strftime("%Y%m%d_%H%M%S"))
        kg.save(out)
        print(f"[backfill] 已写入副本: {out}")
        print("[backfill] 生产图未动。切换前请先停服备份，再人工核对替换。")
    else:
        print("[backfill] dry-run：未写任何文件。--apply 落盘副本。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
