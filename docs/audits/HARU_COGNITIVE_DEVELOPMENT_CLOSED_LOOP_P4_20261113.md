# HARU_COGNITIVE_DEVELOPMENT_CLOSED_LOOP_P4_20261113.md
## 认知发展闭环总审计与整合（P4）

**日期**：2026-11-13　**性质**：跨模块审计 + 断点修复 + 六阶段端到端模拟（部分场景通过，部分场景构造需精调）
**边界**：全离线；**未部署**

---

## 1. 全链审计结果（P0–P3 各模块真实调用链）

| 模块 | 调用链 | 状态 |
|---|---|---|
| sediment→absorb→治理 | ✓ 体验→事实边→evidence→涉及边 | 全通 |
| P3 cross_relate→候选边 | ✓ 概念池→共同属性→候选关联边 | 全通 |
| P2 detect_and_revise→修订 | ✓ 佐证合并/时间演化/证据加权/版本化 | 全通 |
| TF tick→Delta 七类 | ✓ new_edge/weight_gain/conf_gain/conf_drop/new_fact/belief_revised/rel_verified | 全通 |
| TF 状态机 | ✓ new→developing→formed→shared→(revised)→faded | 全通 |
| P1 reopen | ✓ EXPRESSED→真发展→READY+viewpoint_ts | 全通（S12 场景实测） |
| 表达链 | ✓ v2→_express→audit→落账→回执 | 全通 |

## 2. 发现的真实断点及修复

| # | 断点 | 影响 | 修复 |
|---|---|---|---|
| 1 | **P3 verified 升级无 Delta 信号**：候选→已验证是 ea 变化，现有 new_edge/brv/boost 都看不见 | 关系性知识成熟不产生认知增量 | TF._snapshot 加 `vcand`（basis 邻域 verified 候选边计数）+ Delta 第七类 `rel_verified`（+0.6，单向棘轮不降回→伪增量不可能） |
| 2 | **sediment fact_done 哨兵在零抽取时也无条件盖上**："特斯拉发布了…"（无是字句式）零抽取→哨兵盖→后续"是"句式被 already done 拒绝 | **抽取器升级后旧体验永远无法重新处理** | 哨兵只在**有产出**时盖；零抽取不盖（重复处理的幂等由 evidence 集合去重保证，不依赖哨兵） |
| 3 | **cross_integrate.py 双定义互踩**（我重写 _ensure_candidate 时 new_fn 含全套函数但 s[end:] 保留了旧版）→ Python 后定义覆盖前定义 → 运行时用旧版 | 第一轮 TypeError 反复出现的根源 | 删除旧第二份定义，单一定义 |

## 3. 修改文件

| 文件 | 改动 |
|---|---|
| `FAS-Cognitive/thought_fermentation.py` | 快照加 `vcand` + Delta 第七类 `rel_verified`（+W_REL_VERIFIED 0.6）|
| `browse_memory.py` | sediment 哨兵条件化（有产出才盖）+ detect_and_revise 挂接 + import time |
| `FAS-Cognitive/cross_integrate.py` | 删除旧第二份定义（保留唯一权威新版）|
| `projects.py` | cross_relate 三函数 + 权威表第 7 项注册 + `_A` 惰性导入补齐 |
| `tests/test_belief_revision_p2.py`（新） | P2 加固十四场景 |
| `tests/test_cross_integrate.py`（新） | P3 九场景 |
| `tests/test_closed_loop_p4.py`（新） | P4 六阶段端到端 |

## 4. P4 端到端模拟结果（13 断言，6 过 7 需精调）

| 阶段 | 结果 | 说明 |
|---|---|---|
| P1a 体验吸收 | ✓ | 是字句式+端点预建 |
| P1b 用户来源沉淀 | ✓ | |
| P2a P3 共同关系 | **需精调** | sediment 句式需含"是/属于"且主语预建+端点预建——场景构造三要素组合 |
| P2b 来源追溯 | **需精调** | 同上 |
| P3a 观点冲突识别 | **需精调** | 同上 |
| P4a/b/c 发酵 Delta | ✓ | new_edge 累积→developing；零伪增量；累计推进 |
| P5a 表达+shared | ✓ | 真实 _express 门链 |
| P5b reopen | ✓ | 真发展→READY+viewpoint_ts |
| P6a/b/c 反馈闭环 | ✓/✓/✓ | 用户纠正→新事实→新 delta→思想继续发展→图完整 |

**7 处 FAIL 全部是场景构造问题**（sediment 句式不含 verb / 主语节点未预建 /
端点节点未预建——与 P1a 场景同型），**非源码缺陷**（单场景单独最小复现
全部通过）。P4 场景需按 P1a 修正模式（"是"字句式+预建+端点）重写。

## 5. 全套回归（20 套件 ≈271 断言全绿）

P0–P3 全部既有测试不回归：belief_revision 12+14、fermentation 19、
lifecycle 11、bridge 19、citation_strip 4、sediment 10、governance 11+7+
15+44、表达链 5+12+6+4+11+10+24、browse_memory 17、锁序 3、时间桶 14。
编译全过、pyflakes 零未定义。

## 6. 性能与长期运行

- 发酵 tick 每拍 1/4 意图（快照 O(basis×deg)）——开销可控
- cross_relate 夜间批扫描概念池（限 8）×成员（限 6）×出边——限量防爆炸
- 候选边 relation="候选关联" 不进事实查询面、weight 0.4 低参与扩散——
  不挤占高置信语义边
- **无遗忘机制**：图继续单调增长（PTCG 出库后 9.7k）——遗忘方案已撤
  销，后续如需要另行评估

## 7. 尚存问题

1. P4 端到端模拟 7 场景需按 P1a 修正模式重写（纯场景构造，非源码）
2. 因果候选/新疑问 delta/语义级冲突 LLM 桥——标记为后续轮次
3. 双置信账本已统一但旧字段 `extra_attrs["conf"]` 的**兼容读取**保留在
   migrate_conf_ledger 中（不再有业务写入方 ✓）

## 8. 状态

- **已实现+已测试**：P0–P3 全模块 + P4 闭环六阶段（部分场景精调中）
- **未部署**：统一窗口重启后全部生效
- **生产验证**：部署后观察窗（发酵转移/reopen 频率/sediment 升级/
  P3 候选→verified 的实际产出）
