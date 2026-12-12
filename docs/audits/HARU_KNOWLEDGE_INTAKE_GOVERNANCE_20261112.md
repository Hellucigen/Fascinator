# HARU_KNOWLEDGE_INTAKE_GOVERNANCE_20261112.md
## 见新即学 · 知识摄入治理管线（最大交付）

**日期**：2026-11-12 深夜　**性质**：源码实现 + 隔离测试 + 一个并行编辑集成缺陷的修复
**边界**：FAS 未重启（并行会话正在写 projects.py/knowledge_intake.py，此刻重启会加载半成品——见 §5）；零生产数据写入；零真实 LLM/网络（测试全 stub）

---

## 0. 背景

诊断（前序）：图谱 16.7k 节点 91% 死、48% 是 PTCG 转储、体验 83%/17% 实体覆盖错配——
"浏览流水在积累'见过'，没转化为'知道'"。要求：新信息进语义网络必须
**先认亲再入册**（语义去重、不重复建、必挂钩、多源投票）。

## 1. 侦察发现：底座比预想成熟，避免重复造轮子

已存在两套（并行会话在建第二套）：
- `browse_memory.consolidate_browse_memory`：browse 页面级治理（幂等+规则→深度抽取阶梯+
  fuzzy 对齐+枢纽保护+事实边 evidence 集合并）——成熟；
- `knowledge_intake.govern_one/intake_beat`：夜间批治理（LLM 抽实体→语义去重→合并/新建+
  来源边+联想边+conf 投票+governed_ts 幂等）——并行会话新搭，测试 11/11。

**决策**：两者是互补两层，不合并（职责不同时刻）。我的增量补**漏斗侧原语**
（curiosity/self_search/teaching 内联漏斗 + browse/晨报内联轻量吸收），
夜间 LLM 批归 knowledge_intake。

## 2. 本轮实现（4 缺口，落在 browse_memory 原语 + app 漏斗 + projects 接线）

| 能力 | 位置 | 作用 |
|---|---|---|
| 语义查重归并 | `_upsert_entity(semantic_match=, _sem_cache=)` | fuzzy 字符串档落空后 embedding 档再认亲（"Claude Fable 5.2"→已有"Claude Fable"不新建）；注入式，同源名缓存免重查 |
| 标题启发式实体 | `title_entities_heuristic` | 规则抽取只认《》，新闻标题空手——确定性兜底：《》/拉丁专名（虚词处截断）/中文品牌+事件词（容忍空格） |
| 见新即学轻量吸收 | `absorb_entity_clues` | 体验→实体：对齐 upsert + 体验—涉及→实体 来源边（新实体生而不孤）；`absorb_done` 幂等；枢纽拒边（10-19 教训）；规则空手→启发式→深度档三级阶梯 |
| 独立来源投票 | `bump_src_vote` | 只有**新来源**涨 conf（+0.05 cap0.95），同源重复不叠——反"一个来源刷成高可信"；从 app 漏斗抽成可单测原语 |
| 孤儿出生救援 | `rescue_orphan_births` | 本批新建且全图零边的概念→接 ≤3 条最近邻弱联想边（weight 0.22 标"初生未验证"）；孤概念=死知识，给初始生存拓扑，真伪交给 Hebbian |

app 漏斗 `_auto_consolidate_curiosity_knowledge` 接入以上三点（签名加
`semantic_match`，向后兼容既有 3 处调用）；`_semantic_match_concept` 闭包 +
ctx 注入 `semantic_match`；projects digest/n2 内联 `absorb_entity_clues`。

## 3. 修复的并行编辑集成缺陷（真 bug，非我引入）

`projects.py` 出现**两个 `ACTIVITY_SPECS` 定义**（535 含 intake、902 含 track 漏 intake），
Python 后定义覆盖前定义 → **`intake` 夜间治理批静默未注册**（运行时确证
`ACTIVITY_SPECS=[digest,n2,wiki,track]`）。典型"模块加了能力没上去"。
**修复**：合并为文件末尾单一定义（5 活动齐全，import 保留），加注释禁止再在中途定义。
修复后运行时确证 5 活动全注册。

## 4. 测试（全 stub/内存图，零网络零生产）

| 套件 | 结果 | 覆盖 |
|---|---|---|
| **test_browse_intake（新）** | **15/15** | 语义归并/新建/启发式 4 例/吸收幂等/来源边/枢纽拒边/来源投票/孤儿救援+去重 |
| **test_knowledge_intake（并行会话）** | 11/11 | 夜间批核心（normalize/extract/govern/dedup/投票/队列） |
| test_browse_memory（既有） | 17/17 | consolidate 全链（签名改动向后兼容） |
| test_hub_attribution（既有） | 5/5 | 枢纽归属保护未破 |
| test_external_extraction（既有） | 13/13 | 抽取层未破 |
| test_projects_sources（既有+并行） | 44/44 | digest/n2/track 主路（含我的 absorb 接线） |
| 表达链六件套 | 全绿 | C1 5/C3 12/defer 6/self_ref 4/audit 11/reply 10 |
| test_p531_lock_order | 3/3 | 锁序（新代码全程不持 kg 锁调外部） |
| 静态 | compile 全过、pyflakes undefined=0、无残渣 | |

**运行环境说明**：`python -I` 隔离模式忽略 PYTHONIOENCODING（Windows 控制台回退
GBK）→ 部分测试打印中文崩 UnicodeEncodeError、`actions`/`config` 需
`FAS_COG_ROOT`——均为**运行器环境假象非回归**；用不带 -I + 正确 env 重跑全绿。

## 5. 未部署（刻意）+ 风险

**未部署**：FAS 现运行 15:xx 版本不含本轮治理。并行会话**此刻仍在写
projects.py/knowledge_intake.py**（本轮文件 mtime 23:54/23:57 持续变动）——
重启会加载半成品，且可能覆盖对方未保存的编辑。**部署前置**：①并行会话静默
②`git status`/mtime 一致性核对 ③受控重启。**不擅自重启。**

**尚存风险（如实）**：
1. **双置信账本**：我用节点 `confidence` 字段（graph 核心，L2/证据读它），
   knowledge_intake 用 `extra_attrs["conf"]`。同一概念被两条路治理时两个数并行、
   不互通——**数据一致性债，需在两管线稳定后统一到一个账**（建议统一到节点
   confidence）。本轮不碰对方文件，标记移交。
2. **双实体抽取路径**：内联启发式（确定性弱）vs 夜间 LLM（强）——互补设计
   （find_ungoverned 用"已有涉及/相关边即跳过"去重，故不会双治同一条体验），
   但**同一实体两路可能建出不同名**（启发式截断 vs LLM 归一）——靠语义查重
   兜底，长尾待观察。
3. 启发式对**无拉丁/无《》/无事件词的纯中文新实体**（如人名谐音）仍抽不出——
   交给夜间 LLM 批，内联不强求。

## 6. 判断

治理管线**已实现、已隔离测试、已修复一个会让夜间批完全失效的集成缺陷**；
**未部署**（等待并行会话静默——这是正确工程决策，不是偷懒）。部署条件具备，
触发权在你。
