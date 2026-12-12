# -*- coding: utf-8 -*-
"""P5.38 回复侧审计：build/audit/rewrite 三函数 + 无窗户虚构端到端。
零真实 LLM（可调用假模型），零服务入口。"""
import sys, os
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.basicConfig(level=logging.CRITICAL)
from expression_audit import (build_reply_ledger, audit_reply, rewrite_reply,
                              WORLD_BRIEF)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

# ① 证据清单恒含世界简报（E2）+对方的话（E1）；上下文有才加 E3
led = build_reply_ledger("然后呢", "")
check("1a ledger 恒含 E1/E2 且写入窗户禁令",
      "E1" in led and "没有窗户" in led and "E3" not in led)
led3 = build_reply_ledger("然后呢", "折纸飞机小站")
check("1b 有上下文时追加 E3", "E3" in led3 and "折纸飞机" in led3)

# 假 llm：按 prompt 内容分派（审查→veto JSON；改写→诚实短句）
class FakeLLM:
    def __init__(self, verdict="veto"): self.verdict = verdict; self.n = 0
    def __call__(self, msgs):
        txt = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if "事实核查器" in txt:
            if self.verdict == "veto":
                return type("R", (), {"content":
                    '{"claims":[{"s":"发呆看窗外","kind":"factual",'
                    '"source":null,"grounded":false}],"verdict":"veto"}'})()
            return type("R", (), {"content":
                '{"claims":[{"s":"嗯","kind":"inner","source":null,'
                '"grounded":true}],"verdict":"pass"}'})()
        if "重写" in txt:
            return type("R", (), {"content": "后来就没再动了，在等你说话。"})()
        return type("R", (), {"content": "{}"})()

# ② audit_reply：无据自我动作虚构 → veto
r = audit_reply(FakeLLM("veto"), "然后呢", "后来就没再搜了，发呆看窗外。")
check("2a 虚构回复被判 veto", r and r["verdict"] == "veto")
# ③ 诚实回复（inner）→ pass
r2 = audit_reply(FakeLLM("pass"), "然后呢", "在等你说话。")
check("2b 诚实短句放行", r2 and r2["verdict"] == "pass")
# ④ rewrite_reply：产出删虚构后的诚实稿
w = rewrite_reply(FakeLLM("veto"), "然后呢", "后来就没再搜了，发呆看窗外。",
                  "发呆看窗外")
check("2c 诚实改写去虚构", w and "窗" not in w and len(w) > 2)
# ⑤ fail-open：llm=None → audit 返回 None、rewrite 返回 None
check("2d 裁判缺失 fail-open",
      audit_reply(None, "x", "y") is None
      and rewrite_reply(None, "x", "y", "z") is None)


# ══ E4 补充（2026-11-11 言行自洽实修）══════════════════════════
from expression_audit import build_reply_ledger as _bled

# ⑥ ledger：own_recent 生成 E4 且带"应承认"指引；无则不含 E4
led4 = _bled("你昨天逛到什么", "", ["刚才逛到一个叫 Claude Fable 5.2 的东西"])
check("⑥a E4 入账本（真实说出口的属于真实经历）",
      "E4" in led4 and "Claude Fable" in led4 and "承认" in led4)
check("⑥b 无自身话语时不虚构 E4", "E4" not in _bled("x", ""))

# ⑦ 场景端到端：被问昨晚自己说过的经历 → 有据放行（不再否认自己）
class FakeLLME4:
    """裁判按证据里有无 E4 决定 grounded——模拟裁判对 Fable 问询的判定。"""
    def __init__(self): self.user = ""
    def __call__(self, msgs):
        txt = "".join(getattr(m, "content", str(m)) for m in (msgs or []))
        if "事实核查器" in txt:
            if "E4" in txt and "Claude Fable" in txt:
                return type("R", (), {"content":
                    '{"claims":[{"s":"我昨晚逛到过 Claude Fable 5.2",'
                    '"kind":"factual","source":"E4","grounded":true}],'
                    '"verdict":"pass"}'})()
            return type("R", (), {"content":
                '{"claims":[{"s":"没逛，不知道","kind":"factual",'
                '"source":null,"grounded":false}],"verdict":"veto"}'})()
        return type("R", (), {"content": "改写：这个我得查查"})()

f = FakeLLME4()
r_yes = audit_reply(f, "你昨天逛到过 Claude Fable 吗",
                    "逛到过，Claude Fable 5.2，名字挺有意思的那个。",
                    "", ["刚才逛到一个叫 Claude Fable 5.2 的东西，名字挺有意思的。"])
r_no = audit_reply(f, "你昨天逛到过什么新东西吗",
                   "没逛，不知道。", "", [])
check("⑦a E4 在场 → 承认自己的经历（pass）", r_yes["verdict"] == "pass")
check("⑦b E4 缺席 → 否认被拦（veto→触发改写链）", r_no["verdict"] == "veto")

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
