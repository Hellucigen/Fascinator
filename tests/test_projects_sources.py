# -*- coding: utf-8 -*-
"""信息源扩建回归（2026-11-10）：深读 API/Steam 源/projects 三活动。
全部 mock HTTP——零真实联网、零生产数据（tmp 目录）。"""
import json
import os
import sys
import tempfile
import time
import types

ROOT = r"E:\Project\Repositories\Fascinator"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "FAS-Cognitive"))
sys.stdout.reconfigure(encoding="utf-8")
import logging
logging.basicConfig(level=logging.CRITICAL)

ok = []
def check(name, cond):
    ok.append(bool(cond))
    print(("[PASS] " if cond else "[FAIL] ") + name)

import activities as _A
import projects as _P

TMP = tempfile.mkdtemp(prefix="haru_proj_")
os.environ["FAS_LIVING_DATA_DIR"] = TMP
_A._STATE_PATH_OVERRIDE = os.path.join(TMP, "activities_state.json")

# ── 1. 注册：三活动进调度表 ────────────────────────────────
names = [n for n, *_ in _A.ACTIVITIES]
check("1a digest/n2/wiki 已注册",
      {"digest", "n2", "wiki"} <= set(names))

# ── 2. _api_deep_read：B站 view API ───────────────────────
_seen = {}
def fake_http(url):
    _seen["last"] = url
    if "web-interface/view" in url:
        return json.dumps({"code": 0, "data": {
            "desc": "这期讲了 N2 语法三点，含例题。",
            "owner": {"name": "日语老师阿树"},
            "stat": {"view": 12345, "like": 678, "reply": 90}}})
    if "hn.algolia.com/api/v1/items" in url:
        return json.dumps({"children": [
            {"text": "<p>这个观点<b>早有争论</b>，看 2019 年的讨论</p>"},
            {"text": "实测跑不通，作者没回复 bug"}]})
    raise RuntimeError("不该请求其他源")
_A._feed_http = fake_http
r = _P.__dict__  # projects 内 _api_deep_read 在 activities：测 activities 侧
res = _A._api_deep_read("https://www.bilibili.com/video/BV1xx411c7mD")
check("2a B站深读走 view API（desc+数据）",
      res.get("ok") and "N2 语法三点" in res["text"]
      and "日语老师阿树" in res["text"] and "web-interface/view"
      in _seen["last"])

res2 = _A._api_deep_read("https://news.ycombinator.com/item?id=42042042")
check("2b HN 深读抓评论区（剥 HTML）",
      res2.get("ok") and "早有争论" in res2["text"]
      and "<" not in res2["text"])

# 非 B站/HN → 回落 read_page（_api_deep_read 内是函数级 from-import，
# 必须在导入后 patch 源模块属性，且调用时才生效——这里读的是已绑定的
# read_page 名字，故改为直接喂一个不匹配 API 规则的 URL 触发 import 路径）
import living_loop as _LL
_LL.read_page = lambda url, **k: {"ok": True, "text": "页面正文",
                                  "source": url}
res3 = _A._api_deep_read("https://www.ithome.com/0/85/123.htm")
check("2c 其他页面回落 read_page",
      res3.get("text") == "页面正文")

# ── 3. _forum_items：Steam 新闻源解析 ─────────────────────
def fake_http2(url):
    if "ISteamNews" in url:
        return json.dumps({"appnews": {"newsitems": [
            {"title": "杀戮尖塔2 更新：新遗物与平衡性调整",
             "url": "https://store.steampowered.com/news/1"},
            {"title": "", "url": "skip"}]}})
    raise RuntimeError("network blocked")
_A._feed_http = fake_http2
items = _A._forum_items({"activity_forum_feeds": ["steam"]})
check("3a steam 源解析出条目（空标题被过滤）",
      len(items) == 1 and items[0]["src"] == "steam"
      and "杀戮尖塔2" in items[0]["title"])

# ── 4. digest_beat：晨报 ──────────────────────────────────
_notes = []
_REAL_NOTE = _A._note_experience   # 真函数（首次 patch 前保存，9f 链路断言用）
_A._note_experience = lambda ctx, text, kind, value="low", concept="", **kw: \
    _notes.append((kind, text, value, concept))
_A._graph_strength = lambda ctx: [("特斯拉", 0.5, "persistent", {}),
                                  ("N2考试", 0.4, "attention", {}),
                                  ("计算机网络", 0.3, "novel", {})]
def fake_sf():
    def f(q, top_n=3):
        return [{"title": "特斯拉Q3财报发布", "url": "https://s/1",
                 "snippet": "特斯拉第三季度交付量创新高，能源业务增速超过汽车业务。"}]
    return f
_LL.web_search_fn = fake_sf
from graph_model import KnowledgeGraph
_kg4 = KnowledgeGraph()          # digest 主路扫 kg 节点去重
ctx = {"config": {"living_loop_daily_web_budget": 400}, "kg": _kg4,
       "curiosity": None, "engine": None}
state = {}
# 4i. 主路：feed 优先（v2 重设计——话题=今日新闻事件，不是抽象概念）
_orig_fi = _A._forum_items
_A._forum_items = lambda cfg: [
    {"title": "杀戮尖塔2 补丁 0.112：新遗物与平衡性调整", "src": "steam",
     "url": "https://store.steampowered.com/news/9"},
    {"title": "短", "src": "hn", "url": ""}]
_A._api_deep_read = lambda url: {"ok": True, "source": url,
                                 "text": "开发者日志：加强了防御牌体系，"
                                         "修复了观者卡死动画的 bug。"}
d = _P.digest_beat(ctx, state)
_A._forum_items = _orig_fi
check("4i 晨报主路=feed 事件+深读正文（信息量在文本里）",
      d["done"] and _notes[-1][0] == "activity_digest"
      and "杀戮尖塔2 补丁" in _notes[-1][1]
      and "防御牌体系" in _notes[-1][1]
      and _notes[-1][2] == "medium")
check("4j 短标题被滤+近窗去重后可再跑+last_day 盖戳",
      "「短」" not in _notes[-1][1]
      and state["digest"]["last_day"] == time.strftime("%Y-%m-%d"))
# 4k. 后备路：feed 全空 → 概念搜索（旧路径保留且 snippet 正文入库）
state2 = {}
_orig_fi2 = _A._forum_items
_A._forum_items = lambda cfg: []
d2 = _P.digest_beat({"config": {"living_loop_daily_web_budget": 400},
                     "kg": _kg4, "curiosity": None, "engine": None}, state2)
_A._forum_items = _orig_fi2
check("4k 后备路走概念搜索且带摘要正文",
      _notes[-1][0] == "activity_digest"
      and "交付量创新高" in _notes[-1][1])
check("4b 晨报落盘 md+state 记账",
      os.path.exists(os.path.join(TMP, "digest",
                                  "晨报_" + time.strftime("%Y-%m-%d")
                                  + ".md"))
      and state["digest"]["last_day"] == time.strftime("%Y-%m-%d"))
check("4c 预算记账发生（3 次搜索=3 次计账）",
      json.load(open(os.path.join(TMP, "living_ledger.json")))
      ["daily_web_calls"][time.strftime("%Y-%m-%d")] >= 3)

# ── 5. n2_beat：从用户话语收割日语词+查证 ────────────────
from graph_model import KnowledgeGraph, Node
kg = KnowledgeGraph()
kg.add_node(Node("话语_20261110_x", extra_attrs={
    "text": "今天课文里有「かまわん」这种口语说法", "ts": time.time()}))
ctx5 = {"config": {"living_loop_daily_web_budget": 40}, "kg": kg}
notes_before = len(_notes)
d5 = _P.n2_beat(ctx5, state)
word = (d5.get("word") or "")
check("5a 生词本收割到假名词", d5["done"] and len(word) >= 2)
check("5b 记账+体验含出处原句",
      len(_notes) == notes_before + 1 and word in _notes[-1][1]
      and "课文里" in _notes[-1][1])
nb = json.load(open(os.path.join(TMP, "n2_notebook.json"),
                   encoding="utf-8"))
check("5c notebook 持久化（word/gloss_src 键在）",
      nb and nb[0]["word"] == word and "gloss_src" in nb[0])
d5b = _P.n2_beat(ctx5, state)   # 同一批话语再来一拍
check("5d 已收割词不重复入账",
      len(json.load(open(os.path.join(TMP, "n2_notebook.json"),
                         encoding="utf-8"))) == len(nb))

# ── 6. wiki_beat：卡组笔记渐进 ───────────────────────────
notes_b6 = len(_notes)
w6 = {"config": {}, "kg": None}
r6 = _P.wiki_beat(w6, state)
wp = os.path.join(TMP, "sts2_wiki", "卡组笔记.md")
check("6a 笔记文件产出（标题+首批小节）",
      r6["done"] and os.path.exists(wp)
      and "卡组笔记" in open(wp, encoding="utf-8").read())
prog1 = state["wiki"]["done"]
state["wiki"]["last_ts"] = 0      # 越过 30 分钟间隔
r6b = _P.wiki_beat(w6, state)
check("6b 二拍推进 +4 且体验已入图",
      r6b["done"] and state["wiki"]["done"] == prog1 + 4
      and any(n[0] == "activity_wiki" for n in _notes))

# ── 7. 跟进 tracker 闭环（2026-11-11 自主扩建）─────────────
notes7 = len(_notes)
kg7 = KnowledgeGraph()
kg7.add_node(Node("杀戮尖塔", extra_attrs={"interest": {"level": 0.9}}))
kg7.nodes["杀戮尖塔"].activation = 0.6
kg7.add_node(Node("N2考试", extra_attrs={"interest": {"level": 0.8}}))
kg7.add_node(Node("零件_按键W", label="procedural",
                  extra_attrs={"interest": {"level": 0.9}}))  # 引擎零件→不可见
kg7.add_node(Node("特斯拉", extra_attrs={"interest": {"level": 0.3}}))
kg7.nodes["特斯拉"].activation = 0.2
ctx7 = {"config": {"living_loop_daily_web_budget": 400,
                   "pc_autonomy": {"level": "off"}},
        "kg": kg7, "curiosity": None, "engine": None}
anchors = _P._interest_anchors(ctx7)
check("7-0 锚点来自兴趣系统且滤引擎零件",
      "杀戮尖塔" in anchors and "N2考试" in anchors
      and "零件_按键W" not in anchors)

st7 = {}
feed = [{"title": "杀戮尖塔2 补丁 0.113：新增遗物与平衡调整", "url": "https://s/p113",
         "src": "steam"},
        {"title": "N2考试报名将于下周开启", "url": "", "src": "ithome"},
        {"title": "某新手机发布会定档", "url": "https://s/x", "src": "hn"}]
added = _P.track_record(ctx7, st7, feed)
check("7a 归属：命中锚点入队/未命中不入",
      {p for p, _ in added} == {"杀戮尖塔", "N2考试"}
      and st7["track"]["projects"]["杀戮尖塔"]["items"][0]["status"] == "待深读"
      and st7["track"]["projects"]["N2考试"]["items"][0]["status"] == "待核实")
added2 = _P.track_record(ctx7, st7, feed[:1])   # 同一标题再来一次
check("7b 重复事件去重（零新增）", added2 == []
      and len(st7["track"]["projects"]["杀戮尖塔"]["items"]) == 1)
_P.track_record(ctx7, st7, [{"title": "杀戮尖塔2 主机版移植官宣",
                             "url": "https://s/port", "src": "hn"}])
check("7c 新进展=同项目第二事件",
      len(st7["track"]["projects"]["杀戮尖塔"]["items"]) == 2)

# 7d digest 集成：深读过的条目登记为已记录（免二次网络）
_A._forum_items = lambda cfg: [
    {"title": "杀戮尖塔2 补丁 0.114 上线", "src": "steam",
     "url": "https://s/p114"}]
_A._api_deep_read = lambda url: {"ok": True, "source": url,
                                 "text": "0.114 版本说明：修复无限循环事件，调整商店概率。"}
state_d = {}
_P.digest_beat({"config": {"living_loop_daily_web_budget": 400},
                "kg": kg7, "curiosity": None, "engine": None}, state_d)
tp = state_d["track"]["projects"]["杀戮尖塔"]["items"]
p114 = [x for x in tp if "0.114" in x["title"]]
check("7d digest 深读条目登记为已记录带正文",
      bool(p114) and p114[0]["status"] == "已记录"
      and "商店概率" in p114[0]["excerpt"])

# 7e track_beat 深读推进 + 体验带证据 + 经 state 文件重启续跑
_A._save_state(state_d)
_A._api_deep_read = lambda url: {"ok": True, "source": url,
                                 "text": "补丁说明：防御牌体系整体加强，新遗物「沙漏」可在第一层出现。"}
# 跨拍合并：7c 登记的 0.113（待深读）并入 digest 之后的队列——
# 真实节奏就是 digest 登记新事件、track 消化包括历史在内的存量
_std = state_d.setdefault("track", {}).setdefault("projects", {})
for _p, _pd in st7["track"]["projects"].items():
    _tgt = _std.setdefault(_p, {"items": [], "last_ts": 0})
    _keys = {x["title"][:20] for x in _tgt["items"]}
    for _it in _pd["items"]:
        if _it["title"][:20] not in _keys:
            _tgt["items"].append(_it)
    _tgt["last_ts"] = max(_tgt["last_ts"], _pd["last_ts"])
_A._save_state(state_d)   # 先落盘：track_available 读的是 state 文件
check("7e0 有待办时 track 可上台",
      _P.track_available({"config": {}, "kg": kg7})[0] is True)
r7 = _P.track_beat({"config": {"living_loop_daily_web_budget": 400},
                    "kg": kg7, "curiosity": None, "engine": None}, state_d)
_A._save_state(state_d)   # beat 后再落盘，模拟调度器存盘节奏
fresh = json.load(open(os.path.join(TMP, "activities_state.json"),
                       encoding="utf-8"))["track"]
p113 = [x for pd in fresh["projects"].values() for x in pd["items"]
        if "0.113" in x["title"]]
check("7e 深读完成→已记录+excerpt+体验入图（重启后仍可续跑）",
      r7["done"] and p113 and p113[0]["status"] == "已记录"
      and "沙漏" in p113[0]["excerpt"]
      and any(n[0] == "activity_track" for n in _notes[notes7:]))

# 7f 网络失败两次→静默出局
state_f = {"track": {"projects": {"杀戮尖塔": {"last_ts": time.time(), "items": [
    {"title": "失败条目测试", "url": "https://s/fail", "src": "hn",
     "ts": time.time(), "tries": 0, "status": "待深读", "excerpt": ""}]}}}}
def boom(url): raise RuntimeError("net down")
_A._api_deep_read = boom
_P.track_beat({"config": {"living_loop_daily_web_budget": 400},
               "kg": kg7, "curiosity": None, "engine": None}, state_f)
it_f = state_f["track"]["projects"]["杀戮尖塔"]["items"]
check("7f1 失败一次→待核实不写体验", len(it_f) == 1
      and it_f[0]["status"] == "待核实" and it_f[0]["tries"] == 1)
_P.track_beat({"config": {"living_loop_daily_web_budget": 400},
               "kg": kg7, "curiosity": None, "engine": None}, state_f)
check("7f2 两次失败→静默出局（不制造噪音）",
      len(state_f["track"]["projects"]["杀戮尖塔"]["items"]) == 0)

# 7g 无来源条目：永不网络
calls = {"n": 0}
def counting(url):
    calls["n"] += 1
    raise RuntimeError
_A._api_deep_read = counting
state_g = {"track": {"projects": {"N2考试": {"last_ts": time.time(), "items": [
    {"title": "N2考试报名将于下周开启", "url": "", "src": "ithome",
     "ts": time.time(), "tries": 0, "status": "待核实", "excerpt": ""}]}}}}
_P.track_beat({"config": {}, "kg": kg7, "curiosity": None,
               "engine": None}, state_g)
check("7g 缺来源→待核实且零网络调用", calls["n"] == 0
      and state_g["track"]["projects"]["N2考试"]["items"][0]["status"] == "待核实")

# 7h 空结果：无待办→不上台、beat 空手、零写入
notes_h = len(_notes)
_A._save_state({"track": {"projects": {}}})   # 模拟全部消化完的干净状态
check("7h0 无待办不上台",
      _P.track_available({"config": {}, "kg": kg7})[0] is False)
r_h = _P.track_beat({"config": {}, "kg": kg7, "curiosity": None,
                     "engine": None}, {"track": {"projects": {}}})
check("7h 空结果合法（done=False 零体验）", r_h["done"] is False
      and len(_notes) == notes_h)

# 7i 无界增长防护
state_i = {"track": {"projects": {}}}
for i in range(10):
    state_i["track"]["projects"]["项目%d" % i] = {
        "last_ts": time.time() - i, "items": [
            {"title": "条目%d" % j, "url": "u", "src": "s", "ts": time.time(),
             "tries": 0, "status": "已记录", "excerpt": ""} for j in range(7)]}
_P._track_gc(state_i["track"], time.time())
check("7i GC：项目≤8 且每项目条目≤5",
      len(state_i["track"]["projects"]) <= 8
      and all(len(pd["items"]) <= 5
              for pd in state_i["track"]["projects"].values()))

# 7k autonomy off：跟进零设备控制引用（can_launch/launch 不得被调）
import pc_autonomy as _PA
_saved = (_PA.can_launch, _PA.launch)
def _no_ctl(*a, **k):
    raise AssertionError("autonomy off 下设备控制被调用")
_PA.can_launch = _no_ctl
_PA.launch = _no_ctl
try:
    _A._api_deep_read = lambda url: {"ok": True, "source": url,
                                     "text": "考纲正文足够长的一段话，用于离线验证跟进消化与证据留存机制。"}
    state_k = {"track": {"projects": {"N2考试": {"last_ts": time.time() - 3600, "items": [
        {"title": "N2考纲更新", "url": "https://s/k", "src": "hn",
         "ts": time.time(), "tries": 0, "status": "待深读", "excerpt": ""}]}}}}
    r_k = _P.track_beat(ctx7, state_k)          # ctx7.pc_autonomy.level=off
    ok_off = r_k["done"]
finally:
    _PA.can_launch, _PA.launch = _saved
check("7k autonomy=off 下照常消化存量且零设备控制", ok_off)

# ── 8. 项目识别增强（2026-11-11）：精确→(别名无数据不实现)→明确关联→放弃 ──
from graph_model import Edge
kg8 = KnowledgeGraph()
kg8.add_node(Node("杀戮尖塔", extra_attrs={"interest": {"level": 0.9}}))
kg8.nodes["杀戮尖塔"].activation = 0.6
kg8.add_node(Node("N2考试", extra_attrs={"interest": {"level": 0.8}}))
kg8.nodes["N2考试"].activation = 0.9          # 强于杀戮尖塔（竞争用例）
kg8.add_node(Node("特斯拉", extra_attrs={"interest": {"level": 0.3}}))
kg8.add_node(Node("STS2", graph_space="semantic"))
kg8.add_edge(Edge("STS2", "杀戮尖塔", "涉及", weight=0.6))       # 内容级→桥
kg8.add_node(Node("特斯拉 Roadster", graph_space="semantic"))
kg8.add_edge(Edge("特斯拉 Roadster", "特斯拉", "属于", weight=0.55))  # 身份级→桥
kg8.add_node(Node("概念甲", graph_space="semantic"))
kg8.add_edge(Edge("概念甲", "杀戮尖塔", "喜欢", weight=0.9))     # 态度级→不桥
kg8.add_node(Node("概念乙", graph_space="semantic"))
kg8.add_edge(Edge("概念乙", "杀戮尖塔", "涉及", weight=0.1))     # 弱权重→不桥
ctx8 = {"config": {"living_loop_daily_web_budget": 400,
                   "pc_autonomy": {"level": "off"}},
        "kg": kg8, "curiosity": None, "engine": None}
anchors8 = _P._interest_anchors(ctx8)
rel8 = _P._relation_index(ctx8, anchors8)
check("8-0 关联索引只收白名单+权重门槛",
      "STS2" in rel8 and "特斯拉 Roadster" in rel8
      and "概念甲" not in rel8 and "概念乙" not in rel8)

st8 = {}
_P.track_record(ctx8, st8, [
    {"title": "杀戮尖塔2 补丁 0.115 上线", "url": "https://s/a", "src": "steam"}])
check("8a 层1 精确命中（原有能力不回归）",
      "杀戮尖塔" in st8["track"]["projects"])
_P.track_record(ctx8, st8, [
    {"title": "STS2 新赛季天梯开启", "url": "https://s/b", "src": "hn"}])
check("8b 层3 关联归属：STS2→杀戮尖塔（词面不含锚点名）",
      "杀戮尖塔" in st8["track"]["projects"]
      and any("STS2" in x["title"]
              for x in st8["track"]["projects"]["杀戮尖塔"]["items"]))
_P.track_record(ctx8, st8, [
    {"title": "特斯拉 Roadster 新款曝光", "url": "https://s/c", "src": "hn"}])
check("8c 层3 空格变体经'属于'桥归属特斯拉",
      "特斯拉" in st8["track"]["projects"])
before = sum(len(pd["items"]) for pd in st8["track"]["projects"].values())
_P.track_record(ctx8, st8, [
    {"title": "概念甲 相关报道汇总", "url": "https://s/d", "src": "hn"},
    {"title": "概念乙 功能调整", "url": "https://s/e", "src": "hn"}])
after = sum(len(pd["items"]) for pd in st8["track"]["projects"].values())
check("8d/8e 态度边与弱权重边不桥接（零误归属）", before == after)
_P.track_record(ctx8, st8, [
    {"title": "STS2 与 N2考试 联动活动公布", "url": "https://s/f", "src": "hn"}])
n2_items = [x for x in st8["track"]["projects"].get("N2考试", {}).get("items", [])
            if "联动" in x["title"]]
sla_items = [x for x in st8["track"]["projects"].get("杀戮尖塔", {}).get("items", [])
             if "联动" in x["title"]]
check("8f 多候选竞争：单一条目单一归属（最强锚点胜出）",
      len(n2_items) == 1 and len(sla_items) == 0)   # N2 0.8×0.9 > 杀戮 0.9×0.6
before_f = sum(len(pd["items"]) for pd in st8["track"]["projects"].values())
_P.track_record(ctx8, st8, [
    {"title": "完全无关的火星探测器发射", "url": "https://s/g", "src": "hn"}])
check("8g 无法判断→保持未归属",
      sum(len(pd["items"]) for pd in st8["track"]["projects"].values())
      == before_f)

# ── 9. 跨周期端到端模拟（2026-11-11 持续关注全链路）─────────
# 同一项目 4 个周期：首报→同义重复→补充→长期后新事件。
# 验证：持续跟进、重复抑制、价值分级、证据 URL 进节点、兴趣联动、
# 以及"体验节点真的能被表达资格闸认作证据"（链路级）。
from curiosity_engine import note_interest as _real_ni
kg9 = KnowledgeGraph()
kg9.add_node(Node("杀戮尖塔", extra_attrs={"interest": {"level": 0.9}}))
kg9.nodes["杀戮尖塔"].activation = 0.6
kg9.add_node(Node("STS2", graph_space="semantic"))
kg9.add_edge(Edge("STS2", "杀戮尖塔", "涉及", weight=0.6))
ctx9 = {"config": {"living_loop_daily_web_budget": 400,
                   "pc_autonomy": {"level": "off"}},
        "kg": kg9, "curiosity": None, "engine": None}
_ni_calls = []
import curiosity_engine as _CE
_CE.note_interest = lambda kg, t, ev, cfg=None, mult=None: (
    _ni_calls.append((t, ev)) or {})
_X1 = "0.116 版本说明：新增遗物「沙漏」，防御牌体系整体加强，商店概率调整。"
_A._api_deep_read = lambda url: {"ok": True, "source": url, "text": _X1}
_fake_note = _A._note_experience
_A._note_experience = lambda ctx, text, kind, value="low", concept="", **kw: (
    _notes.append((kind, text, value, concept, kw)) or "N9_%d" % len(_notes))

# 周期1：首报（经层三桥：标题不含锚点字面）
st9 = {}
_P.track_record(ctx9, st9, [
    {"title": "STS2 补丁 0.116 发布", "url": "https://s/v116", "src": "steam"}])
_A._save_state(st9)
r91 = _P.track_beat(ctx9, st9)
it91 = st9["track"]["projects"]["杀戮尖塔"]["items"][0]
check("9a 周期1 首报：new+medium+体验带 URL 证据",
      r91["done"] and it91["class"] == "new"
      and _notes[-1][2] == "medium" and _notes[-1][0] == "activity_track"
      and _notes[-1][4].get("source_refs") == ["https://s/v116"])
check("9b 周期1 兴趣联动：跟进=探索行动(searched)",
      ("杀戮尖塔", "searched") in _ni_calls)

# 周期2：同义重复报道（换标题同内容）→ 登记口止住
_P.track_record(ctx9, st9, [
    {"title": "STS2 0.116 版本发布 新遗物沙漏上线", "url": "https://s/v116b",
     "src": "hn"}])
check("9c 周期2 同义重复不入队（repeat_count 记账）",
      all("v116b" not in str(x.get("url"))
          for pd in st9["track"]["projects"].values()
          for x in pd["items"])
      and st9["track"]["projects"]["杀戮尖塔"].get("repeat_count") == 1)

# 周期3：补充报道（部分重叠）→ extension/low
_X2 = "0.116 补丁后续：官方确认沙漏遗物将在下个赛季调整强度。"
_A._api_deep_read = lambda url: {"ok": True, "source": url, "text": _X2}
_P.track_record(ctx9, st9, [
    {"title": "STS2 官方回应沙漏强度争议", "url": "https://s/v116c",
     "src": "hn"}])
_A._save_state(st9)
_P.track_beat(ctx9, st9)
it93 = [x for pd in st9["track"]["projects"].values() for x in pd["items"]
        if "回应" in x["title"]][0]
check("9d 周期3 补充：extension+low（普通更新不抬权重）",
      it93["class"] == "extension" and _notes[-1][2] == "low")

# 周期4：长期(>24h)后的新变化 → new+medium
st9["track"]["projects"]["杀戮尖塔"]["last_progress_ts"] = time.time() - 25 * 3600
_X3 = "开发商公布 0.117 路线图：多人合作模式进入内部测试阶段。"
_A._api_deep_read = lambda url: {"ok": True, "source": url, "text": _X3}
_P.track_record(ctx9, st9, [
    {"title": "STS2 路线图公布 多人模式开测", "url": "https://s/v117",
     "src": "steam"}])
_A._save_state(st9)
_P.track_beat(ctx9, st9)
check("9e 周期4 长期后新变化：new+medium（重要进展认知权重上调）",
      _notes[-1][2] == "medium"
      and _notes[-1][4].get("source_refs") == ["https://s/v117"])

_CE.note_interest = _real_ni   # 反向审查补：全局 patch 恢复
# 链路级：真实 _note_experience 产出的节点，资格闸认不认？
_A._note_experience = _REAL_NOTE   # 整合修复（2026-11-11）：原引用 _fake_note 是早期 patch 的 lambda（调用返回 None→9f/9g 必挂），真函数在 88 行保存
class _Eng:
    def mark_active(self, *a, **k): pass
kg9.add_node(Node("用户"))
nid9 = _REAL_NOTE(
    {"kg": kg9, "engine": _Eng(), "save_fn": lambda: None},
    "跟进补读：「杀戮尖塔」0.117 路线图：多人合作模式进入内部测试。",
    "activity_track", value="medium", concept="杀戮尖塔",
    source_refs=["https://s/v117"])
nd9 = kg9.nodes.get(nid9)
check("9f 体验节点=episodic 空间（资格闸 episodic 证据可识别）",
      nd9 is not None and nd9.graph_space == "episodic"
      and nd9.extra_attrs.get("urls") == ["https://s/v117"])
import continuous_cognition as _CC
_cc9 = _CC.ContinuousCognition.__new__(_CC.ContinuousCognition)
_cc9.kg = kg9
ev9 = _cc9._basis_evidence([nid9])
check("9g 表达资格闸把跟进体验认作 episodic 证据（链路通）",
      ev9.get("episodic") is True)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} "
      f"({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
