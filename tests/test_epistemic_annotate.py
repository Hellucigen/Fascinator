# -*- coding: utf-8 -*-
"""POC3-13 生产链路测试：认识论标注旁路（单元 + 旁路方法 + 钩子 + 性能 + 向后兼容）。
离线，0 网络。材料为内联合成夹具（形状取自 2026-11 真实捕获的脱敏格式）。"""
import json, os, sys, time, types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "FAS-Cognitive"))
import epistemic_annotate as EA

def test_separation_and_edges():
    mat = ("【相关记忆】\n1. 话语_1 (出处:用户原话·可引) 原话:上次我们聊到哪里了？\n"
           "2. 今天 (出处:系统推断/摘要·不可当用户原话)\n"
           "【Top-K 节点间关系边】\n1. 用户 -[请求]-> Fascinator (边权:0.9)\n"
           "2. 用户 -[记得]-> 昨天那件事 (边权:0.5)\n"
           "【近期对话】\n- - 10-17 23:07 我玩了杀戮尖塔2：打到第 9 层\n\n"
           "【用户原始输入】\n在吗\n")
    r = EA.annotate(mat)
    assert len(r["user_acts"]) == 0                       # 对话节只有我方行动行
    assert len(r["user_quotes"]) == 1                     # 可引原话单列
    assert r["relation_summary_n"] == 2                   # 边全归 relation_summary
    assert any("用户言行清单为空" in n for n in r["notes"])
    assert not any("]-" in t or "->[" in t for t in r["user_acts"])

def test_dialogue_variants_and_haru_lines():
    mat = ("【最近真实发生的对话（原文与说话人）】\n（以下为发言原文说明）\n"
           "- 15:38 用户说：协议探针\n- 15:38 我回答过：“收到，探针信号确认。”\n"
           "- 15:49 用户说：下午好啊\n好久不见\n- 15:55 我主动说过一句话（内容不在此回喂）\n"
           "- 11-08 21:03 用户说: 星露谷开新档\n\n【用户原始输入】\n在\n")
    r = EA.annotate(mat)
    assert r["user_acts"] == ["协议探针", "下午好啊 好久不见", "星露谷开新档"], r["user_acts"]
    dial = [n for n in r["sections"] if "最近真实发生的对话" in n][0]
    assert r["sections"][dial]["unrec"] == 0              # 括注/标记行/续行全部归位
    assert all("回答过" not in t for t in r["user_acts"])

def test_outline_done_vs_planned_and_order():
    mat = ("【发言提纲】\n- 可自然提及已完成：web_search\n"
           "- 必须交代：把认知层选定的探索问题自然问出来\n- 交代「整理」已排进队列、还没开始\n"
           "【近期对话】\n- 11-08 21:03 用户说: 甲\n- 11-08 22:15 用户说: 乙\n\n"
           "【用户原始输入】\n好\n")
    r = EA.annotate(mat)
    assert r["haru_done"] == ["web_search"]
    assert not any("队列" in d or "探索" in d for d in r["haru_done"])
    orders = [p for p in r["known_rel"] if isinstance(p, dict) and p.get("rel") == "time_order"]
    assert len(orders) == 1 and "L" in orders[0]["basis"]
    assert len(r["unordered"]) == 0                       # 有戳条目不进无序表

def test_localized_failure_and_meta_skip():
    mat = ("【她说话的样子（别引用成原话）】\n轻一点。慢一点。\n"
           "【某个未知识别的节】\n乱七八糟行\n\n【用户原始输入】\n早\n")
    r = EA.annotate(mat)
    assert not any("她说话的样子" in n for n in r["notes"])          # 显式 skip
    assert any("未识别" in n for n in r["notes"])                    # unknown 节局部化
    assert "认识论标注" in r["block"]

def test_cc_bypass_default_off_and_inject():
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "FAS-Cognitive"))
    import continuous_cognition as CC
    class Shim(CC.ContinuousCognition):          # 跳过重 __init__：旁路只用 cfg/账本路径
        def __init__(self):
            self.cfg = {}
            self._epistemic_ledger_path = os.path.join(os.path.dirname(__file__), "_tmp_shadow.jsonl")
    sh = Shim()
    txt = "【用户原始输入】\n在吗\n"
    sh.cfg = {"epistemic_inject_enabled": False, "epistemic_shadow_enabled": False,
              "haru_style_voice_enabled": False}
    assert sh.epistemic_annotate(txt) == txt                                            # 全关=逐字节原样
    sh.cfg = {"epistemic_inject_enabled": True}
    out = sh.epistemic_annotate(txt)
    assert out.startswith(txt) and "认识论标注" in out
    sh.cfg = {"epistemic_shadow_enabled": True, "epistemic_inject_enabled": False}
    if os.path.exists(sh._epistemic_ledger_path): os.remove(sh._epistemic_ledger_path)
    out2 = sh.epistemic_annotate(txt)
    assert out2 == txt                                                                  # shadow 不改材料
    row = json.loads(open(sh._epistemic_ledger_path, encoding="utf-8").readline())
    assert row["parser_ver"].startswith("v2-poc313") and "mat_sha" in row and row["mat_lines"] == 3
    os.remove(sh._epistemic_ledger_path)
    sh.cfg = {"epistemic_inject_enabled": True}
    real = CC._ea_annotate
    try:
        CC._ea_annotate = lambda t: (_ for _ in ()).throw(RuntimeError("x"))
        assert sh.epistemic_annotate(txt) == txt                                        # fail-open
    finally:
        CC._ea_annotate = real

def test_nlp_hook_identity_without_injection():
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from nlp_processor import NLPProcessor
    holder = types.SimpleNamespace()
    txt = "材料…"
    assert NLPProcessor._epistemic(holder, txt) == txt                       # 未注入=原样
    holder.epistemic_annotate = lambda t: t + "|标注"
    assert NLPProcessor._epistemic(holder, txt) == txt + "|标注"
    def bad(t): raise RuntimeError
    holder.epistemic_annotate = bad
    assert NLPProcessor._epistemic(holder, txt) == txt                       # 异常=原样

def test_perf_small_overhead():
    mat = ("【相关记忆】\n" + "".join(f"{i}. 节点{i} (出处:系统推断/摘要)\n" for i in range(20))
           + "【近期对话】\n" + "".join(f"- 11-0{i%9+1} 0{i%9}:0{i%9} 用户说: 语句{i}\n" for i in range(40))
           + "【用户原始输入】\n在吗\n")
    t0 = time.perf_counter(); EA.annotate(mat); dt = (time.perf_counter() - t0) * 1000
    assert dt < 50, f"annotate {dt:.1f}ms"
