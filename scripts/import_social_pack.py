# -*- coding: utf-8 -*-
"""把 Social 的"社交知识图谱"导入 FAS 为知识包 social_hellucigen（2026-10-29）。

映射原则（用户确认：不脱敏、客观实体做先验扩充、进对话；内容分情景+语义）：
- 稳定事实（人/群/单聊/兴趣/实体 + 关系边）→ declarative-semantic（语义记忆）。
- 带 [日期] 的证据原话（发生过的事）→ declarative-episodic（情景记忆），挂时间锚。
- 一律 extra_attrs: source=social_import, actor=user, trust=reported（Haru"知道你的社交圈"，
  非她亲历）；对客观公共实体的补充标 source=claude_prior/trust=unverified，绝不编真人关系。
- id 统一前缀 soc_ 以免与 Haru 现有节点撞号（merge 按 id 去重）。
可复现：python scripts/import_social_pack.py [源json路径]
"""
import json
import os
import re
import sys

SRC = sys.argv[1] if len(sys.argv) > 1 else \
    r"E:\Project\Social\_memscan\kg\knowledge_graph.json"
PACK_ID = "social_hellucigen"
# 包目录：相对本脚本的 ../FAS-Cognitive/knowledge_packs/<id>
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK_DIR = os.path.join(ROOT, "FAS-Cognitive", "knowledge_packs", PACK_ID)

# 客观公共实体的先验扩充（简明、可核；不确定的一律不写）。全部标 unverified。
PRIOR = {
    "soc_i_szj": "《三角洲行动》(Delta Force)，腾讯 Team Jade 的免费射击游戏，含『危险行动』撤离摸金与大规模战场两种玩法。",
    "soc_i_tarkov": "《逃离塔科夫》(Escape from Tarkov)，Battlestate Games 的硬核拟真撤离式射击， loot—撤离循环、损伤/弹药细化。",
    "soc_i_tabg": "『TABG』多指《PUBG: Battlegrounds》(PlayerUnknown's Battlegrounds)，KRAFTON 的战术竞技(『吃鸡』)开创作。",
    "soc_i_mc": "《Minecraft》沙盒建造；『机械动力』=Create 模组(齿轮/传送带自动化机械)；『自建服』=私人多人服务器。",
    "soc_i_ark": "《明日方舟》(Arknights)，鹰角网络的塔防+角色养成手游。",
    "soc_i_yinyou": "『舞萌』=maimai DX(街机音乐游戏)，『中二』=CHUNITHM(中二节奏)，均为世华/SEGA 系街机音游。",
    "soc_i_sts2": "《杀戮尖塔2》(Slay the Spire 2)，Mega Crit 的 Roguelike 卡牌构筑(DBG)续作。",
    "soc_e_steam": "Steam 家庭库(Steam Families, 2024 取代旧家庭共享)：多人共享游戏库、同游戏有并发共享锁、跨区受限。",
    "soc_e_tools": "『梯子』=翻墙代理；opencode=开源终端 AI 编码助手；Gemini=Google 多模态大模型；PayPal=国际支付；FANBOX=PIXIV 旗下创作者订阅；UU远程=网易远程/加速；kook=游戏语音社区(原开黑啦)。",
    "soc_e_school": "中国石油大学(北京)克拉玛依校区：位于新疆克拉玛依的 211 高校分校区。",
    "soc_i_acad": "408=计算机专业考研联考科目代码(数据结构/计算机组成/操作系统/计算机网络)；arXiv=预印本平台；IEEE=电气电子工程师学会。",
    "soc_i_juba": "『剧本杀』：中国线下多人角色扮演+推理破案游戏，按时长/本子计价(如『360 元一场』)。",
    "soc_i_travel": "阿勒泰=新疆阿勒泰地区(因 2024 剧集《我的阿勒泰》走红)；『青旅/沙发』=青年旅舍、Couchsurfing 借宿式穷游。",
    "soc_e_memorial": "『纪念账号』：平台对已故用户账号的悼念状态(一般不可再登录、仅供追思)，非普通停用。",
}

VALID_REL_CAT = "social_relation"
DATER = re.compile(r"\[(\d{4})-(\d{1,2})(?:-(\d{1,2}))?\]")


def now_iso():
    import datetime as _dt
    return _dt.datetime.now().strftime("%Y/%m/%d %H:%M:%S")


def parse_when(ev):
    m = DATER.search(str(ev or ""))
    if not m:
        return None
    y = int(m.group(1)); mo = int(m.group(2)); d = int(m.group(3) or 1)
    return {"year": y, "month": mo, "day": d}


def map_type(t):
    # Social 的 type → FAS 认知语义类别（都归 semantic 空间的稳定事实）
    return {"person": "person", "group": "social_group", "chat": "chat_channel",
            "interest": "interest", "entity": "entity"}.get(t, "entity")


def main():
    d = json.load(open(SRC, encoding="utf-8"))
    nodes = {}
    edges = []

    # 1) 稳定事实 → 语义记忆
    for n in d["nodes"]:
        nid = "soc_" + str(n["id"])
        ea = {
            "type": "social_fact",
            "social_kind": map_type(n.get("type", "")),
            "text": str(n.get("label", ""))[:200],
            "subtype": str(n.get("subtype", ""))[:80],
            "aliases": [str(a) for a in (n.get("aliases") or [])][:12],
            "source": "social_import",
            "actor": "user",
            "trust": "reported",
            "source_ref": str(n.get("source_ref", "")),
        }
        attrs = n.get("attributes") or {}
        for k in ("relation", "dynamics", "warmth", "evidence"):
            if attrs.get(k):
                ea["attr_" + k] = str(attrs[k])[:220]
        if nid in PRIOR:
            ea["prior_knowledge"] = PRIOR[nid]
            ea["prior_source"] = "claude_prior"
            ea["prior_trust"] = "unverified"
        nodes[nid] = {
            "id": nid, "weight": 0.5, "activation": 0.1,
            "label": "declarative-semantic", "graph_space": "semantic",
            "confidence": 0.4, "execution": None, "extra_attrs": ea,
            "created": now_iso(), "last_access": now_iso(),
        }

    # 2) 关系边（结构事实，语义空间）+ 3) 带日期的证据 → 情景记忆
    seen_ev = set()
    ev_i = 0
    for e in d["edges"]:
        s, t = "soc_" + str(e.get("source")), "soc_" + str(e.get("target"))
        if s in nodes and t in nodes:
            edges.append({
                "src": s, "dst": t, "relation": str(e.get("type", "关联")),
                "weight": float(e.get("strength", 1) or 1) * 0.2,
                "activation": 0.0, "relation_category": VALID_REL_CAT,
                "created": now_iso(), "last_access": now_iso(),
                "extra_attrs": {"source": "social_import", "trust": "reported",
                                "directed": bool(e.get("directed", True)),
                                "evidence": str(e.get("evidence", ""))[:240],
                                "source_ref": str(e.get("source_ref", ""))},
            })
        ev = str(e.get("evidence", "") or "")
        when = parse_when(ev)
        if when and s in nodes and t in nodes:
            key = (e.get("source_ref"), ev[:80])
            if key in seen_ev:
                continue
            seen_ev.add(key)
            ev_i += 1
            eid = "soc_ev_%03d" % ev_i
            nodes[eid] = {
                "id": eid, "weight": 0.4, "activation": 0.1,
                "label": "declarative-episodic", "graph_space": "episodic",
                "confidence": 0.4, "execution": None,
                "extra_attrs": {
                    "type": "social_episode", "actor": "user",
                    "source": "social_import", "trust": "reported",
                    "text": ev[:220], "event_time": "%04d-%02d-%02d" % (
                        when["year"], when["month"], when.get("day") or 1),
                    "rel_kind": str(e.get("type", "")),
                    "source_ref": str(e.get("source_ref", "")),
                },
                "created": now_iso(), "last_access": now_iso(),
            }
            for who in (s, t):
                edges.append({
                    "src": who, "dst": eid, "relation": "涉及",
                    "weight": 0.3, "activation": 0.0,
                    "relation_category": VALID_REL_CAT,
                    "created": now_iso(), "last_access": now_iso(),
                    "extra_attrs": {"source": "social_import",
                                    "trust": "reported"},
                })

    sem = sum(1 for n in nodes.values()
              if n["label"] == "declarative-semantic")
    epi = sum(1 for n in nodes.values()
              if n["label"] == "declarative-episodic")

    os.makedirs(os.path.join(PACK_DIR, "embeddings"), exist_ok=True)
    with open(os.path.join(PACK_DIR, "knowledge_graph.json"), "w",
              encoding="utf-8") as f:
        json.dump({"nodes": list(nodes.values()), "edges": edges},
                  f, ensure_ascii=False, indent=1)
    with open(os.path.join(PACK_DIR, "metadata.json"), "w",
              encoding="utf-8") as f:
        json.dump({
            "name": PACK_ID, "type": "semantic", "enabled": True,
            "priority": 8,
            "description": "由 Social/_memscan 社交图谱导入：用户社交圈(语义)+ "
                           "带日期交互(情景)；source=social_import/trust=reported，"
                           "客观实体附 claude_prior 未核实补充。",
            "author": "social_import", "version": "1.0",
        }, f, ensure_ascii=False, indent=2)

    print("写入包:", PACK_DIR)
    print(f"语义节点={sem} 情景节点={epi} 总节点={len(nodes)} 边={len(edges)} "
          f"先验扩充={sum(1 for k in nodes if 'prior_knowledge' in nodes[k]['extra_attrs'])}")


if __name__ == "__main__":
    main()
