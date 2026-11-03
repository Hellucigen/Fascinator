# test_commit_p44.py — P4.4 验收：搜索词品质 + 缺口驱动补充调查
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p44.py
import os
import sys
import types
from collections import deque

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node
import comm_state as CS
import continuous_cognition as CC

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:170]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


# ── 1 搜索词品质：对话噪声剥离 ──
cases = [
    ("【E2E验收】你去查一下《明日方舟：终末地》国服的上线时间，查到了告诉我",
     ["明日方舟：终末地"], "明日方舟：终末地"),
    ("帮我查一下三角洲行动的赛季时间",
     ["三角洲行动"], "三角洲行动"),
    ("我想知道steam冬季大促什么时候开始，帮我查一下",
     ["steam冬季大促"], "steam冬季大促"),
]
for text, nodes, expect_disp in cases:
    q, d = CS.extract_search_query(text, nodes, CS.norm_key(expect_disp))
    check(f"1 {text[:14]}… → query 含目标+限定、无噪声",
          expect_disp.replace(" ", "") in q.replace(" ", "")
          and "帮我" not in q and "告诉我" not in q
          and "E2E" not in q and "你去" not in q,
          f"q={q!r} d={d!r}")

# ── 2 缺口驱动补充搜索 ──
ea = {"target_disp": "明日方舟：终末地", "target_key": "明日方舟终末地",
      "cstate": "working", "attempts": 1,
      "gaps": [("no_date", "缺日期"), ("indirect_only", "缺直接确认")],
      "aspects": ["上线时间"],
      "search_rounds": [{"query": "《明日方舟：终末地》国服 上线时间"}]}
q1 = CS.next_investigation_query(ea, 12345)
check("2a no_date 缺口 → 调整为'正式上线 公告 日期'",
      q1 is not None and "公告" in q1 and "正式" in q1, str(q1))
ea["search_rounds"].append({"query": q1})
q2 = CS.next_investigation_query(ea, 12345)
check("2b 已搜过 no_date → 换 indirect_only 方向",
      q2 is not None and "官方" in q2 and q2 != q1, str(q2))
ea["search_rounds"].append({"query": q2})
q3 = CS.next_investigation_query(ea, 12345)
check("2c 全部缺口已搜过 → None（不无限循环）", q3 is None, str(q3))

# ── 3 多轮进展判定：同 query 不重复 ──
ea3 = {"target_disp": "X", "target_key": "x",
       "gaps": [("no_direct", "缺")], "aspects": [],
       "search_rounds": [{"query": "X 详细 说明"}]}
check("3 已搜过的 query 不再构造", CS.next_investigation_query(ea3, 1) is None)

# ── 4 无缺口 → None ──
ea4 = {"target_disp": "X", "target_key": "x", "gaps": [], "search_rounds": []}
check("4 无缺口 → None（不凭空调整）",
      CS.next_investigation_query(ea4, 1) is None)

# ── 5 search_rounds 落账（app 源码含写入）──
app_src = open(os.path.join(_r, "app.py"), encoding="utf-8").read()
check("5 search_rounds 在承诺搜索分支中写入",
      'search_rounds' in app_src and 'relevant_n' in app_src)

# ── 6 P5.6 概念标题清洗与防垃圾闸 ──
check("6a 剥站点后缀", CS.clean_concept_title("流浪行星_百度百科") == "流浪行星",
      repr(CS.clean_concept_title("流浪行星_百度百科")))
check("6b 剥来源分隔", CS.clean_concept_title("流浪行星 - 网易云音乐") == "流浪行星",
      repr(CS.clean_concept_title("流浪行星 - 网易云音乐")))
check("6c 剥括注", CS.clean_concept_title("流浪行星（天文现象）简介") == "流浪行星简介",
      repr(CS.clean_concept_title("流浪行星（天文现象）简介")))
check("6d 防垃圾：无关结果不建概念",
      CS.concept_eligible("你（汉语文字）_百度百科", "你，汉语拼音rèn",
                          "流浪行星") == "",
      repr(CS.concept_eligible("你（汉语文字）_百度百科", "你，汉语拼音rèn", "流浪行星")))
check("6e 相关结果合格且返回清洗名",
      CS.concept_eligible("流浪行星_百度百科", "流浪行星是不绕恒星运动的行星",
                          "流浪行星") == "流浪行星",
      repr(CS.concept_eligible("流浪行星_百度百科",
                               "流浪行星是不绕恒星运动的行星", "流浪行星")))
check("6f 过短标题不合格",
      CS.concept_eligible("你 - 网易云音乐", "", "流浪行星") == "",
      repr(CS.concept_eligible("你 - 网易云音乐", "", "流浪行星")))
check("6g 意图词搜索路径接 extract_search_query",
      "extract_search_query" in app_src and "_csq" in app_src,
      "app.py 意图词分支缺查询清洗接线")

# ── 7 P5 断点修复：承诺分支 target_disp 先赋值后使用 ──
# （2026-11-01 实锤：知识沉淀/命题提取块引用未定义的 target_disp，
#   NameError 被 except+debug 吞掉，P5/P5.5 在承诺分支静默失效）
import ast as _ast
_app_ast = _ast.parse(app_src)
_fn = next((_n for _n in _app_ast.body
            if isinstance(_n, _ast.FunctionDef)
            and _n.name == "_self_search_once"), None)
check("7a 找到 _self_search_once", _fn is not None)
if _fn is not None:
    _assign_ln = min((_n.lineno for _n in _ast.walk(_fn)
                      if isinstance(_n, _ast.Assign)
                      and any(isinstance(_t, _ast.Name)
                              and _t.id == "target_disp"
                              for _t in _n.targets)), default=10 ** 9)
    _use_ln = min((_n.lineno for _n in _ast.walk(_fn)
                   if isinstance(_n, _ast.Name)
                   and _n.id == "target_disp"
                   and isinstance(_n.ctx, _ast.Load)), default=10 ** 9)
    check("7b target_disp 先赋值后使用", _assign_ln < _use_ln,
          f"assign@{_assign_ln} use@{_use_ln}")

# ── 8 结果级相关性闸（承诺门认领）──
_garbage = [{"title": "土（汉语文字）_百度百科", "snippet": "土，汉语汉字"},
            {"title": "土_土怎么读_土的意思 - 汉语字典", "snippet": ""}]
_real = [{"title": "甲烷循环_百度百科", "snippet": "甲烷循环指甲烷的生成与消耗"},
         {"title": "土卫六_百度百科", "snippet": "土卫六有甲烷循环"}]
check("8a 垃圾结果对目标不相关",
      CS.record_relevant_for_target(_garbage, "甲烷循环") is False,
      str(CS.record_relevant_for_target(_garbage, "甲烷循环")))
check("8b 相关结果对目标相关",
      CS.record_relevant_for_target(_real, "甲烷循环") is True,
      str(CS.record_relevant_for_target(_real, "甲烷循环")))
check("8c 无结构化 results → fail-open（不误杀旧记录）",
      CS.record_relevant_for_target([], "甲烷循环") is True
      and CS.record_relevant_for_target(None, "甲烷循环") is True,
      str(CS.record_relevant_for_target([], "甲烷循环")))
check("8d 门认领源码含结果级闸",
      "record_relevant_for_target" in
      open(os.path.join(_r, "FAS-Cognitive", "continuous_cognition.py"),
           encoding="utf-8").read(),
      "continuous_cognition 认领缺结果级闸")
check("8e 引擎层多段重试接线",
      "多段查询退化" in
      open(os.path.join(_r, "FAS-Cognitive", "actions", "web_search.py"),
           encoding="utf-8").read(),
      "web_search 缺多段重试")

# ── 9 target_key 泛称降权 ──
check("9a 实体优先于泛称尾词",
      CS.target_key(["甜味剂", "危害", "最新研究"],
                    "你去查一下甜味剂的危害最新研究，查到了告诉我")
      == "甜味剂",
      str(CS.target_key(["甜味剂", "危害", "最新研究"],
                        "你去查一下甜味剂的危害最新研究，查到了告诉我")))
check("9b 泛称兜底（句中只有泛称时照选）",
      CS.target_key(["发现方式"], "查一下发现方式") == "发现方式",
      str(CS.target_key(["发现方式"], "查一下发现方式")))
check("9c 头名词检测：泛称短语尾不再漏网（P5.8 原则化）",
      CS.target_key(["极光", "能看到的地点"],
                    "极光在哪些地点能看到，查一下") == "极光",
      str(CS.target_key(["极光", "能看到的地点"],
                        "极光在哪些地点能看到，查一下")))
check("9d 疑问前缀降权",
      CS.target_key(["怎么养水豚", "水豚"], "查一下") == "水豚",
      str(CS.target_key(["怎么养水豚", "水豚"], "查一下")))

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
