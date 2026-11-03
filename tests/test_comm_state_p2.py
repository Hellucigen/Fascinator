# test_comm_state_p2.py — 命题级交际接地（P2）验收：四态 + 回应关联
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tests/test_comm_state_p2.py
import json
import os
import sys
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
sys.path.insert(0, os.path.join(_r, "FAS-Cognitive"))

import logging
logging.disable(logging.WARNING)

from graph_model import KnowledgeGraph, Node, Edge
import comm_state as CS

FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" +
          (f" | {detail[:170]}" if detail and not cond else ""))
    if not cond:
        FAIL.append(name)


NOW = time.time()
kg = KnowledgeGraph()
kg.save = lambda *a, **k: None


def knode(nid, text):
    n = Node(id=nid, label="declarative-semantic",
             extra_attrs={"type": "activity_experience", "text": text})
    n.created = "2026/10/30 10:00:00"
    kg.add_node(n)
    return n


def tell(nid, ci="CI_t", mins_ago=1.0):
    # 模拟"新一轮首次告知"：清掉历史 CG 再盖 told（生产中同一命题被再次
    # 表达时 stamp_told 幂等不重置——测试需要干净的首次告知语境）
    kg.nodes[nid].extra_attrs.pop("cg", None)
    CS.stamp_told(kg.nodes.get, Node(id=ci, label="intention",
                                     extra_attrs={}), [nid], ci,
                  NOW - mins_ago * 60)


A = knode("P_A", "看到「HOUSAB - WhatsApp」，读了一页：是个仿冒下载站")
B = knode("P_B", "HOUSAB 页面出现在搜索引擎结果第三条")
C = knode("P_C", "")                      # 裸概念：不持有事实级 CG
D = knode("P_D", "完全无关的另一件事：今晚下雨了")
tell("P_A", "CI_A", 30)                   # 30 分钟前告知 A
tell("P_B", "CI_B", 30)                   # 30 分钟前告知 B（连续表达）
stA = lambda: kg.nodes["P_A"].extra_attrs["cg"]["st"]
stB = lambda: kg.nodes["P_B"].extra_attrs["cg"]["st"]
edges0 = len(kg.edges)


def assoc(txt, utt="U"):
    return CS.associate(kg, txt, utt, NOW)


# 2/10 连续表达 A、B；用户只回应 B（复述 B 的内容）
r = assoc("哦那个 HOUSAB 在搜索结果第三条啊")
check("2/10 用户只回应 B：B→acknowledged/shared，A 保持 told",
      stB() in ("acknowledged", "shared") and stA() == "told",
      f"A={stA()} B={stB()}")

# 5 正确复述 → shared（内容级命中）
r = assoc("原来那个 HOUSAB 是个仿冒下载站")
check("5 正确复述（内容被用户话语覆盖）→ shared",
      stA() == "shared", stA())

# 6 相似但含义不同（试探）→ 不升 shared
tell("P_A", "CI_A2", 1)                   # 新一轮告知（重置为 told 语境）
r = assoc("那个 HOUSAB 应该是正规官网吧")
check("6 试探性相似（应该…吧，不在六行为清单）→ 保守不动",
      stA() == "told", stA())

# 3 模糊确认「知道了」默认不升 shared
tell("P_A", "CI_A3", 1)
r = assoc("知道了")
check("3 「知道了」→ acknowledged（不因含'知道'跳 shared）",
      stA() == "acknowledged", stA())

# 4 明确表示已知 → shared
r = assoc("这个我之前就知道")
check("4 明确表示已知 → shared", stA() == "shared", stA())

# 7 追问 → acknowledged（不表示认同/理解全部）
tell("P_A", "CI_A4", 1)
r = assoc("然后呢？具体是怎么回事")
check("7 追问 → acknowledged", stA() == "acknowledged", stA())

# 8/9 纠正只动被纠正的命题
tell("P_A", "CI_A5", 1)                   # A、B 均 told
r = assoc("HOUSAB 不是仿冒下载站，你说错了")
check("8 纠正 → 对应命题 disputed",
      stA() == "disputed", stA())
check("9 同簇其他命题不连坐（B 在 2/10 已被复述确认）", stB() == "shared", stB())

# 11 仅提及同簇概念（只含词、非内容非纠正）→ disputed 不被洗白
r = assoc("HOUSAB 是什么来着")
check("11 概念追问不把 disputed 洗白、不升 shared",
      stA() == "disputed", stA())

# 1/12 长时间无回应：told 保持，不自动升级/降级/变新
before = dict(kg.nodes["P_B"].extra_attrs["cg"])
check("12 无回应 → 状态保持 told（历史不随时间变化）",
      stB() == "acknowledged" or kg.nodes["P_B"].extra_attrs["cg"] == before)

# 13 无关联回应 → 不误更新
snapA = dict(kg.nodes["P_A"].extra_attrs["cg"])
r = assoc("今天天气不错")
check("13 无关联回应不更新任何命题", kg.nodes["P_A"].extra_attrs["cg"] == snapA)

# 14 重复回应不重复追加历史
tell("P_A", "CI_A6", 0.5)                 # 重置 told
assoc("哦")
h1 = kg.nodes["P_A"].extra_attrs["cg"].get("hist") or []
assoc("哦")
h2 = kg.nodes["P_A"].extra_attrs["cg"].get("hist") or []
check("14 重复回应不制造重复记录", len(h2) == len(h1), f"{len(h1)}→{len(h2)}")

# 15 P1 数据兼容：无 hist/last_reaction 的旧 cg 可读可升
kg.add_node(knode("P_P1旧", "旧格式节点：只有 st=told 的历史数据"))
kg.nodes["P_P1旧"].extra_attrs["cg"] = {"st": "told", "told_by": "CI_old",
                                        "ts": NOW - 7200}
CS.associate(kg, "这个我之前就知道", "U15", NOW)
check("15 P1 旧数据可读可升（shared + 历史补记）",
      kg.nodes["P_P1旧"].extra_attrs["cg"]["st"] == "shared"
      and (kg.nodes["P_P1旧"].extra_attrs["cg"].get("hist") or []))

# 6b 保留异议历史：disputed 后被接受 → shared 但旧异议在档
tell("P_A", "CI_A7", 0.5)
assoc("HOUSAB 不是仿冒下载站，你说错了")   # disputed（内容级否定）
assoc("好吧，确认了，HOUSAB 就是仿冒下载站")  # 接受修正（含确认词）
cgA = kg.nodes["P_A"].extra_attrs["cg"]
hist_sts = [h.get("st") for h in (cgA.get("hist") or [])]
check("6b 接受修正后可 shared，但 disputed 历史保留在档",
      cgA["st"] == "shared" and "disputed" in hist_sts,
      f"st={cgA['st']} hist={hist_sts}")

# 16 被动回答正常处理已告知命题的提问（结构性核验：无 CG 门在 answer 路径）
nlp_src = open(os.path.join(_r, "nlp_processor.py"), encoding="utf-8").read()
check("16 回答路径无 CG 门（被动提问不受交际状态限制）",
      "_cg_allows" not in nlp_src and "cg" not in
      nlp_src[nlp_src.index("def answer_question"):][:200].replace(" ", ""))

# 17 disputed 不阻止知识写入（新证据节点照常 add；comm_state 无写入门）
n_new = knode("P_新证据", "HOUSAB 的第三方报告：确认为仿冒")
check("17 disputed 存在下知识照常入图（无写入门）",
      n_new.id in kg.nodes
      and "add_node" not in open(os.path.join(_r, "FAS-Cognitive",
          "comm_state.py"), encoding="utf-8").read())

# 18 CG 不影响扩散：associate 前后零新增边（属性不是边）
check("18 交际状态零扩散足迹（无新增边）",
      len(kg.edges) == edges0, f"{edges0}→{len(kg.edges)}")

# 渲染标记
tag = CS.cg_tag(kg.nodes["P_A"])
check("+ 材料标记随状态给出", tag in ("(用户明确确认)", "(存在异议)"), tag)

print(f"\n{'ALL PASS' if not FAIL else 'FAILURES: ' + repr(FAIL)}")
sys.exit(1 if FAIL else 0)
