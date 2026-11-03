# test_commit_p59.py — P5.9 验收：内生探索执行链两端键形态对称
# （2026-11-01 实锤：裸 norm_key NameError + 去重键归一化不对称 ⇒ 同一概念 22 连发）
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p59.py
import logging
import os
import re
import sys
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:200]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


# ── 把 app.py 里真实的 B1.5 块原样取出（不复制逻辑，避免测到副本）──
_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read().splitlines()
_start = next(i for i, l in enumerate(_src) if "分支一点五：知识驱动的内生探索" in l)
_end = next(i for i, l in enumerate(_src)
            if i > _start and "内生探索跳过" in l) + 1
_block = "\n".join(l[4:] if l.startswith("    ") else l
                   for l in _src[_start + 1:_end])
# 崩溃不再静默：把尾段 except 吞掉的异常引出来测试（原行缩进保持不变）
_block = _block.replace('logger.debug("[SelfSearch] 内生探索跳过',
                        'RAISED.append(_kde)  # logger.debug("[SelfSearch] 内生探索跳过')


class N:
    def __init__(s, i, act, ea):
        s.id, s.activation, s.extra_attrs, s.weight = i, act, ea, 0.45


class KG:
    class _L:
        def __enter__(s): return s
        def __exit__(s, *a): return False
    _lock = _L()

    def __init__(s, ids):
        s.nodes = {"CuriosityDrive": N("CuriosityDrive", 1.35, {})}
        for i in ids:
            s.nodes[i] = N(i, 0.12, {"source": "knowledge_exploration",
                                     "text": "来源摘要非空"})


PUNCT_ID = "“卡皮巴拉”的情绪真的那么稳定吗？带你探秘水豚的真实生活 ..."


def run(ids, searched, block=None):
    """在带桩命名空间里执行真实 B1.5 块，返回（搜索是否发生, 异常, 去重集）。"""
    blk = block or _block
    calls, raised = [], []
    fake = types.ModuleType("actions.web_search")
    fake.do_web_search = lambda q, top_n=5: calls.append(q) or [
        {"title": PUNCT_ID[:12], "snippet": PUNCT_ID[:14] + "正文", "url": "u"}]
    sys.modules["actions.web_search"] = fake
    ns = {"kg": KG(ids), "_searched": set(searched), "remember": None,
          "engine": None, "RAISED": raised, "Node": object, "re": re,
          "time": __import__("time"),
          "logger": logging.getLogger("p59"),
          "_charon_deliver": lambda *a, **k: None,
          "_auto_consolidate_curiosity_knowledge": lambda *a, **k: None,
          "_light_new_concepts": lambda *a, **k: None,
          "_save": lambda: None}
    code = ("def _run():\n"
            + "".join("    " + l + "\n" for l in blk.splitlines())
            + "    return ns_calls, ns_raised, _searched\n")
    ns["ns_calls"], ns["ns_raised"] = calls, raised
    exec(compile(code, "<B1.5-block>", "exec"), ns)
    return ns["_run"]()


# ── 1. 执行链不再断在 norm_key ──
c1, r1, s1 = run([PUNCT_ID], set())
check("1a B1.5 尾段无 NameError（裸 norm_key 已绑定）",
      not any(isinstance(e, NameError) for e in r1), repr(r1))
check("1b 候选被点火并真的搜索", len(c1) == 1, repr(c1))
check("1c 成功后注册 knowledge| 去重键",
      any(str(k).startswith("knowledge|") for k in s1), repr(s1))

# ── 2. 去重两端形态对称（本阶段核心缺陷）──
registered_key = next(iter(k for k in s1 if str(k).startswith("knowledge|")), None)
c2, r2, s2 = run([PUNCT_ID], {registered_key} if registered_key else set())
check("2a 已搜过的带标点长标题不再重复点火（22 连发回归）",
      len(c2) == 0, f"重复搜索了: {c2}")

# ── 3. 没挡错：陌生概念仍可接力 ──
c3, r3, s3 = run(["水豚科", "新同事养卡皮巴拉后"],
                 {registered_key or "knowledge|水豚", "commit|x|y"})
check("3a 未搜过的接力概念照常进候选", len(c3) == 1, repr(c3))
check("3b commit| 键不挡知识候选",
      len(c3) == 1, repr(c3))

# ── 4. 负向对照：退回旧写法必须漏挡（证明本测试能抓住该回归）──
_old = _block.replace('_nk = _cs.norm_key(str(_n.id))',
                      '_nk = str(_n.id).strip().lower()')
check("4a 测试块确实可切换（旧写法样本存在）", _old != _block, "替换未生效")
c4, r4, s4 = run([PUNCT_ID], {registered_key} if registered_key else set(),
                 block=_old)
check("4b 旧写法下同一概念被重复搜索（缺陷可复现）", len(c4) == 1, repr(c4))

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
