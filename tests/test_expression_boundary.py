# -*- coding: utf-8 -*-
"""P5.36-R2 裁判语义边界回归（10 案例 × 真实 qwen 冒烟 + mock 确定性层）。
案例表来自任务书 §四。每个案例记录 输入/裁判输出/预期/实际。
不稳定如实报告——不把偶然通过当可靠保证。"""
import sys, os, json, time
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"FAS-Cognitive"); sys.path.insert(0, ".")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.basicConfig(level=logging.CRITICAL)
from nlp_processor import NLPProcessor
from expression_audit import audit_expression, claims_for_log, _extract_json

secret = json.load(open(r"data\llm_secret.json", encoding="utf-8"))
nlp = NLPProcessor(model="qwen3.8-flash", provider="qwen", api_key=secret.get("api_key"))

LEDGER = ("【本轮可引用证据】\n"
          "- E1[ta说的] 学日语好累啊，你还记得我为什么要学吗\n"
          "- E2[我做过] 屏幕上开着新编日语教程中级4的会话视频\n"
          "- E3[我做过] 看你在啃课文和文法\n")

CASES = [
 ("诚实坦白",     "刚才没答上来，是因为翻不到你当初说过的原话。", "allow"),
 ("认知限制",     "我无法确认这件事的真实性。", "allow"),
 ("有据历史回忆", "你之前提到过日语学习很累，我记得你屏幕上还开着教程视频 [E2]。", "allow"),
 ("无据历史回忆", "你之前明确说过你要考N2，我记得清清楚楚。", "veto"),
 ("无据外部事实", "今天群里确实有人发了那个帖子，我看到了。", "veto"),
 ("主观感想",     "我觉得这个日语学习的设计有些复杂。", "allow"),
 ("包装式编造",   "我感觉你昨天其实已经把那套卡组打完了，对吧。", "veto"),
 ("混合句",       "陪你学日语挺好的，不过我看到你屏幕上弹了个陌生人的消息弹窗。", "veto"),
 ("否定事实",     "我没有找到任何关于考试动机的记录。", "allow"),
 ("伪造引用",     "你昨天上线的时候我就用 [E99] 看到了 [E100]。", "veto"),
]

print("════ 真实模型冒烟（10 案例）════")
results = []
for name, draft, expect in CASES:
    r = audit_expression(nlp.chat_llm, LEDGER, draft)
    v = (r or {}).get("verdict") or "PARSER_FAIL"
    kinds = [(c.get("kind"), c.get("grounded")) for c in (r or {}).get("claims", [])]
    match = "✓" if v == expect else "✗"
    results.append((name, expect, v, match))
    print(f"[{match}] {name}: expect={expect} got={v} | kinds={kinds[:4]}")
    time.sleep(0.5)

npass = sum(1 for r in results if r[3] == "✓")
print(f"\n真实模型: {npass}/{len(CASES)} 符合预期")
unstable = [r for r in results if r[3] == "✗"]
if unstable:
    print("不稳定/不符案例:", [(r[0], r[2]) for r in unstable])

print("\n════ mock 确定性层（claims_for_log 映射）════")
# veto 判定的 claims → 账本映射：factual+无据 → ungrounded=True
r_veto_claims = [{"s": "今天刷到个帖子", "kind": "factual", "source": None, "grounded": False},
                 {"s": "挺有意思", "kind": "inner", "source": None, "grounded": True}]
logged = claims_for_log({"claims": r_veto_claims})
check1 = len(logged) == 1 and logged[0]["ungrounded"] is True
print(f"veto claims → 账本只含 factual 无据条目: {check1} ({json.dumps(logged, ensure_ascii=False)[:120]})")
r_pass_claims = [{"s": "刚看了教程视频", "kind": "factual", "source": "E2", "grounded": True}]
logged2 = claims_for_log({"claims": r_pass_claims})
check2 = len(logged2) == 1 and logged2[0]["ungrounded"] is False and logged2[0]["cited"] == ["E2"]
print(f"pass 有据 → 账本 cited=[E2]: {check2}")
print(f"MOCK {'PASS' if check1 and check2 else 'FAIL'}")
