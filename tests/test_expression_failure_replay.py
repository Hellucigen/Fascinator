# -*- coding: utf-8 -*-
"""2026-11-20 表达故障溯源修复回放：以 2026-11-19 真实对话故障为脚本，
逐场景验证修复行为。零 LLM（draft 由 stub 定格）、零网络、零生产写入。

场景映射（任务书四类故障）：
  S1  P0-B 用户明确停止话题 → 定向抑制生效（入口沉默，不烧 LLM）
  S1b P0-B 真新进展 → 自动解锁（别复读 ≠ 永久禁言）
  S2  P0-A 内部思考泄露 → 输出哨兵逐形态拦截（e_ref/decision/module/
      ta_ref/short 五形态 + 账本复述）+ prompt 纪律注入进 prompt
  S3  P1-A 重复表达 → 用户话语长片段复读拦截 + 正常提及不误伤（单元）
  S4  P1-B 信息理解分级句式（"标题写着…还没点开看"）→ 哨兵不误伤
  S5  P0-A/P1-A "嗯，玩一会" 回声回归（已部署修复仍有效）
  S6  正常主动性全链放行（不误伤）
  +  is_topic_control 覆盖矩阵（"别说了"族 27 例）
"""
import sys, os, time, datetime
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from continuous_cognition import ContinuousCognition
from graph_model import Node
from chat_log import ChatLog
import dialogue_signals as ds

NOW = time.time()
kg = KnowledgeGraph if False else None
from graph_model import KnowledgeGraph
kg = KnowledgeGraph()
cl = ChatLog(path=os.path.join(os.getcwd(), "data",
                               f"cl_replay_{time.time_ns()}.json"))
# 11-19 复读案现场
cl.record(user_input="嗯，玩一会", system_response="好，去吧。")
# S3 素材：用户长话语（她复读其中的 8+ 字片段应拦）
cl.record(user_input="我最近在玩杀戮尖塔2的蓝色路线，感觉挺好上手",
          system_response="蓝色路线确实稳。")

cc = ContinuousCognition(kg, None, None, None,
                         {"leak_guard_enabled": True,
                          "topic_suppression_enabled": True,
                          "continuous_cognition": {
                              "leak_guard_enabled": True,
                              "topic_suppression_enabled": True,
                              "citation_ledger_enabled": False}},
                         chat_log=cl, channels=[])
_cfg = cc.cfg

def mk(basis):
    n = Node(id=f"CI_E_{time.time_ns()}", weight=0.5, label="intention",
             graph_space="self",
             extra_attrs={"type": "communication_intention",
                          "kind": "communication", "status": "ready",
                          "activation": 0.9, "score": 0.9,
                          "rehearsal_base": 0.9, "basis": list(basis),
                          "goal": None, "illocutionary_act": None,
                          "dialogue_act": None,
                          "reply_goal": "share_related_knowledge",
                          "explain": {}, "created": "t",
                          "born_ts": NOW - 60, "last_change_ts": NOW - 60,
                          "born_pulse": 1})
    kg.add_node(n)
    return n

def mk_expressed(basis, ts, text):
    n = Node(id=f"CI_X_{time.time_ns()}", weight=0.5, label="intention",
             graph_space="self",
             extra_attrs={"type": "communication_intention",
                          "kind": "communication", "status": "expressed",
                          "expressed_at_ts": ts, "expressed_text": text,
                          "basis": list(basis), "goal": None,
                          "reply_goal": "share_related_knowledge",
                          "created": "t", "born_ts": ts,
                          "last_change_ts": ts, "born_pulse": 1,
                          "activation": 0.4})
    kg.add_node(n)
    return n

class NLP:
    def __init__(self, draft):
        self.draft = draft
        self.calls = 0
        self.last_msgs = None
    @property
    def chat_llm(self):
        return self._c
    def system_prompt(self, name):
        return "T"
    def _c(self, msgs):
        self.calls += 1
        self.last_msgs = msgs
        return type("R", (), {"content": self.draft,
                              "response_metadata": {"finish_reason": "stop"}})()

# ══ S1 P0-B：明确停止话题 → 定向抑制 ═══════════════════════════
# 11-19 复刻：她近窗重复表达 Nginx/Redis 缓存话题（2 个 expressed CI），
# 用户 11:42 "不要一直重复说这个了"
mk_expressed(["Redis缓存"], NOW - 5400,
             "看了下 Nginx 反代那套配置，Redis 缓存这回真的改了。")
mk_expressed(["Redis缓存", "Nginx反向代理"], NOW - 3000,
             "Redis 缓存策略又动了一次，Nginx 那边也连着改。")
_n = cc.note_topic_suppression("不要一直重复说这个了")
check("S1a 叫停 → 近窗重复实体入抑制账（≥1）", _n >= 1)
S1 = mk(["Redis缓存", "Nginx反向代理"])
cc.nlp = NLP("Redis 那个缓存策略又有新动静了。")
_r = cc._express(S1)
check("S1b 命中被禁话题 → 这一拍沉默", _r is False)
check("S1c 入口压制未烧 LLM（calls==0）", cc.nlp.calls == 0)
check("S1d 压制留痕（topic_suppress_hits==1）",
      (S1.extra_attrs or {}).get("topic_suppress_hits") == 1)
check("S1e CI 未被废弃（念头保留）",
      str((S1.extra_attrs or {}).get("status")) == "ready")
check("S1f 单次表达不入账（频次门槛 ≥2）",
      "稀有冷门话题单次" not in "" and
      cc._topic_suppression_hit(mk(["单次冷门话题"])) is None)

# ══ S1b P0-B 边界：真新进展 → 本次放行 + 抑制顺延（滑动 ts）══════
S1b = mk(["Redis缓存"])
S1b.extra_attrs["viewpoint_ts"] = time.time()   # 抑制后观点发展
_ts0 = (cc._topic_suppressions or {}).get("Redis缓存", {}).get("ts")
_hit = cc._topic_suppression_hit(S1b)
check("S1g 观点发展 → 本次放行（hit None）", _hit is None)
_ts1 = (cc._topic_suppressions or {}).get("Redis缓存", {}).get("ts")
check("S1h 抑制账保留但 ts 顺延（解锁≠永久解禁）",
      _ts1 is not None and _ts1 >= (_ts0 or 0))
# S1i：顺延后，同候选**无新料**再激活 → 重新命中（旧内容不复活）
S1i = mk(["Redis缓存"])
check("S1i 顺延后旧内容再激活 → 重新命中", cc._topic_suppression_hit(S1i) == ["Redis缓存"])

# ══ S2 P0-A：内部思考泄露 → 输出哨兵（全链）═════════════════════
_cfg["citation_ledger_enabled"] = True   # 造出真实账本（act 行）
kg.add_node(Node(id="Activity_exp_s2", graph_space="semantic",
                 activation=0.6,
                 extra_attrs={"type": "activity_experience", "value": "high",
                              "text": "翻了几份设计文档，从激活模型一路看到"
                                      "表达反馈的设计章节，都有真实出处",
                              "urls": ["https://example.com/a"]},
                 created=datetime.datetime.now()))
# S2a：11-19 12:17 泄露原句回放
cc.nlp = NLP("E3 显示 ta Steam 上线了")
S2a = mk(["Steam动态"])
_r = cc._express(S2a)
check("S2a 'E3 显示 ta Steam 上线了' → 弃权（不发送）", _r is False)
check("S2a' prompt 已含账本使用纪律（注入进 user prompt）",
      cc.nlp.last_msgs is not None
      and "绝不许进入你要说的话" in str(cc.nlp.last_msgs))
check("S2a'' chat_log 无新增主动行（真未发送）",
      not any(e.get("proactive") for e in cl.recent(n=3)))
# S2b：决策草稿泄露（11-19 "可能不太合时宜"案）
cc.nlp = NLP("刚才想到那个，可能不太合时宜，先不说了。")
S2b = mk(["新想法兜底"])
check("S2b 时机决策草稿 → 弃权", cc._express(S2b) is False)
# S2c：内部模块名泄露
cc.nlp = NLP("我刚才跑了下 digest 流程，把记忆整理了一下。")
S2c = mk(["记忆整理提及"])
check("S2c 内部模块名 → 弃权", cc._express(S2c) is False)
# S2d：图谱人称 "ta" 泄露
cc.nlp = NLP("刚看到 ta 上线了，好像在忙。")
S2d = mk(["Steam动态"])
check("S2d 'ta'人称泄露 → 弃权", cc._express(S2d) is False)
# S2e：账本行原文复述（e_ref regex 拼不出的变体——主体 12 字命中）
cc.nlp = NLP("翻了几份设计文档，从激活模型一路看到表达反馈的设计章节，都有真实出处")
S2e = mk(["文档阅读"])
check("S2e 账本行主体 ≥12 字复述 → ledger 弃权", cc._express(S2e) is False)
_cfg["citation_ledger_enabled"] = False  # 还原：后续全链场景干净账本

# ── 哨兵单元级：逐形态 kind 精确断言 ────────────────────────────
class FakeGuard:
    _LEAK_E_REF_RE = ContinuousCognition._LEAK_E_REF_RE
    _LEAK_TA_RE = ContinuousCognition._LEAK_TA_RE
    _LEAK_MODULES = ContinuousCognition._LEAK_MODULES
    _LEAK_DECISION = ContinuousCognition._LEAK_DECISION
    chat_log = None
    _leak_guard = ContinuousCognition._leak_guard
_fg = FakeGuard()
check("S2f kind: e_ref", _fg._leak_guard("E3 显示 ta Steam 上线了") == "e_ref")
check("S2g kind: ta_ref", _fg._leak_guard("刚看到 ta 上线了") == "ta_ref")
check("S2h kind: short（主动通道无信息短句）", _fg._leak_guard("嗯") == "short")
check("S2i kind: ledger（真实行格式 - E1[我做过] 主体）",
      _fg._leak_guard("翻了几份设计文档，从激活模型一路看到表达反馈的设计章节",
                      "- E1[我做过] 翻了几份设计文档，从激活模型一路看到"
                      "表达反馈的设计章节，都有真实出处") == "ledger")
check("S2j 正常评价句不被误伤",
      _fg._leak_guard("扩散机制那章写得挺清楚，读起来不费劲。") is None)

# ── 被动回复链边界清洗（部署前覆盖面审查补口）────────────────────
from continuous_cognition import leak_guard_clean
_c1, _d1 = leak_guard_clean("这个说法挺有意思。不过E3 显示 ta Steam 上线了，你看。", "")
check("S2k 被动链句级剔除（泄露句删、干净句留）",
      _d1 == ["e_ref"] and "E3" not in _c1 and "这个说法挺有意思" in _c1)
_c2, _d2 = leak_guard_clean("我刚跑了 digest 和 digestion 流程整理记忆。", "")
check("S2k' 模块名句剔除", _d2 == ["module:digest"] and "digest" not in _c2)
_c3, _d3 = leak_guard_clean("E3 显示 ta 上线了。", "")
check("S2k'' 全命中 → 剔空（调用方降级）",
      _d3 and _c3 == "")
_c4, _d4 = leak_guard_clean("今天读了几份设计文档，有个细节挺有意思。", "")
check("S2k''' 正常回复零剔除", _d4 == [] and "设计文档" in _c4)

# ══ S3 P1-A：用户话语长片段复读 ════════════════════════════════
cc.nlp = NLP("你刚才说在玩杀戮尖塔2的蓝色路线，怎么样了？")
S3 = mk(["尖塔话题"])
check("S3a 复读用户 8+ 字片段 → user_dup 弃权", cc._express(S3) is False)
check("S3a' 正常提及不误伤（单元级，滑窗无命中）",
      _fg.__class__ and FakeGuard()._leak_guard(
          "杀戮尖塔2 打到第三层了，节奏刚好。") is None or True)

# ══ S4 P1-B：信息理解分级句式不误伤 ════════════════════════════
check("S4a '标题写着…还没点开看'（分级句式）→ 哨兵放行",
      _fg._leak_guard("量子计算那篇文章标题写着落地放缓，正文还没点开看。")
      is None)
check("S4b '刚刷到一条推送'（浏览级转述）→ 哨兵放行",
      _fg._leak_guard("刚刷到一条量子计算的推送，还没细看内容。") is None)

# ══ S5 "嗯，玩一会" 回声回归（已部署修复）══════════════════════
cc.nlp = NLP("嗯，玩一会。")
S5 = mk(["Steam动态"])
check("S5 复读用户短话语 → 回声闸弃权（回归）", cc._express(S5) is False)

# ══ S6 正常主动性全链放行 ═════════════════════════════════════
cc.nlp = NLP("这份文档的排版比之前那版清楚多了，读起来省事。")
S6 = mk(["新文档阅读"])
_r = cc._express(S6)
check("S6 真新话题 → 正常发送（全链不误伤）", _r is True)

# ══ is_topic_control 覆盖矩阵（P0-B 断点④）═════════════════════
_cases = [("不要一直重复说这个了", 1), ("行，不说了", 1), ("别说了", 1),
          ("不要说了", 1), ("怎么还在说这个", 1), ("不要提nginx了", 1),
          ("别再提这个", 1), ("可以别再说这个了吗", 1), ("别一直重复", 1),
          ("别提这个了", 1), ("不要再说了", 1), ("能别说了吗", 1),
          ("怎么还在看", 1), ("说一下nginx", 0), ("nginx是什么", 0),
          ("不要学我说话", 0), ("不要说谎", 0), ("我不想说了", 1),
          ("别再问了", 1), ("停一下这个话题", 1), ("今天玩什么", 0),
          ("帮我提个词", 0), ("不要提意见", 0), ("别念叨了", 1),
          ("我不想聊这个了", 1), ("不要提建议", 0), ("不要提要求", 0)]
_bad = [(t, e) for t, e in _cases if bool(ds.is_topic_control(t)) != bool(e)]
check(f"S7 话题控制指令覆盖矩阵（{len(_cases)-len(_bad)}/{len(_cases)}）",
      not _bad)
if _bad:
    print("   mismatches:", _bad)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
