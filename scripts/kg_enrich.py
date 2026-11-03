# kg_enrich.py — 图谱确定性富化（无 LLM、幂等、可审计）
# 针对审计实锤的两个结构问题：
#   Pass1 情景桥接：情景节点（活动/浏览/剧情/话语）没有连到任何语义概念 →
#         按概念名在情景描述串中的字面出现补 [涉及] 边（双向，扩散可互通）。
#   Pass2 死路 parenting：语义概念无出边且无可逆入边（激活进得去出不去）→
#         按字面包含找最近的已有父概念，补 [相关] 边（双向，语义安全）。
# 纪律：不加无据边（匹配必须字面成立）、每节点 ≤N 条、幂等（已有任意边跳过）、
#       不碰痕迹/时间/枢纽/状态镜像、每条边带 source=kg_enrich 可追溯。
# 用法: python scripts/kg_enrich.py [--apply]   （默认 dry-run 只打印）
import json
import os
import re
import sys
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") \
    else os.path.join(ROOT, "data", "runtime_graph.json")
APPLY = "--apply" in sys.argv

TRACE_PREFIX = ("CI_", "思考_", "反思_", "表达_", "话语_", "搜索记录_",
                "回答记录_", "文件操作记录_", "eye_text_", "eye_screenshot",
                "eye_pose", "坐标(", "ActionIntent_", "Steam_state_changed")
HUBS = {"用户", "Fascinator", "Haru", "FAS", "Minecraft", "QQ"}
MIRROR_TYPES = {"mc_session", "state_mirror", "context_perception",
                "eye_perception", "time_node"}
STOP = re.compile(
    r"^(在吗|这样|不好|想法|感觉|当前状态|事情|东西|物体|播放量|投硬币枚数|"
    r"收藏人数|视频作者|弹幕|热门视频|热门游戏视频|爆笑沙雕集锦|2\.0|pv|"
    r"link|log|app|json|www|com|cn|html|update|patch)$", re.I)
JUNK = re.compile(r"[<>:\|]|调试探针|^unknown|^test", re.I)
SYM = {"相关", "同一", "认识", "靠近", "关于", "涉及", "参与", "交互",
       "关联", "别名"}


def norm(s):
    return "".join(ch for ch in str(s or "") if ch.isalnum())


def main():
    g = json.load(open(PATH, encoding="utf-8"))
    nodes = g["nodes"]
    edges = g["edges"]
    ids = {n.get("id") for n in nodes}
    attrs = {n.get("id"): (n.get("extra_attrs") or {}) for n in nodes}
    labels = {n.get("id"): n.get("label") for n in nodes}
    out, inn = defaultdict(list), defaultdict(list)
    pair_keys = set()
    for e in edges:
        out[e.get("src")].append(e)
        inn[e.get("dst")].append(e)
        pair_keys.add((e.get("src"), e.get("dst")))
        pair_keys.add((e.get("dst"), e.get("src")))

    def degree(nid):
        return len(out.get(nid, ())) + len(inn.get(nid, ()))

    sem = {i for i in ids if labels.get(i) == "declarative-semantic"
           and not i.startswith(TRACE_PREFIX) and i not in HUBS
           and not JUNK.search(str(i)) and not STOP.match(str(i))
           and str(attrs.get(i, {}).get("type") or "") not in MIRROR_TYPES
           and 2 <= len(norm(i)) <= 16}
    epi = {i for i in ids if labels.get(i) == "declarative-episodic"
           and not i.startswith(TRACE_PREFIX)
           and str(attrs.get(i, {}).get("type") or "") not in MIRROR_TYPES
           and not JUNK.search(str(i)) and i not in HUBS}
    # 有活动正文可用的情景（id 自带描述或 text 字段）
    def epi_text(i):
        t = str(attrs.get(i, {}).get("text") or "")
        return t or str(i)

    added = []

    def add(src, dst, rel, w, note):
        if src not in ids or dst not in ids or src == dst:
            return False
        if (src, dst) in pair_keys or (dst, src) in pair_keys:
            return False            # 幂等：有任何既有边都不再加
        pair_keys.add((src, dst))
        pair_keys.add((dst, src))
        edges.append({"src": src, "dst": dst, "relation": rel,
                      "weight": w, "activation": 0.0,
                      "relation_category": "semantic_relation" if rel == "相关"
                      else "cognitive_relation",
                      "created": time.strftime("%Y/%m/%d %H:%M:%S"),
                      "last_access": time.strftime("%Y/%m/%d %H:%M:%S"),
                      "extra_attrs": {"source": "kg_enrich", "note": note}})
        added.append({"src": src, "dst": dst, "relation": rel,
                      "weight": w, "note": note})
        return True

    # ── Pass1: 情景 → 概念桥接（[涉及] 双向）─────────────────────
    sem_sorted = sorted((s for s in sem if degree(s) >= 2),
                        key=lambda s: -len(norm(s)))
    strip = lambda s: re.sub(r"[（(].*?[)）]", "", str(s or ""))
    p1 = 0
    for i in sorted(epi):
        has_sem_link = any(e.get("dst") in sem for e in out.get(i, ())) or \
            any(e.get("src") in sem and e.get("relation") in SYM
                for e in inn.get(i, ()))
        if has_sem_link:
            continue
        txt = norm(epi_text(i))
        if len(txt) < 4:
            continue
        hits, seen_strip = [], set()
        for s in sem_sorted:
            ns = norm(s)
            if 2 <= len(ns) <= len(txt) and ns in txt:
                ds = norm(strip(s))
                if ds in seen_strip:      # 装饰重复只留一个
                    continue
                seen_strip.add(ds)
                hits.append(s)
                if len(hits) >= 3:
                    break
        for s in hits[:3]:
            if add(i, s, "涉及", 0.45, "episodic_bridge"):
                p1 += 1

    # ── Pass2: 死路概念 → 父概念（[相关] 双向）───────────────────
    def spreads(nid):
        if out.get(nid):
            return True
        if any(e.get("relation") in SYM for e in out.get(nid, ())) \
                or any(e.get("relation") in SYM for e in inn.get(nid, ())):
            return True
        return False

    dead = [i for i in sorted(sem) if not spreads(i)]
    solid = {s for s in sem if degree(s) >= 3 and spreads(s)}
    p2 = 0
    for x in dead:
        nx = norm(x)
        cands = []
        for p in solid:
            np_ = norm(p)
            if not np_ or np_ == nx:
                continue
            if np_ in nx or nx in np_:
                cands.append((min(abs(len(nx) - len(np_)), 99), -len(np_), p))
        cands.sort()
        parents = [p for _, _, p in cands[:2]]
        for p in parents:
            if add(x, p, "相关", 0.5, "deadend_parent"):
                p2 += 1

    print(f"dry-run={not APPLY} | pass1 episodic_bridge: {p1} edges | "
          f"pass2 deadend_parent: {p2} edges | total {len(added)}")
    for a in added[:40]:
        print("  +", a["src"], "-[" + a["relation"] + "]->", a["dst"],
              f"({a['note']}, w={a['weight']})")
    log = os.path.join(ROOT, "scripts", "_kg_enrich_log.json")
    with open(log, "w", encoding="utf-8") as f:
        json.dump({"added": added, "applied": APPLY}, f,
                  ensure_ascii=False, indent=1)
    print("log ->", log)
    if APPLY and added:
        bak = PATH + f".backup_before_enrich_{time.strftime('%Y%m%d_%H%M%S')}"
        import shutil
        shutil.copyfile(PATH, bak)
        with open(PATH + ".tmp", "w", encoding="utf-8") as f:
            json.dump(g, f, ensure_ascii=False, indent=2)
        os.replace(PATH + ".tmp", PATH)
        print(f"APPLIED: +{len(added)} edges | backup -> {bak}")


if __name__ == "__main__":
    main()
