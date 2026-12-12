# -*- coding: utf-8 -*-
"""P5.28：_raw_dialog 前缀泄漏修复回归
覆盖：①被动对话正常进入主动上下文（引号记录式、内容/时间序不变）
②主动历史占位不回喂原文 ③渲染不再产生可模仿的"我答："话轮标记
④用户行"用户说："保留（scene_for_ci 判定依赖）⑤被动 L2 组装不受影响"""
import sys
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import json, os, tempfile

os.chdir(tempfile.mkdtemp())
os.makedirs("data", exist_ok=True)
json.dump([
 {"time": "2026-11-08T10:00:00", "user_input": "晚上好", "system_response": "晚上好呀。", "epistemic": "utterance"},
 {"time": "2026-11-08T10:01:00", "user_input": "(主动)", "system_response": "我刚翻完那份文档。", "proactive": True, "epistemic": "utterance"},
 {"time": "2026-11-08T10:02:00", "user_input": "在忙什么", "system_response": "在看你的屏幕，你在写代码。", "epistemic": "utterance"},
], open(r"data\chat_log.json", "w", encoding="utf-8"), ensure_ascii=False)

from chat_log import ChatLog
from continuous_cognition import ContinuousCognition, render_cognitive_state
from nlp_processor import render_recent_dialogue

cfg = {"grounded_voice": True, "continuous_cognition": {}}
cc = ContinuousCognition.__new__(ContinuousCognition)   # 跳过重初始化，只测纯方法
cc.chat_log = ChatLog()
from graph_model import KnowledgeGraph
cc.kg = KnowledgeGraph()
cc.cfg = cfg["continuous_cognition"]
cc.config = cfg

ok = []
def check(name, cond):
    ok.append(cond)
    print(("[PASS] " if cond else "[FAIL] ") + name)

raw = cc._raw_dialog(k=6)
text = "\n".join(raw)

# ① 被动行：引号记录式、原内容保留、时间序
check("①a 我回答过（引号记录式）出现在被动行", '我回答过：“晚上好呀。”' in text)
check("①b 原回答内容未变", "在看你的屏幕，你在写代码。" in text)
check("①c 时间戳保留", "10:00" in text and "10:02" in text)
check("①d 顺序：用户说 在 我回答过 之前（同轮内）",
      text.find("用户说：晚上好") < text.find("我回答过：“晚上好呀。”"))
# ② 主动历史：占位不回喂原文
check("② 主动历史不回喂原文", ("我刚翻完那份文档" not in text)
      and "我主动说过一句话" in text)
# ③ 渲染不再产生"我答："话轮标记（含头部声明更新）
check("③a 全上下文无'我答：'", "我答：" not in text)
check("③b 头部声明更新为记录式措辞", "不是要接着说的话头" in text)
# ④ 用户行保留（scene_for_ci 依赖）
check("④ 用户行'用户说：'保留", "用户说：晚上好" in text)
ln_dep = open(r"E:\Project\Repositories\Fascinator\FAS-Cognitive\continuous_cognition.py",
              encoding="utf-8").read()
check("④b scene_for_ci 的'用户说：'判定代码未变", '"用户说：" in str(ln)' in ln_dep)
# ⑤ 被动 L2 组装不受影响（render_recent_dialogue 自有格式，从未含"我答"）
l2 = render_recent_dialogue(cc.chat_log.recent(n=5), limit=5, max_chars=80)
check("⑤ 被动 L2 渲染不受影响（FAS（…答的）格式在）", "FAS（" in l2 and "我答：" not in l2)
# ⑥ 最终主动材料：render_cognitive_state + build_proactive_user 组装后无泄漏标记
n = type("N", (), {"id": "CI_T", "extra_attrs": {"basis": []}})()
ctx = render_cognitive_state(cc.kg, ci=n, raw_dialog=raw)
check("⑥ 最终认知切片无'我答：'", "我答：" not in ctx)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
