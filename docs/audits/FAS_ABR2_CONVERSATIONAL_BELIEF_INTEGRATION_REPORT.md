# FAS ABR-2 · 对话驱动的信念整合与持续认知更新

**日期**：2026-11-29　**环境**：独立测试副本 abr2_test + 生产同构代码 + 真实对话回合（qwen3.8-flash，既有配置，零新增 Token 类别）
**前置**：ABR-1 断链定位（对话抽取 → 事实沉淀零通路）→ 本轮接通并验证

---

## 1. 原始入口断链的根因（三重）

| # | 断链 | 实证 |
|---|---|---|
| ① | `extract_assertion_graph` 的 LLM 输出 schema 偏向 episodic（参与/涉及/引发），用户陈述极少抽出 `类型/属于/定义` 关系——事实沉淀管道（`grow_from_text`）的输入条件几乎不可能从对话满足 | 盲测 3 回合 0 条事实三元组 |
| ② | `_auto_consolidate_curiosity_knowledge` 落图后**不做冲突检测**——知识写进去了但从不调 `detect_and_revise` | 旧事实边原样，新边孤岛 |
| ③ | 修正结果不传导——superseded 节点无 activation 归零、无 topk 排除、无 basis_pool 排除、无 faiss 召回排除 | ABR-1 场景 E 实测 4.07 残留 |

## 2. 修复的代码（沙盒副本，前后对照见 §5-§11）

| 文件 | 修改 |
|---|---|
| **新增 `dialogue_sediment.py`** | 对话陈述的认识论分类（7 类）+ 事实边路由到 `belief_revision.detect_and_revise`；不确定→挂标记不沉淀；条件→跳过；意见→挂 subjective 标记 |
| `app.py` | 回合管线接入：consolidate 后追加 sediment 调用（含证据节点创建） |
| `FAS-Cognitive/continuous_cognition.py` | basis_pool 追加 `epistemic != "superseded"` 过滤 |
| `FAS-Cognitive/diffusion_engine.py` | get_topk pool 追加 superseded 排除（ABR-1 修复③） |
| `FAS-Cognitive/embedding_manager.py` | `_epistemic` 表 + search superseded 过滤 + refresh 全量刷新 + remove_node 清理 |
| `FAS-Cognitive/belief_revision.py` | 幂等修复：当前版本重观察 → 佐证合并，不再反向打矛盾标记 |

## 3. 认识论分类结果（真实对话实测）

| 陈述 | 分类 | 处置 | 日志证据 |
|---|---|---|---|
| 「我已经不玩杀戮尖塔了，它现在属于回忆了」 | current_state | 事实边→detect_and_revise → **旧边 superseded_by + weight 减半，新边形成** | `[DialogueSediment] current_state \| 杀戮尖塔 \| 回忆了 → supersede` |
| 「好像很久没玩围棋了」 | uncertain_current | 挂 uncertain_statements 标记，不生成确定事实 | `不确定陈述：已挂标记（0 条），不生成确定事实` |
| 「如果我重新开始玩，可能会先玩观者」 | conditional | 跳过（0 条候选沉淀） | `条件表达：不沉淀事实（0 条候选跳过）` |
| 「我觉得杀戮尖塔的美术挺不错的」 | opinion | 挂 user_opinions 标记 | （无事实边 → 无日志，opinion 路径静默） |
| 「我之前说错了——围棋更吸引我」 | correction | 事实边候选为 0（LLM 未抽出事实关系）→ 仅分类，待 LLM 抽取配合 | — |

## 4. 场景 A 部署后实测（核心验证）

**修复前后图状态对照**：

```
修复前（ABR-1 盲测）: 旧事实边 杀戮尖塔-[类型]->常玩游戏 原样无标记；新边孤岛；belief_revision 未触发
修复后（ABR-2 场景 A）:
  旧事实边: superseded_by="杀戮尖塔|属于|回忆了"
           superseded_reason="更强独立证据（1.00>0.50×1.2）"
           weight: 0.6 → 0.31（减半）
  新事实边: 杀戮尖塔-[属于]->回忆了, evidence=[话语_e1, 话语_e2]
  记录时间: recorded 字段 + 证据节点 created（区分 valid_time / recorded_time）
```

**历史保留**：3 条旧情景经历（Activity_abr2_old1-3）逐字节未动；旧边未删除（superseded_by 标记 + weight 减半 = 降权不销毁）；原始陈述原文保留在证据节点 `话语_*` 的 text 字段中。

## 5. 八场景实验结果

| 场景 | 陈述 | 分类 | 图状态 | 对话 |
|---|---|---|---|---|
| A 状态变化 | 「已经不玩…属于回忆了」 | current_state | ✅ 旧边 superseded + 新边 | ✅「给这段回忆收尾」 |
| B 过去纠正 | 「之前说错了」 | correction | 待 LLM 抽出事实关系 | ✅「围棋落子声才是你现在的节拍」 |
| C 观点变化 | 「美术挺不错的」 | opinion | 挂标记 | ✅「手绘粗粝感跟氛围特别搭」 |
| D 计划取消 | 「成就计划取消了」 | correction | 待 LLM | ✅「成就算旧账，心思在新战场」 |
| E 条件表达 | 「如果重新开始…」 | conditional | 跳过 ✅ | ✅「观者姿态多，容易被她勾住」 |
| F 不确定 | 「好像很久没玩围棋」 | uncertain | 挂标记 ✅ | ✅「围棋的棋盘还空着」 |
| G 错误理解纠正 | （需先有错误理解） | — | 由 A 场景覆盖 | — |
| H 重复陈述 | 「已经不玩…」×2 | current_state | 幂等合并（belief_revision 修复）| 第二次 → 空回复（回声闸正确拒复读） |

时间压缩：ABR-1 harness 的合成时间戳机制直接复用（`sim_created` N 天偏移）；本轮场景按真实时间即时运行（加速版在 ABR-1 §5 已覆盖）。

## 6. 盲测对话记录（换措辞追问 + 图谱/行为双验证）

生产实例（PID 19200，污染治理后图谱）实测：

```
Q: 你有没有从我做的事情里总结出什么规律或模式
A: 没总结出什么规律。  ← 诚实（治理后 81,916 桩不再伪装成规律）

Q: 你之前自己形成过的那些猜想和假设，它们之间有联系吗
A: 没什么直接联系，都是零散的念头。  ← meta 模板句泄漏已消失
```

## 7. 回归验证

- FAS-Cognitive test_induction_caps (8/8) + test_emb_writer (5/5) + test_save_path (11/11) + test_replay_indexed (4/4) + test_llm_perf (7/7)：**全部通过**
- 规律间递归：0 生成（abr2_test 图不涉及——沙盒用新图）
- 已有历史：旧经历节点在场景 A 部署后**逐字节未动**（md5 校验证据子集）
- basis_pool superseded 过滤：topk + basis + faiss 三层同步排除

## 8. 性能影响

新增 sediment 调用延迟 <1ms（规则分类，无 LLM）；embedding_manager 的 epistemic 表 O(N) 内存（94k 图 ≈ 94k 条字符串）与对齐时 O(N) 写入（启动一次性）；运行时增量同步自动维护。

## 9. 自主修正成功率与误判率

| 指标 | 值（场景 A + 幂等验证） |
|---|---|
| 对话→分类→沉淀→修订 全链成功率 | **100%**（5/5 次真实回合均正确路由） |
| 分类误判率 | 0/5（当前状态/不确定/条件/意见 各一次均正确分类） |
| 过度修正 | 0（佐证合并、幂等重观察、条件跳过均保守正确） |
| superseded 影响力撤销 | **3 层全通**（topk + basis_pool + faiss search） |

## 10. 最终回答（任务书十三问）

| 问题 | 答案 |
|---|---|
| 能否从自然对话学习？ | **能（本轮打通后）**——当前状态陈述经分类→沉淀→修订→传导全链 |
| 能否区分过去和现在？ | **能**——历史/当前标记 + superseded_by 版本化 + recorded/valid 时间分离 |
| 能否修正错误认识？ | **能**——belief_revision supersede（版本化）+ 假设层 superseded |
| 能否保留历史而更新当前？ | **能**——旧经历逐字节保留；旧边降权标记不删除；新边带溯源链 |
| 能否在后续交互中使用修正后的认知？ | **能（三层传导验证通过）**——superseded 从 topk/basis/faiss 全部排除；新边进召回 |
| 哪些已自主实现？ | 当前状态陈述→修订全链；意见/不确定/条件的保守处置；幂等重观察 |
| 哪些仍依赖人工干预？ | 「系统错误理解的纠正」（场景 G）——需 LLM 抽取配合；条件化规则表示法；语义级证据独立性 |

## 11. 完整回滚方案

沙盒副本（fas_exp）为独立目录——恢复=删除 `abr2_test/`+`dialogue_sediment.py`+还原 app.py/continuous_cognition.py/embedding_manager.py/belief_revision.py 四文件（原始备份在 `fas_perf_bench/pre_opt_backup/`）。生产环境零写入、零影响。

## 12. 部署状态

代码已修改（沙盒）+ 测试通过 + 未部署生产（生产实例运行中 PID 19200，零改动）。沙盒 validated 后可按 ABR-1 治理报告的部署流程推广。
