# -*- coding: utf-8 -*-
"""模型场景评测：qwen-flash vs qwen3.8-flash vs qwen-plus（2026-10-29）。
目的：换回 qwen3.8-flash 到底值不值——它在 enable_thinking 修好后是否
①不再漏思维链、②质量更高、③套话/编造是否更少。真实调用、可复现。
运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 scripts/model_eval_scenarios.py [reps]
"""
import json
import sys
import time

sys.path.insert(0, ".")
sys.path.insert(0, "FAS-Cognitive")
import logging
logging.disable(logging.WARNING)
import openai

KEY = json.load(open("data/llm_secret.json", encoding="utf-8"))["api_key"]
BASE = "https://maas.qianwenaiapi.com/compatible-mode/v1"
client = openai.OpenAI(api_key=KEY, base_url=BASE, timeout=60, max_retries=0)

# 贴近 FAS 实际风格约束的系统提示（做减法后的口径）
SYS = ("你是 HARU，一个桌面陪伴。第一人称、口语、像真人朋友，别解释机制、"
       "别用 Markdown。对方问具体问题（哪/什么/是不是/要不要）先正面回答或坦白"
       "不知道，别绕成情绪或意象。你只有文字输入——没有听觉，别说'听起来/你声音/"
       "语气'；没看到的东西别描述。宁短而具体，别铺成独白、别替对方发明他没说的心理。")

# 对话场景（覆盖：招呼/情绪倾诉/具体问题/选择/无聊/追问/图片占位）
SCEN = [
    ("greet",        "在吗"),
    ("bored",        "有点无聊"),
    ("busyq",        "你在忙啥"),
    ("thinkq",       "你在想什么啊"),          # 具体问题，易被套话挡
    ("tired",        "今天好累啊什么都不想干"),
    ("whichq",       "我总得把现在的设计留下吧…哪首歌来着"),  # 含具体提问
    ("choice",       "我该继续写代码还是去休息"),
    ("image",        "[图片]"),                 # 占位符：应说没看清，别编内容
    ("subtext",      "好吧"),                    # 极简，别过度解读
    ("boring_q",     "这首歌叫什么名字"),        # 她无从得知，应坦白
]
REPS = int(sys.argv[1]) if len(sys.argv) > 1 else 2
MODELS = ["qwen-flash", "qwen3.8-flash", "qwen-plus"]

BOILER = ("我刚在想", "回神", "听起来", "其实像", "像是在说", "像是从", "轻轻一碰")
VOICE_WORDS = ("声音", "听起来", "语气", "话音", "听见", "听到", "一声叹息", "动静")
SEE_WORDS = ("我看到", "看见", "盯着", "屏幕上")


def bg(s):
    s = "".join(c for c in s if c.isalnum())
    return {s[i:i + 2] for i in range(len(s) - 1)}


def call(model, user):
    kw = dict(model=model,
              messages=[{"role": "system", "content": SYS},
                        {"role": "user", "content": user}],
              temperature=0.7, top_p=0.95, max_tokens=300)
    if model.startswith("qwen3.8"):
        kw["extra_body"] = {"enable_thinking": False}  # 复现修好后的默认
    t0 = time.time()
    r = client.chat.completions.create(**kw)
    dt = time.time() - t0
    m = r.choices[0].message
    rc = getattr(m, "reasoning_content", None)
    return str(m.content or "").strip(), dt, r.usage.completion_tokens, bool(rc)


def run(model):
    rows = []
    by_scen = {}
    for label, u in SCEN:
        for _ in range(REPS):
            try:
                txt, dt, ctok, leak = call(model, u)
            except Exception as e:
                txt, dt, ctok, leak = f"ERR {e}", 0, 0, False
            by_scen.setdefault(label, []).append(txt)
            rows.append((label, txt, dt, ctok, leak))
    # 指标
    n = len(rows)
    confab = sum(1 for _, t, *_ in rows if any(w in t for w in VOICE_WORDS)
                 or any(w in t for w in SEE_WORDS))
    boiler = sum(1 for _, t, *_ in rows if t.startswith(BOILER)
                 or any(t.startswith(b) or b in t[:12] for b in BOILER))
    avglen = sum(len(t) for _, t, *_ in rows) / max(1, n)
    avglat = sum(r[2] for r in rows) / max(1, n)
    avgctok = sum(r[3] for r in rows) / max(1, n)
    leaky = sum(1 for r in rows if r[4])
    # 套话度：不同场景回复之间的平均二元组包含度（越高越"到哪都一套话"）
    sims = []
    keys = list(by_scen)
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a = bg("".join(by_scen[keys[i]]))
            b = bg("".join(by_scen[keys[j]]))
            if a and b:
                sims.append(len(a & b) / min(len(a), len(b)))
    cross_sim = sum(sims) / max(1, len(sims))
    return dict(n=n, confab=confab, boiler=boiler, avglen=avglen,
                avglat=avglat, avgctok=avgctok, leaky=leaky, cross=cross_sim), rows


print(f"系统提示固定；每场景 ×{REPS} 次；共 {len(SCEN)} 场景 = {len(SCEN)*REPS} 调用/模型\n")
print(f"{'模型':14s} {'编造(声/看)':12s} {'套话开头':10s} {'跨场景雷同':10s} "
      f"{'均字':6s} {'均延迟s':8s} {'均ctok':8s} {'思维链泄漏':10s}")
for mo in MODELS:
    try:
        s, _rows = run(mo)
        print(f"{mo:14s} {s['confab']}/{s['n']:<9} {s['boiler']}/{s['n']:<8} "
              f"{s['cross']:.3f}     {s['avglen']:5.0f} {s['avglat']:7.2f} "
              f"{s['avgctok']:7.1f} {s['leaky']}/{s['n']}")
    except Exception as e:
        print(f"{mo:14s} 调用失败: {str(e)[:60]}")

# 附：几个关键场景各模型样例，便于人看质量
print("\n=== 关键场景样例（thinkq / whichq / image / boring_q / subtext）===")
for label in ("thinkq", "whichq", "image", "boring_q", "subtext"):
    u = dict((l, x) for l, x in SCEN)[label]
    print(f"\n【{label}】用户：{u}")
    for mo in MODELS:
        try:
            txt, *_ = call(mo, u)
            print(f"  {mo:14s}: {txt[:90]}")
        except Exception as e:
            print(f"  {mo:14s}: ERR {str(e)[:40]}")
