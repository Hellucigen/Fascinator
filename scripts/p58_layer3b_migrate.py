# -*- coding: utf-8 -*-
"""P5.8 层3方案b 存量迁移（一次性、幂等）。

必须在 FAS 进程停止后运行（内存态会在下次落盘时覆盖磁盘改动）：
  1) 知识概念 extra_attrs 补 text：从所属承诺 搜索记录 的 results 标题
     命中回填（清洗规则与 app 沉淀分支逐字一致），snippet 截 120 同惯例；
  2) 知识概念 extra_attrs 补 created：取节点顶层 created（序列化时全量
     持久化过，不猜、不造——顶层也缺就跳过）；
  3) 调查记录-[关于 0.5,cognitive_relation]→概念：只给"迁移后确有 text"
     的概念挂（无 text 的永远进不了 B1.5 候选池，挂边无意义）。

泛称轮垃圾沉淀（站点名/泛词，见 P5.7 交接文档 §附录）明确排除，
不复活。用法：python -X utf8 scripts/p58_layer3b_migrate.py [--apply]
"""
import json
import os
import re
import sys
import tempfile
import time

GRAPH = "data/runtime_graph.json"
KNOW = ("self_search", "evidence_extraction", "knowledge_exploration")
# 泛称轮垃圾节点（2026-11-01 全量扫描实证）：站点名/泛词，不回填不挂边
JUNK = {"今日头条", "今日热榜", "深圳第一新闻门户网站——深圳新闻网",
        "中国新闻", "最新研究", "甜味剂", "危害"}


def clean_title(t: str) -> str:
    """与 app.py 承诺沉淀分支的标题清洗逐字一致（P5→P5.7 惯例）。"""
    t = str(t or "").split(" - ")[0].split("_")[0].strip()
    t = re.sub(r"[（(].*?[)）]", "", t).strip()
    return t


def main(apply: bool) -> None:
    g = json.load(open(GRAPH, encoding="utf-8"))
    nodes = {n["id"]: n for n in g["nodes"]}
    edges = g["edges"]
    have = {(e["src"], e["dst"], e["relation"]) for e in edges}
    now = time.strftime("%Y/%m/%d %H:%M:%S")

    # 承诺 → 调查记录 + 全部搜索结果的 (清洗标题, snippet)
    commits = {}
    for nid, n in nodes.items():
        ea = n.get("extra_attrs") or {}
        if ea.get("kind") != "commitment":
            continue
        rec = next((str(x) for x in (ea.get("result_nodes") or [])
                    if str(x).startswith("调查记录_")), None)
        pairs = []
        for x in (ea.get("result_nodes") or []):
            sr = nodes.get(str(x))
            if sr is None:
                continue
            for r in (sr.get("extra_attrs") or {}).get("results") or []:
                ct = clean_title(r.get("title"))
                sn = str(r.get("snippet") or "")[:120]
                if ct:
                    pairs.append((ct, sn))
        commits[nid] = {"rec": rec, "titles": pairs}

    # 概念 → 所属承诺：① 标题命中；② 入边来自 CI；③ 入边概念再有一跳到 CI
    ci_hop2 = {}
    for e in edges:
        if str(e["src"]).startswith("CI_"):
            ci_hop2.setdefault(e["dst"], e["src"])

    def owner_of(nid):
        for e in edges:
            if e["dst"] == nid and str(e["src"]).startswith("CI_"):
                return e["src"]
        for e in edges:
            if e["dst"] == nid and e["src"] in ci_hop2:
                return ci_hop2[e["src"]]
        return None

    text_fill = edge_add = created_fill = 0
    report = []
    for nid, n in nodes.items():
        ea = n.get("extra_attrs") or {}
        if str(ea.get("source") or "") not in KNOW or nid in JUNK:
            continue
        owner = owner_of(nid)
        if owner is None:
            for cid, c in commits.items():
                if any(ct == nid for ct, _ in c["titles"]):
                    owner = cid
                    break
        if not str(ea.get("text") or "").strip():
            for ct, sn in (commits.get(owner, {}).get("titles") or []):
                if ct == nid and sn:
                    ea["text"] = sn
                    text_fill += 1
                    report.append(f"text←「{ct}」@{owner}")
                    break
        if not str(ea.get("created") or "").strip():
            crt = str(n.get("created") or "").strip()
            if crt:
                ea["created"] = crt
                created_fill += 1
        rec = commits.get(owner or "", {}).get("rec")
        if rec and str(ea.get("text") or "").strip() and rec in nodes \
                and (rec, nid, "关于") not in have:
            edges.append({"src": rec, "dst": nid, "relation": "关于",
                          "weight": 0.5, "activation": 0.0,
                          "relation_category": "cognitive_relation",
                          "created": now, "last_access": now,
                          "extra_attrs": {}})
            have.add((rec, nid, "关于"))
            edge_add += 1
            report.append(f"edge {rec}→{nid}")

    print(f"dry-run: text回填={text_fill} created回填={created_fill} "
          f"挂边={edge_add}")
    for r in report:
        print("  ", r)
    if not apply:
        return

    # 原子写（与 graph_model save 同法：tempfile + os.replace）
    bak = GRAPH + ".pre_p58.bak"
    if not os.path.exists(bak):
        with open(GRAPH, encoding="utf-8") as f:
            data = f.read()
        with open(bak, "w", encoding="utf-8") as f:
            f.write(data)
    fd, tmp = tempfile.mkstemp(dir="data", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"nodes": list(nodes.values()), "edges": edges},
                  f, ensure_ascii=False)
    os.replace(tmp, GRAPH)
    print(f"applied. backup: {bak}")


if __name__ == "__main__":
    main("--apply" in sys.argv)
