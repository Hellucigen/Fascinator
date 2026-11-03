# -*- coding: utf-8 -*-
"""主动表达出口质检三闸验收（2026-10-28 实锤复盘）。零 LLM。
运行：python tests/test_express_quality_gates.py

钉住的真实事故（话术原样取自当日日志/账本，非为测试构造）：
  半句照投   21:07 "刚才脑子里全是齿轮转动的声音，现在倒是彻底"（未闭合，
             且 0.95 复用 20:07 旧话）投递到了 QQ+Charon；
  句式传染   "刚才…脑子里…，现在/突然…"家族 19:38→21:07 连发五次，
             字面子串闸拦不住同义微调；
  内部经历盲区 20:56 体验入图（逛到特斯拉词条）不进事实段，21:06 她
             "在脑子里转了一圈"说不出转了什么。
"""
import os
import sys
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.path.join(_r, "FAS-Cognitive")
sys.path.insert(0, _cog)
import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node       # noqa: E402
from continuous_cognition import (                 # noqa: E402
    _is_unclosed_truncation, _echo_similarity_hit, _born_ts,
    _recent_activity_experiences)

FAIL = []
N = [0]


def check(name, cond, detail=""):
    N[0] += 1
    ok = bool(cond)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" +
          (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


# ── 闸①：残句（结构确凿未闭合才拦，合法收束一律放行）──────────
check("T1 尾悬双字连接词 → 判残句",
      _is_unclosed_truncation("外面安安静静的，现在倒是"))
check("T2 尾悬分隔符 → 判残句",
      _is_unclosed_truncation("我想跟你说说刚才逛到的那个词条，"))
check("T3 尾悬单字副词 → 判残句",
      _is_unclosed_truncation("刚才闪过的那个念头其实还很"))
check("T4 终止标点收束 → 放行",
      not _is_unclosed_truncation("刚才脑子里像有一串齿轮卡了一下，现在又转顺了。"))
check("T5 语气词收束（无标点）→ 放行",
      not _is_unclosed_truncation("今晚的月亮好像比昨天圆了一些呢"))
check("T6 '…的'式合法收束 → 放行（不误伤'软软的'级）",
      not _is_unclosed_truncation("刚看到的那个说法怪怪的"))
check("T7 短应答豁免", not _is_unclosed_truncation("晚安"))
check("T8 单分句无标点散文收束 → 放行",
      not _is_unclosed_truncation("今晚月色真美"))
check("T9 省略号=有意留白，不是残句",
      not _is_unclosed_truncation("刚才有个念头闪过，没抓住…"))

# ── 闸②：句式近似回声（字面闸拦不住的同义微调）─────────────────
_LEDGER = [
    (1.0, "刚才那阵子脑子里全是齿轮转动的声音，现在倒是彻底"),
    (2.0, "刚才脑子里像有一串齿轮卡了一下，现在又转顺了。"),
]
check("E1 21:07 真实半句 vs 20:07 旧话 → 复用率命中（事故原样钉桩）",
      _echo_similarity_hit("刚才脑子里全是齿轮转动的声音，现在倒是彻底",
                           _LEDGER))
check("E2 同句式换话题（'刚才…现在…'骨架但词面大异）→ 不误伤待观察位",
      not _echo_similarity_hit("刚才逛到一个挺有意思的辐射4模组页面", _LEDGER))
check("E3 短应答不参与相似度（与字面闸同豁免）",
      not _echo_similarity_hit("嗯是呀", _LEDGER))
check("E4 完全无关旧话 → 放行",
      not _echo_similarity_hit("今天窗外的雨断断续续下了好久", [(1.0, "上次那局杀戮尖塔打到九层")]))

# ── 闸③：内部经历扫描（activity_experience 近窗并流）──────────
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None
import datetime as _dt
now = time.time()
_recent = _dt.datetime.fromtimestamp(now - 60).strftime("%Y/%m/%d %H:%M:%S")
_stale = _dt.datetime.fromtimestamp(now - 3 * 3600).strftime("%Y/%m/%d %H:%M:%S")
kg.add_node(Node(id="Activity_activity_browse_特斯拉_1",
                 label="declarative-episodic", created=_recent,
                 extra_attrs={"type": "activity_experience",
                              "kind": "activity_browse", "value": "low",
                              "text": "随意逛了逛（memory）：看到「特斯拉（美国电动车及能源公司）_百度百科」，没细读。",
                              "source": "activities"}))
kg.add_node(Node(id="Activity_activity_browse_旧闻_2",
                 label="declarative-episodic", created=_stale,
                 extra_attrs={"type": "activity_experience", "kind": "activity_browse",
                              "value": "low", "text": "三小时前的旧体验（超窗）"}))
kg.add_node(Node(id="思考_不应混入", created=_recent,
                 extra_attrs={"type": "thought", "content": "内部痕迹不是体验"}))
out = _recent_activity_experiences(kg, now=now)
check("S1 近窗 activity_experience 被扫出（20:56 事故钉桩）",
      len(out) == 1 and "特斯拉" in out[0] and "脑内：" in out[0], out)
check("S2 超窗条目排除（只报近期，不翻旧账）",
      all("旧闻" not in l for l in out), out)
check("S3 非体验类型节点不混入",
      all("内部痕迹" not in l for l in out), out)
check("S4 未来时间戳防御",
      _recent_activity_experiences(
          kg, now=now - 86400) == [])

check("B1 _born_ts 兼容 now_str 斜杠格式", _born_ts(_recent) > 0)
check("B2 _born_ts 兼容 ISO T 分隔", _born_ts("2026-10-28T21:07:00") > 0)
check("B3 _born_ts 解析失败=0.0", _born_ts("不是时间") == 0.0)

# ── 接线断言（三闸确实挂在生产出口，沿用 test_express_pipeline P3 式）─
src = open(os.path.join(_cog, "continuous_cognition.py"),
           encoding="utf-8").read()
check("W1 _express 接残句闸（含长度截断路径）",
      '_fr == "length" or _is_unclosed_truncation(text)' in src)
check("W2 回声硬闸已并入句式近似判定",
      "or _echo_similarity_hit(text, _ledger)" in src)
check("W3 _life_events 已并流内部经历",
      "_recent_activity_experiences(" in src.split("def _recent_spoken")[0])
check("W4 连续残句有止损终态（防空烧）",
      '"repeated_unclosed"' in src)

print("── 汇总 ──")
if FAIL:
    print(f"失败 {len(FAIL)}/{N[0]}: {FAIL}")
    sys.exit(1)
print(f"通过 {N[0]} 条，全部通过")
