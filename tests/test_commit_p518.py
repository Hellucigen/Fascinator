# test_commit_p518.py — P5.18 时间窗判据：旧记录不能替"刚才"作保
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p518.py
import os
import sys
import time as _t
import types
import tempfile

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

import continuous_cognition as CC
from continuous_cognition import _grounding_sentence_hit as gsh, _line_is_today

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:150]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


_today_md = _t.strftime("%m-%d")
# 旧记录（10-17，距今约三周）与今天的同类记录
OLD = ["- 10-17 13:00 我执行 sts2_run：杀戮尖塔 输，卡在第17层"]
FRESH = ["- %s 13:00 我执行 sts2_run：杀戮尖塔 输，卡在第17层" % _today_md]
MIX = FRESH + OLD
THR, MING = 0.30, 3

# ── 判据单元（真实故障样本：2026-11-04 20:43 主动话语）──
S2043 = "刚才在复盘那局杀戮尖塔，卡在第17层，连着试了三把，每次都是最后一秒翻车"
check("T1 刚才+仅旧记录→判时间错位（experience_time_shift）",
      gsh(S2043, OLD, [], THR, MING) == "experience_time_shift",
      repr(gsh(S2043, OLD, [], THR, MING)))
check("T2 刚才+今天有记录→放行（不误伤真回忆）",
      gsh(S2043, FRESH, [], THR, MING) == "",
      repr(gsh(S2043, FRESH, [], THR, MING)))
check("T2b 混合账本：今天有即可（_line_is_today 过滤生效）",
      gsh(S2043, MIX, [], THR, MING) == "")
S_PAST = "上次玩了杀戮尖塔，打到第17层就卡住了"
check("T3 过去时（无近时态标记）+旧记录→放行（诚实过去不受抑制）",
      gsh(S_PAST, OLD, [], THR, MING) == "",
      repr(gsh(S_PAST, OLD, [], THR, MING)))
check("T4 今天玩了X（今天没玩）+仅旧记录→时间错位（被动B类同闸）",
      gsh("今天打了杀戮尖塔三局，卡在第17层", OLD, [], THR, MING)
      == "experience_time_shift")
# T4b 断言更新（P5.21 E3 设计升级 2026-11-06）：泛化无量化的"今天玩了X"
# 原为 P5.13 具体化门槛放行——E3 闸的正当覆盖范围（近时锚操作声称须
# 当日台账），属行为升级而非弱化；同批红队样本 M1-13 锁定。
check("T4b(更新) 泛化无量化声明（'今天玩了杀戮尖塔'）→E3 近时锚拦截",
      gsh("今天玩了杀戮尖塔", OLD, [], THR, MING) == "operation_unrecorded",
      repr(gsh("今天玩了杀戮尖塔", OLD, [], THR, MING)))
check("T5 诚实更正'今天没玩杀戮尖塔'有旧记录→不算矛盾（负向同窗核验）",
      gsh("我今天没玩杀戮尖塔", OLD, [], THR, MING) == "",
      repr(gsh("我今天没玩杀戮尖塔", OLD, [], THR, MING)))
check("T6 无时间词'没玩过杀戮尖塔'有旧记录→仍判矛盾（原行为不回退）",
      gsh("我没玩过杀戮尖塔", OLD, [], THR, MING)
      == "experience_denied_but_recorded")
check("T7 刚才+空账本→原样 unrecorded（无旧证据不冒充时间错位）",
      gsh(S2043, [], [], THR, MING) == "",
      repr(gsh(S2043, [], [], THR, MING)))
check("T8 latin 动作名时间错位可判（刚才跑了sts2_run）",
      gsh("我刚才跑了 sts2_run 那把", OLD, [], THR, MING)
      == "experience_time_shift")
check("T9 _line_is_today：旧行 False 今日行 True 无日期行 True",
      _line_is_today(OLD[0]) is False and _line_is_today(FRESH[0]) is True
      and _line_is_today("我执行了某事 无日期") is True)

# ── 被动 strip 集成（同一判据，逐句剔除）──
from graph_model import KnowledgeGraph, Node


def _mk_cc(life_events=None):
    kg = KnowledgeGraph()
    kg.save = lambda *a, **k: None
    kg.add_node(Node(id="Self", weight=1.0, label="self",
                     graph_space="self", extra_attrs={}))
    cc = types.SimpleNamespace(kg=kg, _emb_mgr=None, timeline=None,
                               chat_log=None, config={}, cfg={})
    cc._life_events = lambda *a, **k: list(life_events or [])
    for fn in ("_action_truth_lines", "_user_truth_lines",
               "strip_ungrounded_sentences", "derive_self_facts"):
        setattr(cc, fn, types.MethodType(
            getattr(CC.ContinuousCognition, fn), cc))
    return cc


cc = _mk_cc(life_events=[ln.lstrip("- ") for ln in OLD])
txt = "嗯，我在的呀，你先忙完这一阵再说。刚才在复盘那局杀戮尖塔，连着试了三把。"
out = cc.strip_ungrounded_sentences(txt)
check("S1 被动strip：编造句剔除、陪伴句保留",
      "复盘" not in out and "我在的呀" in out, out)
short = "我在的。刚才在复盘杀戮尖塔，连着试了三把。"
check("S1b 剔完只剩残句(<8字)→原样返回（答复优先护栏）",
      cc.strip_ungrounded_sentences(short) == short)
cc2 = _mk_cc(life_events=[ln.lstrip("- ") for ln in FRESH])
out2 = cc2.strip_ungrounded_sentences(txt)
check("S2 被动strip：今天真做过→整条保留", "复盘" in out2, out2)

# ── 源头：derive 旧记录标注 ──
_cc3 = _mk_cc(life_events=[ln.lstrip("- ") for ln in OLD])
# derive 需要 emb=None → 图扫描回退；仅验证经历段文本带"更早"标注
facts = _cc3.derive_self_facts("杀戮尖塔 复盘 第17层")
exp = [f for f in facts if f["category"] == "experience"
       and f["status"] == "known_true"]
check("D1 无时间词问句+旧记录→known_true 文本带'更早…不是今天/刚才'标注",
      any("更早" in f["text"] and "不是今天" in f["text"] for f in exp),
      str([f["text"][:60] for f in exp]))
_cc4 = _mk_cc(life_events=[ln.lstrip("- ") for ln in FRESH])
facts4 = _cc4.derive_self_facts("杀戮尖塔 复盘 第17层")
exp4 = [f for f in facts4 if f["category"] == "experience"
        and f["status"] == "known_true"]
check("D2 今天的记录→不加标注（不误伤）",
      exp4 and all("更早" not in f["text"] for f in exp4),
      str([f["text"][:60] for f in exp4]))
facts5 = _cc3.derive_self_facts("你刚才在干嘛")
check("D3 '刚才'问句按当日过滤：仅旧记录→不产 known_true 刚才经历",
      not any(f["category"] == "experience" and f["status"] == "known_true"
              for f in facts5),
      str([(f["status"], f["text"][:40]) for f in facts5]))

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
