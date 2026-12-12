"""2026-11-25 回归：上网拿到了新料，但发言材料被旧战绩挤掉。

1) 内部经历窗 40min→2h，18:25/18:57 逛到的东西 19:40 仍在；
2) 默认事实段剔除 24h 前的旧 ACTION（按话题回溯时仍可翻旧账）。
"""
import datetime
import logging
import os
import sys
import time

_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _root)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_root, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node
import continuous_cognition as CC

OK = []


def check(name, cond, detail=""):
    OK.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (" | " + detail if detail else ""))


kg = KnowledgeGraph()


def _add(age_min, text):
    created = datetime.datetime.fromtimestamp(
        time.time() - age_min * 60).strftime("%Y/%m/%d %H:%M:%S")
    kg.add_node(Node(id="Activity_activity_browse_测试_%d" % age_min,
                     label="declarative-episodic", graph_space="episodic",
                     created=created,
                     extra_attrs={"type": "activity_experience",
                                  "kind": "activity_browse",
                                  "value": "low", "text": text}))


_add(70, "在社区逛到个陌生标题：「Krea 3」——上面说：图像模型")
_add(180, "三小时前的旧体验")
out = CC._recent_activity_experiences(kg)
check("W1 70 分钟前的新料仍在窗内", any("Krea 3" in x for x in out), str(out))
check("W2 3 小时前旧料仍排除", all("三小时前" not in x for x in out))


class _Timeline:
    def __init__(self, rows):
        self.rows = rows

    def recent(self, n=None, event_type=None):
        return list(self.rows)


class _Fake:
    _SELF_ACTORS = ("haru",)
    _RUN_RESULT_ZH = {"defeat": "输了"}
    ledger_path = None

    def __init__(self):
        self.kg = kg
        self.timeline = _Timeline([
            {"ts": time.time() - 2 * 86400, "subject": "sts2_run",
             "actor": "haru", "ts_str": "23:54",
             "content": {"result": "defeat", "floor": 17}},
            {"ts": time.time() - 600, "subject": "sts2_run",
             "actor": "haru", "ts_str": "19:38",
             "content": {"result": "defeat", "floor": 12}},
        ])

    def _action_log_lines(self):
        return []

    def _activity_state_lines(self):
        return []


f = _Fake()
lines = CC.ContinuousCognition._life_events(f, k=8)
check("W3 默认剔除 24h 前旧 ACTION",
      all("第 17 层" not in x for x in lines), str(lines))
check("W4 今日 ACTION 与新料都还在",
      any("第 12 层" in x for x in lines) and any("Krea 3" in x for x in lines))
lines2 = CC.ContinuousCognition._life_events(f, k=8, topic_words=["17"])
check("W5 话题回溯仍能翻旧账", any("第 17 层" in x for x in lines2), str(lines2))

# 2026-11-26 追问轮修复：话题检索命中旧 ACTION 时不许占满 k，
# 必须给近窗浏览留 2 格——否则用户追问"你不是说随便看了看吗"时，
# 事实段全是旧战绩，她答"没看呢"越答越离题。
lines3 = CC.ContinuousCognition._life_events(f, k=4, topic_words=["17"])
check("W6 话题命中旧战绩时仍留浏览位",
      any("第 17 层" in x for x in lines3) and any("Krea 3" in x for x in lines3),
      str(lines3))
check("W7 旧战绩不再占满全部 k 格",
      sum(1 for x in lines3 if "杀戮尖塔" in x) <= 2, str(lines3))

print("\n%d/%d passed" % (sum(OK), len(OK)))
sys.exit(0 if all(OK) else 1)
