# -*- coding: utf-8 -*-
"""reasoning.py — 结构化推理层（2026-11-12，最大交付）。

把逻辑形式清单里**真正适配她认知架构**的少数几类落地（映射表见
docs/audits/FAS_LOGIC_MAPPING_20261112.md）；其余由既有机制原生承载
（模糊/多值=activation·conf·weight；反应式=trigger engine；时态=衰减
与冷却；诱导统计=Hebbian response_edges），不重建。

落地五件（每件都选"查询时计算、不物化派生边"——规模安全，16k 节点
照跑，10 万节点也照跑）：
  1. 分类传递闭包   描述逻辑/FOL 内核：是/属于 链式蕴含（A是B,B是C⇒A是C）
  2. 因果链传播     因果逻辑：导致/引发/意味着 的下游链
  3. 默认+例外裁决  默认/非单调逻辑：特异者胜（specificity wins）
  4. 归纳建议       归纳逻辑：共现计数达阈值 → 建议普遍边（不自动写）
  5. 推理邻域渲染   上述结果成"推理路径"行，进回答上下文

纪律：
  · 环安全（visited 集合）；深度有上限（默认 3）
  · 推论永远带 **（推论）** 标记与来源路径，绝不伪装成观察事实
  · 例外的优先级永远高于默认（specificity wins）
  · 谓词集合保守：只用语义无歧义的关系；"包含"类聚合关系不参与传递
"""
import logging

logger = logging.getLogger("reasoning")

# 分类向上关系：src 是 dst 的实例/子类（链式向上）
ISA_RELS = ("是", "属于", "为")
# 因果/蕴含关系：沿 src→dst 传播后果
CAUSAL_RELS = ("导致", "引发", "造成", "意味着", "因而", "所以")
# 属性关系（默认推理的对象）
PROP_RELS = ("具有属性", "有", "具有", "会")
# 例外关系（非单调覆盖）：src 例外于 dst 所述
EXC_MARK = "例外"

MAX_DEPTH = 3


def _rel_of(e):
    """边的双通道关系读取：规范化 relation + relation_raw 原文。
    词表外自由谓词（意味着/具有属性/共现于…）入库时会被压平为"关联"，
    原文存 extra_attrs.relation_raw（2026-10-19 语义保真）——推理匹配
    必须两查，否则自由谓词链全部断路。"""
    ea = getattr(e, "extra_attrs", None) or {}
    return (str(getattr(e, "relation", "") or ""),
            str(ea.get("relation_raw") or ""))


def _rel_hit(r, raw, rels):
    for x in rels:
        if r == x or r.startswith(x) or raw == x or raw.startswith(x):
            return True
    return False


def _out_rel_edges(kg, nid, rels, reverse=False):
    """沿指定关系取出边（可选反向）。返回 [(neighbor_id, weight, relation)]。"""
    out = []
    try:
        edges = kg.get_in_edges(nid) if reverse else kg.get_out_edges(nid)
    except Exception:                              # noqa: BLE001
        return out
    for e in edges:
        r, raw = _rel_of(e)
        if _rel_hit(r, raw, rels):
            try:
                w = float(getattr(e, "weight", 0.5) or 0.5)
            except (TypeError, ValueError):
                w = 0.5
            other = (getattr(e, "src", "") if reverse
                     else getattr(e, "dst", ""))
            out.append((str(other), w, raw or r))
    return out


def transitive_concepts(kg, seed: str, depth: int = MAX_DEPTH,
                        rels=ISA_RELS):
    """分类传递闭包（描述逻辑内核）：seed 的全部上位概念（含传递）。
    返回 {concept_id: 最短路径深度}。环安全。"""
    seen, frontier, d = {}, {str(seed)}, 0
    while frontier and d < max(1, depth):
        d += 1
        nxt = set()
        for nid in frontier:
            for other, _w, _r in _out_rel_edges(kg, nid, rels):
                if other not in seen and other != str(seed):
                    seen[other] = d
                    nxt.add(other)
        frontier = nxt
    return seen


def causal_downstream(kg, seed: str, depth: int = MAX_DEPTH):
    """因果/蕴含下游链（因果逻辑）：seed 导致什么、那又导致什么。
    返回 {node_id: (深度, 经过的关系串)}。"""
    seen, frontier, d = {}, {str(seed)}, 0
    while frontier and d < max(1, depth):
        d += 1
        nxt = set()
        for nid in frontier:
            for other, _w, r in _out_rel_edges(kg, nid, CAUSAL_RELS):
                if other not in seen and other != str(seed):
                    seen[other] = (d, r)
                    nxt.add(other)
        frontier = nxt
    return seen


def _props_of(kg, nid, rels=PROP_RELS):
    return _out_rel_edges(kg, nid, rels)


def default_resolve(kg, subject: str, prop_keyword: str = "",
                    depth: int = MAX_DEPTH):
    """默认+例外裁决（默认逻辑/非单调内核）。

    语义：主体（含其所属类，经分类闭包向上）有属性 P 为**默认**；
    但若主体自身（或更特异的近层）标了例外，则例外胜出。

    返回 dict：
      conclusion  "holds"(默认成立) / "excepted"(例外覆盖) / "unknown"(无信息)
      prop        命中的属性文本（默认侧或例外侧）
      via         依据路径（"氢氰酸—具有属性→有毒"等）
      exceptions  命中的例外内容列表
    """
    out = {"conclusion": "unknown", "prop": "", "via": [], "exceptions": []}
    concepts = {str(subject): 0}
    concepts.update(transitive_concepts(kg, subject, depth))
    # 例外优先：任何一层标了例外即覆盖
    for nid, _d in sorted(concepts.items(), key=lambda kv: kv[1]):
        for other, _w, r in _out_rel_edges(kg, nid, (EXC_MARK, "但", "不")):
            txt = str(other)
            if not prop_keyword or prop_keyword in txt or r == "不":
                out["conclusion"] = "excepted"
                out["exceptions"].append(f"{nid} —{r}→ {txt[:40]}")
        if out["conclusion"] == "excepted":
            return out
    # 默认：最近的类/主体上的属性
    for nid, _d in sorted(concepts.items(), key=lambda kv: kv[1]):
        for other, _w, r in _props_of(kg, nid):
            txt = str(other)
            if not prop_keyword or prop_keyword in txt:
                out["conclusion"] = "holds"
                out["prop"] = f"{nid} —{r}→ {txt[:40]}"
                out["via"].append(out["prop"])
                return out
    return out


def induction_ready(kg, concept: str, min_n: int = 3,
                    counter_rel=("共现于", "见过")):
    """归纳建议（归纳逻辑）：某概念被≥min_n 个不同事件/经历共现提及
    → 值得生成"一般性"弱边。**只返回建议，不自动写边**（写成什么关系、
    置信几何，交给调用方/反思引擎决策）。"""
    n = kg.get_node(str(concept))
    if n is None:
        return {"ready": False, "count": 0, "sources": []}
    cnt, srcs = 0, []
    for e in kg.get_in_edges(str(concept)):
        r, raw = _rel_of(e)
        if any(x in r or x in raw for x in counter_rel):
            cnt += 1
            srcs.append(str(getattr(e, "src", ""))[:40])
    return {"ready": cnt >= max(1, min_n), "count": cnt, "sources": srcs[:5]}


def reasoning_neighborhood(kg, seed_ids, depth: int = MAX_DEPTH):
    """推理邻域：把分类闭包+因果链从种子节点展开，返回可渲染的推理
    路径行（进回答上下文）。答案层看到的就是这些行。"""
    lines = []
    for seed in {str(s) for s in (seed_ids or [])}:
        for cid, d in sorted(transitive_concepts(kg, seed, depth).items(),
                             key=lambda kv: kv[1]):
            lines.append(f"{seed} —是/属于→ … —是/属于→ {cid}"
                         f"（分类推论，{d}跳）**")
        for cid, (d, r) in sorted(causal_downstream(kg, seed, depth).items(),
                                  key=lambda kv: kv[1][0]):
            lines.append(f"{seed} —{r}→ … —{r}→ {cid}（因果推论，{d}跳）**")
    # 去重并限流（上下文预算）
    seen, out = set(), []
    for l in lines:
        if l not in seen:
            seen.add(l)
            out.append(l)
    return out[:12]


def render_reasoning_block(kg, seed_ids, depth: int = MAX_DEPTH) -> str:
    """渲染成可直接拼进回答上下文的块（空串=无事可推）。"""
    lines = reasoning_neighborhood(kg, seed_ids, depth)
    if not lines:
        return ""
    return ("【推理邻域（由图谱关系推得，标 ** 的为推论而非直接观察）】\n" +
            "\n".join("- " + l for l in lines))
