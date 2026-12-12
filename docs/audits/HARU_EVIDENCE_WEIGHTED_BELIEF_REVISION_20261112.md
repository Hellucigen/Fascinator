# HARU_EVIDENCE_WEIGHTED_BELIEF_REVISION_20261112.md
## 证据加权的观点修订系统（认知发展 P2）

**日期**：2026-11-12　**性质**：源码实现 + 隔离回归（全离线，零 LLM/零生产写入）
**前置**：上一轮遗忘方案已完整撤销（见 §1），双账本统一保持原样

---

## 1. 上一轮遗忘任务处置

**已产生修改并已全部撤销**（精确回退，非文件回滚）：
- `projects.py`：forget 三函数 + 权威表 forget 行 → 删除（恢复六活动）
- `graph_model.py`：is_cognitive_visible 的 memory_state 过滤钩 → 删除
- `FAS-Cognitive/memory_forgetting.py`（纯新增文件）→ 整文件删除
- 撤销后编译验证 ✓、grep 零残留 ✓、双账本统一（conf_unification）未触碰 ✓
- 未删除/迁移任何记忆数据 ✓

## 2. 本次修改文件

| 文件 | 改动 |
|---|---|
| `FAS-Cognitive/belief_revision.py` | **新模块**：冲突识别 + 证据加权 + 版本化修订（~180 行） |
| `browse_memory.py` | sediment_facts 挂接 detect_and_revise（事实边落成后自动评估）+ `import time` 补齐 |
| `FAS-Cognitive/thought_fermentation.py` | ①快照加 `brv`（basis 邻域最大 belief_revised_ts）②Delta 第六类 `belief_revised`（+0.8）③状态机：conf_drop 或 belief_revised → revised ④修复 `_snapshot` brv 初始化位置（真 bug：basis 节点缺失时 UnboundLocalError） |

## 3. 观点冲突识别（§四）

`detect_and_revise(kg, x, rel, y_new, exp_id)`——sediment 新事实边落成后调用：
- **同对象判断域**：收集 X 的全部事实关系边（类型/属于/定义）——同一对象
  的判断可能跨关系词表达（"是"→类型、"属于"→属于），限定同 rel 会漏掉
  配对（①佐证合并实测漏配修正）
- **三闸防误判**（§四）：
  ① 同对象：Y 新旧其一包含其一 → 佐证合并（"储能领域"⊂"电网储能的
     应用"——不算冲突），证据并入
  ② 时间变化：新旧证据相隔 >30 天 → **版本演化**（旧观点转历史版本，
     不判矛盾——"情况变了"不是"说错了"）
  ③ 条件不同/判不了：保留双方 + unresolved 冲突留档（不强行合并）

## 4. 证据加权评估（§五，复用 confidence 语义）

- 独立来源：证据以体验节点计；来源类型粗分权重（user 直接陈述 1.0 >
  browse/self_search 观察 0.6 > 默认 0.5）——**同体验重复=一条证据**
- 旧观点强度 = Σ独立来源权重（cap 2.0）
- 判定：新证据强度 > 旧观点强度 × 1.2 → 修订成立；否则保留原观点 +
  unresolved 冲突留档（不强行合并结论）

## 5. 观点修订与历史保留（§六，版本化不覆盖）

修订成立时：
```
旧边（原观点）：weight ×0.5 降权（历史弱化，不删除）
                + superseded_by=新边键 + superseded_reason + 时间戳
新边（新观点）：revises=旧边键 + revision_reason + supersedes_evidence
                （旧观点的证据集随迁——修订依据可完整追溯）
概念节点：belief_revised_ts=now（修订信号——发酵 Delta 源）
```
原观点、新观点、修订依据、新旧证据、时间、原因、来源全部在图上可追溯。
**不通过降 confidence 制造修订信号**——修订走独立时间戳信号。

## 6. Cognitive Delta 与发酵接入（§七）

- Delta 第六类 `belief_revised`（+0.8，与 conf_drop 同权）：basis 邻接边
  出现晚于上快照的 belief_revised_ts → 真实修订事件被识别
- **无修订=零伪造**：无事件时 brv 不变 → 零 delta（⑥c 实测）
- 状态机：conf_drop 或 belief_revised → revised（从任何活跃态）；
  revised 思想吸收新证据 → 回 developing（修正不是终点）
- P1 桥自动接通：revised 思想若为 EXPRESSED → 真发展 reopen →
  viewpoint_ts → 修正观点重获表达资格（重表达棘轮不变）

## 7. 测试（12/12 + 全套回归）

**test_belief_revision 12/12**：佐证合并/时间演化/来源加权/重复来源/
用户推翻观察/可追溯/发酵第六类/伪增量防护/零干预。
**全套 18 套件 ≈250 断言全绿**（治理/表达/发酵/时间桶/锁序全部不回归）。

**测试侧纠错（如实）**：测试初版 5 处构造错误（缺端点节点→add_edge 静默
拒绝 L1-CON-3；Node created 缺省自动盖当前时间→"旧体验"全变新生儿；
场景缺第二条体验结构；⑤ 漏 sediment 建新边）——逐个查明为**测试自身
错误**后修正，源码零改动对应。过程中发现并修复一个**真源码缺陷**：
`_snapshot` 的 brv 初始化位置错误（basis 节点缺失时 UnboundLocalError
崩溃—— fermentation 崩溃会带垮 cc 脉冲）。

## 8. 状态与风险

- **已实现+已测试**：全部修订链；**未部署**（随 B/C2/A 同窗口重启生效）。
- 尚存风险：
  1. 冲突判定是**规则级**（字面包含/时间差/来源权重）——语义级冲突
     （不同措辞的相反判断）识别需要 LLM 桥（夜间治理批后续扩展），
     当前保守策略=判不了就留 unresolved（不误杀）；
  2. `_edge_category` 未给修订边标注——可追溯性靠 ea 键，图视图渲染
     暂无专门显示；
  3. 修订阈值（×1.2、30 天、cap 2.0）为首轮拍板值，自然流量观察后可调。
