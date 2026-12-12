# -*- coding: utf-8 -*-
"""生日日期可见性回归（2026-11-30）：配置日期必须写进节点、
派生为主体事实（归属 user）、认识论标注不得整节标 unavailable。

实锤：配置 user_birthday=12-20（后改 12-10），但节点只有 occasion，
derive_self_facts 不认 blessing_occasion → 用户问"生日"时答"不知道"。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "FAS-Cognitive"))

from graph_model import KnowledgeGraph, Node, Edge  # noqa: E402
import birthday_blessing as BB  # noqa: E402
from cognitive_context import render_self_facts  # noqa: E402
from epistemic_annotate import annotate, classify_header, parse_line  # noqa: E402
from citation_ledger import collect_items, build_ledger  # noqa: E402

passed = 0
failed = []


def check(name, cond, detail=""):
    global passed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed.append(name)
        print("FAIL", name, "->", detail)


def mk_kg():
    kg = KnowledgeGraph()
    kg.add_node(Node(id="用户", weight=0.5, label="declarative-semantic",
                     graph_space="semantic", extra_attrs={"type": "user"}))
    return kg


# ── A. ensure_nodes 写日期 ─────────────────────────────────
kg = mk_kg()
cfg = {"user_birthday": "12-10", "birthday_blessing_enabled": True}
BB.ensure_nodes(kg, cfg)
n = kg.nodes.get("用户生日")
check("A1 生日节点存在", n is not None)
ea = n.extra_attrs if n else {}
check("A2 日期写进节点 date", str(ea.get("date")) == "12-10", str(ea))
check("A3 date_text 可读", str(ea.get("date_text")) == "12月10日", str(ea))
check("A4 归属边 用户-具有->用户生日 存在",
      any(e.src == "用户" and e.dst == "用户生日" for e in kg.edges))

# 已存在节点也要随配置更新（12-20 → 12-10）
BB.ensure_nodes(kg, {"user_birthday": "12-20", "birthday_blessing_enabled": True})
ea2 = kg.nodes["用户生日"].extra_attrs
check("A5 配置改期后节点同步更新", str(ea2.get("date")) == "12-20", str(ea2))
# 恢复
BB.ensure_nodes(kg, cfg)

# ── B. derive_self_facts 认出 blessing_occasion ────────────
# 用最小宿主，只给 derive_self_facts 所需的 kg / chat_log / cfg
class Host:
    pass


host = Host()
host.kg = kg
host.cfg = cfg
host.config = cfg
host.chat_log = None
host._emb_mgr = None
from continuous_cognition import ContinuousCognition as CC  # noqa: E402
host.derive_self_facts = CC.derive_self_facts.__get__(host, Host)

facts = host.derive_self_facts("我的生日是什么时候")
hit = [f for f in facts if "生日" in f.get("text", "")]
check("B1 派生出生日事实", bool(hit), str(facts))
if hit:
    f = hit[0]
    check("B2 事实含 12月10日", "12月10日" in f["text"], f["text"])
    check("B3 主体=user（不是 Haru）", f["subject"] == "user", str(f))
    check("B4 类别=user_fact", f.get("category") == "user_fact", str(f))
    check("B5 状态=known_true", f.get("status") == "known_true", str(f))
    check("B6 来源=user_config", f.get("source") == "user_config", str(f))
    rendered = render_self_facts(facts)
    check("B7 渲染块可溯", "关于我自己的事实" in rendered, rendered)
    check("B8 渲染块写清主体", "[user|user_fact|known_true]" in rendered, rendered)

# 无关问题不应带出生日
facts2 = host.derive_self_facts("今天天气怎么样")
hit2 = [f for f in facts2 if "生日" in f.get("text", "")]
check("B9 无关问题不误带生日", not hit2, str(facts2))

# ── B2. 生日也进证据清单（"清单里没有的不要当事实说"）─────
items = collect_items(kg, life_lines=None, chat_rows=None)
fact_items = [it for it in items if it[0] == "user_fact"]
check("B10 生日进证据清单", bool(fact_items), str(items))
ledger, id_map = build_ledger(items, max_items=8)
check("B11 证据清单含 12月10日", "12月10日" in ledger, ledger)
check("B12 标注为[用户登记的事实]", "[用户登记的事实]" in ledger, ledger)

# ── C. 认识论标注不整节标 unavailable ──────────────────────
check("C1 header 被识别为 self_fact",
      classify_header("【关于我自己的事实（生成前须知，不是要照念的话）】") == "self_fact")
pl = parse_line("self_fact", "- [user|user_fact|known_true] 用户的生日是 12月10日（12-10，用户配置登记的客观事实）",
                "【关于我自己的事实】", 1)
check("C2 行被解析成 self_fact", bool(pl) and pl.get("kind") == "self_fact", str(pl))
if pl:
    check("C3 主体=user", pl.get("who") == "user", str(pl))
    check("C4 文本含生日", "生日" in pl.get("text", ""), str(pl))

txt = "\n".join([
    "【关于我自己的事实（生成前须知，不是要照念的话）】",
    "- [user|user_fact|known_true] 用户的生日是 12月10日（12-10）",
    "",
    "【最近真实发生的对话（原文与说话人）】",
    "- 18:14 用户说：我的生日是什么时候",
])
try:
    ann = annotate(txt)
    block = ann.get("block", "") if isinstance(ann, dict) else str(ann)
    check("C5 关于我自己的事实节不再 unavailable",
          "关于我自己的事实" not in block, block)
    check("C6 主体事实进入已知关系",
          "主体事实" in block and "12月10日" in block, block)
except Exception as exc:  # noqa: BLE001
    check("C5/C6 annotate 可运行", False, repr(exc))

print("\n%d passed, %d failed" % (passed, len(failed)))
if failed:
    print("FAILED:", ", ".join(failed))
    sys.exit(1)
