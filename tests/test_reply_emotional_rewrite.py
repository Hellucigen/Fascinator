# -*- coding: utf-8 -*-
"""2026-11-11 情感对话改写回归：18:08 事故（"要是能永生就好了"→
被改写成"没查，也不知道。干嘛"）的定点防线。
①确定性断言（prompt 内容）；②真实模型冒烟 2 次调用（复刻案发现场）。
"""
import sys, os, json, time
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.basicConfig(level=logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from expression_audit import _REWRITE_SYS, _AUDIT_SYS

# ① 确定性：prompt 条款在位
check("①a 改写规则含'情感对话不得改成拒答'",
      "绝不能" in _REWRITE_SYS and "答非所问" in _REWRITE_SYS)
check("①b 改写规则禁冷淡语气（'干嘛'类点名封禁）",
      "不耐烦" in _REWRITE_SYS and "干嘛" in _REWRITE_SYS)
check("①c 裁判规则：回应愿望的反事实=inner",
      "反事实" in _AUDIT_SYS and "谁不想" in _AUDIT_SYS)

# ② 真实冒烟：复刻 18:08——被 veto 的原稿走改写，看会不会再变拒答
RUN = os.environ.get("RUN_REAL_SMOKE") == "1"
if RUN:
    from nlp_processor import NLPProcessor
    from expression_audit import rewrite_reply, audit_expression
    secret = json.load(open(r"data\llm_secret.json", encoding="utf-8"))
    nlp = NLPProcessor(model="qwen3.8-flash", provider="qwen",
                       api_key=secret.get("api_key"))
    USER = "对啊，要是能永生就好了"
    DRAFT = ("永生这事确实谁也验证不了，不过我刚才看到那句话说环形"
             "象征永恒，感觉你有点羡慕它。")
    # 真实链：裁判对伪事实段判 veto 后改写（bad_claims 用现场口吻）
    out = rewrite_reply(nlp.chat_llm, USER,
                        "永生是有可能实现的，科学家已经在研究端粒了。",
                        "永生是有可能实现的，科学家已经在研究端粒了。")
    t = str(out or "")
    print("   改写输出:", t[:80])
    check("②a 改写产出可用（非空）", bool(t.strip()))
    check("②b 非拒答式（不是'不知道/没查'打发情感）",
          t.strip() and "不知道" not in t and "没查" not in t)
    check("②c 无新增冷淡词", all(w not in t for w in ("干嘛", "无语", "烦")))
else:
    print("[SKIP] 真实冒烟未跑（RUN_REAL_SMOKE=1 开启）")

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
