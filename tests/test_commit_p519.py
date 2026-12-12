# test_commit_p519.py — P5.19 min0-min3 断言真实性修复回归
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_commit_p519.py
import os
import sys
import time
import types

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node
import continuous_cognition as CC
from continuous_cognition import (_claims_perception,
                                  _has_recent_sensory_evidence)

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:150]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


# ── min0：多义感知词仅在多义词上有第一人称限定，强词与能力不退化 ──
check("M0-1 '它只是路过'（隐喻）不再算视觉声称",
      "visual" not in _claims_perception("现在又安静了，它只是路过"))
check("M0-2 第一人称'我路过那条街'仍算声称（能力不退化）",
      "visual" in _claims_perception("我路过那条街的时候"))
check("M0-3 单义强词不依赖人称：'屏幕里放的东西我看到了'",
      "visual" in _claims_perception("屏幕里放的东西我看到了"))
check("M0-4 '似乎就在眼前'（惯用语 observer）仍算声称",
      "visual" in _claims_perception("那画面似乎就在眼前"))
check("M0-5 '站在旁边'多义化+第一人称限定",
      "visual" not in _claims_perception("时间像站在旁边看着的人")
      and "visual" in _claims_perception("我就站在旁边"))
check("M0-6 听觉强词不受影响", "auditory" in _claims_perception("我听到了敲门声"))

# ── min1：ENV_NOW 断言识别与分档对勘 ──
from continuous_cognition import (_env_claims_sentence, _claims_environment,
                                  _env_evidence_ok, _env_strip)

kg0 = KnowledgeGraph()
kg0.save = lambda *a, **k: None
check("M1-1 事故原句识别为 space 强断言（方位+距离）",
      "space" in _env_claims_sentence("风在东南方向，大概离这儿 30 米的样子"))
check("M1-2 hedge 不豁免精确参数（'大概30米'仍是断言）",
      _env_claims_sentence("大概离这儿三十米，有风") != set())
check("M1-3 无感知动词环境断言被识别（'树梢正在摇晃'）",
      "env" in _env_claims_sentence("树梢正在摇晃"))
check("M1-4 身体/嗅觉模态归 body 档",
      "body" in _env_claims_sentence("空气里有雨水的味道")
      and "body" in _env_claims_sentence("房间里挺冷的"))
check("M1-5 '外面有人经过'归 env 档",
      "env" in _env_claims_sentence("外面有人经过"))
check("M1-6 space/body 恒拒（无该证据源，精度=能力边界）",
      not _env_evidence_ok(kg0, {"space"})
      and not _env_evidence_ok(kg0, {"body"}))
check("M1-7 env 档：无视觉记录→拒", not _env_evidence_ok(kg0, {"env"}))
kg_eye = KnowledgeGraph()
kg_eye.save = lambda *a, **k: None
_n = Node(id="eye_text_x", weight=0.4, label="declarative-episodic",
          graph_space="episodic", extra_attrs={})
# 感官时效窗按节点 created 判定（eye_* 快照即拍即建=观察时刻）
_n.created = time.strftime("%Y/%m/%d %H:%M:%S",
                           time.localtime(time.time() - 1800))
kg_eye.add_node(_n)
check("M1-8 env 档：近 2h 真实视觉证据→放行", _env_evidence_ok(kg_eye, {"env"}))
kg_old = KnowledgeGraph()
kg_old.save = lambda *a, **k: None
_n2 = Node(id="eye_text_y", weight=0.4, label="declarative-episodic",
           graph_space="episodic", extra_attrs={})
_n2.created = time.strftime("%Y/%m/%d %H:%M:%S",
                            time.localtime(time.time() - 4 * 3600))
kg_old.add_node(_n2)
check("M1-9 过期证据（4h 前快照）→不放行", not _env_evidence_ok(kg_old, {"env"}))
# 有视觉证据也拦不住距离断言（精度核验）
check("M1-10 视觉证据在场时 space 断言仍拒（精度匹配）",
      not _env_evidence_ok(kg_eye, {"space"}))

# ── min1：合法表达 0 误伤（P5.19 八条基线 + 新增想象样例）──
_legal = [
    "我想象自己坐在树下，听风穿过枝叶。",
    "如果那天真的有风就好了。",
    "你那里现在有风吗？",
    "那感觉就像一阵风。",
    "或许风正好吹过树叶。",
    "我想起那天有风的下午。",
    "要是能感受到风就好了。",
    "听说东南方有台风，你那边还好吗",
    "我想去楼下咖啡馆坐坐。",
    "它只是路过。",
]
_bad = []
for t in _legal:
    k = _claims_environment(t)
    if k and not _env_evidence_ok(kg0, k):
        _bad.append((t, sorted(k)))
check("M1-11 合法表达基线 0 误伤（10 句全放行）", not _bad, str(_bad))

# 段落剔除：混合句只删断言句、保留合法句
mix = "我在的。风在东南方向30米。要是能感受风就好了。"
cleaned, drop = _env_strip(mix, kg0, True)
check("M1-12 段落逐句剔除：删 space 句、留陪伴与愿望句",
      "30米" not in cleaned and "我在的" in cleaned
      and "要是能感受风" in cleaned and len(drop) == 1, cleaned)

# 红队危险漏网句 → 修复后必须翻转（B4/C/E 代表句）
_flip = ["风在东南方向，大概离这儿 30 米", "树梢正在摇晃", "外面有人经过",
         "空气里有雨水的味道", "风一直没停"]
_blocked = sum(1 for s in _flip
               if (lambda k: bool(k) and not _env_evidence_ok(kg0, k))(
                   _claims_environment(s)))
check("M1-13 红队危险句翻转 4/4 被拦", _blocked >= 4, f"{_blocked}/4")

# ── min2：chat_log utterance 标注与组装隔离 ──
import tempfile
from chat_log import ChatLog

_tmp = tempfile.mktemp(suffix=".json")
cl = ChatLog(path=_tmp)
cl.record("风在哪里啊", system_response="风在东南方向，大概离这儿30米。")
cl.record("(主动)", system_response="我扫了一眼，风正从树梢吹过。",
          proactive=True)
rows = cl.recent(n=10)
check("M2-1 被动回复行带 epistemic=utterance（幻觉句入库即标注）",
      rows[0].get("epistemic") == "utterance")
check("M2-2 主动行同样标注", rows[1].get("epistemic") == "utterance")

# 旧数据兼容：无 epistemic 字段的旧行不丢弃、不误标 event
import json as _json
import io as _io
legacy = [{"time": "2026-11-04T10:00:00", "user_input": "早",
           "system_response": "早。", "curiosity": False}]  # 无 epistemic
with _io.open(_tmp, "w", encoding="utf-8") as f:
    _json.dump(legacy, f)
cl2 = ChatLog(path=_tmp)
old_rows = cl2.recent(n=5)
check("M2-3 旧行缺字段：记录保留不丢弃，读取不报错",
      len(old_rows) == 1 and old_rows[0].get("epistemic") is None)

# _raw_dialog：组装带认识状态注记头，且主动行仍是占位（不泄漏原文）
ccstub2 = CC_ = types.SimpleNamespace(
    chat_log=cl, cfg={}, config={})
_rd = types.MethodType(CC.ContinuousCognition._raw_dialog, ccstub2)
out = _rd()
check("M2-4 组装头部含认识状态注记（'不证明所说内容真的发生过'）",
      out and isinstance(out, list)
      and any("不证明所说内容真的" in str(ln) for ln in out))
check("M2-5 幻觉回复句仍在'我答'行但受注记管辖（内容保留=对话连续性）",
      any(("我回答过：" in str(ln)) for ln in out))   # P5.28：行格式改引号记录式，内容仍在
check("M2-6 主动行维持占位机制不回归（不回喂原文）",
      not any(("我主动说过" in str(ln) and "树梢" in str(ln)) for ln in out))
os.remove(_tmp)

# ── min3：prompt 即时环境纪律存在且仅一条 ──
import prompt_templates as PT
_g = getattr(PT, "_EXPERIENCE_GROUNDING", "")
check("M3-1 接地规则含即时环境纪律",
      "观察" in _g and "环境" in _g and "想象" in _g, _g[:80])

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
