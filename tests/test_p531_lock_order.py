# -*- coding: utf-8 -*-
"""P5.31：INC-20261107-CCSTALL AB-BA 死锁复现与锁序修复回归
死锁对（py-spy 双栈实锤）：
  cc:     kg._lock → get_all_drives → field.step → 等 field._lock
  living: field.step（持 field._lock）→ bias 源 mood_projection → 等 kg._lock
两阶段各自使用独立 kg+field 实例（死锁线程无法回收，防跨阶段污染）。"""
import sys, threading, time
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
from graph_model import KnowledgeGraph, Node, Edge
from cognitive_field import CognitiveField

ok = []
def check(name, cond):
    ok.append(cond)
    print(("[PASS] " if cond else "[FAIL] ") + name)

def build():
    kg = KnowledgeGraph()
    for i in range(120):
        kg.add_node(Node(id=f"N{i}", weight=0.5, label="declarative-semantic",
                         graph_space="semantic", activation=0.1,
                         extra_attrs={"text": f"概念{i}"}))
        kg.add_edge(Edge(src=f"N{i}", dst="用户", relation="相关", weight=0.4))
    field = CognitiveField(config={})
    field.set_bias_source(lambda: {"N0": kg.get_in_edges("N0")})
    return kg, field

def race(order_fn, seconds=6.0):
    """order_fn×living 并发；返回 (期间 living step 数, 是否死锁)。
    死锁判定：尾部 2 秒零进展。注意：死锁线程不可回收——每阶段必须
    用独立实例，否则污染下一阶段。"""
    kg, field = build()
    stop = threading.Event()
    done = {"n": 0}
    def counting_living():
        while not stop.is_set():
            field.step()
            done["n"] += 1
    threading.Thread(target=order_fn, args=(stop, kg, field), daemon=True).start()
    threading.Thread(target=counting_living, daemon=True).start()
    time.sleep(seconds)
    n1 = done["n"]
    time.sleep(2.0)
    stuck = (done["n"] - n1) == 0
    stop.set()
    return done["n"], stuck

def old_order_worker(stop, kg, field):     # 旧 cc 锁序：kg 锁内进 field.step
    while not stop.is_set():
        with kg._lock:
            field.step()

def new_order_worker(stop, kg, field):     # 修复后 cc 锁序：kg 短锁 → 锁外 step
    while not stop.is_set():
        with kg._lock:
            _ = len(kg.nodes)
        field.step()

# ① 旧序复现（期望死锁）
prog, stuck = race(old_order_worker, 6.0)
check(f"① 旧锁序复现死锁（step={prog}，2s 零进展={stuck}）", stuck)
# ② 修复后新序（期望无死锁，独立实例）
prog, stuck = race(new_order_worker, 6.0)
check(f"② 新锁序无死锁（step={prog}，持续进展）", not stuck and prog > 10)
# ③ 源码级防回归
import re
src = open(r"E:\Project\Repositories\Fascinator\FAS-Cognitive\continuous_cognition.py",
           encoding="utf-8").read()
body = re.search(r"def _decay_intentions.*?(?=\n    def )", src, re.S).group(0)
in_lock, bad = False, False
for line in body.splitlines():
    if "with self.kg._lock" in line:
        in_lock = True
    if in_lock and "get_all_drives" in line:
        bad = True
check("③ _decay_intentions 锁内无 get_all_drives（源码断言）", not bad)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
