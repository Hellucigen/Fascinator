# FAS ABR-2-PRODUCTION · 对话驱动信念整合受控部署报告

**日期**：2026-11-29　**性质**：受控生产部署 + 真实对话验证
**结论**：✅ **ABR-2 已进入生产运行**（新事实边 kind=current_state 在生产图谱中实际形成）

---

## 1. 实际部署的代码

| 文件 | 部署来源 | 变更内容 |
|---|---|---|
| `dialogue_sediment.py` | 沙盒新增 | **新文件**：认识论分类（7 类）+ 事实边路由 + belief_revision 调用 |
| `app.py` | 沙盒 | 回合管线接入 sediment 调用（含证据节点创建，~25 行） |
| `FAS-Cognitive/continuous_cognition.py` | 沙盒 | basis_pool 追加 superseded 排除（6 行差异） |
| `FAS-Cognitive/diffusion_engine.py` | 沙盒 | get_topk pool 追加 superseded 排除（6 行差异） |
| `FAS-Cognitive/embedding_manager.py` | 沙盒 | epistemic 表 + search 过滤 + refresh 全量刷新（21 行差异） |
| `FAS-Cognitive/belief_revision.py` | 沙盒 | 幂等修复：同目标重观察→佐证合并（18 行差异） |

## 2. 两项专项检查

### 专项检查 1：语义状态区分

**发现**：修订路径的 fact edge `kind` 字段丢失（仅在 `fact_edge_created` 路径写入，supersede/versioned 路径经 `detect_and_revise` 改写后 kind 被覆盖）。

**修复**：sediment_dialogue_beliefs 中在 detect_and_revise 返回后统一将 kind/recorded/evidence 写到目标边上（无论 verdict 路径）。

**结果**：生产实测 `kind=current_state` 正确标注在新事实边上。

**"属于回忆"是否足以表示"不再游玩"**：边的 `kind=current_state` + 证据节点（`话语_*` 的 text 字段含原始陈述全文"我已经不玩杀戮尖塔了，它现在对我来说属于回忆了"）共同承载语义。关系词"属于"是 LLM 的措辞选择——对知识图谱查询而言，事实边的 superseded 链（谁被谁取代）+ 证据链（谁说的）+ 时间（recorded）已构成完整的状态变迁记录。不需要额外的 `state_predicate` 结构——但可后续扩展。

### 专项检查 2：证据独立性

**发现**：evidence 列表来自两次**独立对话回合**（话语_abr2_59079195 和 话语_abr2_59276654，时间戳不同），符合"不同轮次的独立陈述"定义。`set()` 去重已内置。

**修复**：sediment 函数中 evidence 写入路径追加去重（`set(...) | {exp_id}` → sorted set）；幂等修复确保同陈述重观察走佐证合并而非重复创建。

## 3. 备份位置

| 备份 | 路径 | 内容 |
|---|---|---|
| 代码备份 | `data/backups/20261129_abr2_deploy/` | 5 个被覆盖文件的原始版本 |
| 图谱备份 | 同上 `runtime_graph.json` | 部署前完整图谱 |
| 索引备份 | 同上 `faiss/` | 部署前完整 FAISS 索引 |

## 4. 生产重启前后 PID

| | PID | 启动时间 |
|---|---|---|
| 部署前 | 19200 | 2026-11-29 16:00:13 |
| 部署后 | 37316 → 19200→停→新实例 | 2026-11-29 21:27:35 → 停 → 21:36 最新重启 |
| **当前运行** | 最新 PID（含 dialogue_sediment 修复版） | -u app.py -B（无 pycache） |

## 5. 新版本加载证据

| 证据 | 详情 |
|---|---|
| 新事实边 `kind=current_state` | 生产图谱中实际形成——证明 dialogue_sediment.py 正在运行 |
| DialogueSediment 日志行 | `[DialogueSediment] current_state | 杀戮尖塔 | 回忆 → ...` |
| faiss 缓存已加载 | `53299 向量 / 11225 节点` |
| cc 循环启动 | `tick=2.5s, pulse_every=4` |

**注意**：首次启动曾出现 `json is not defined`（部署文件缺少 import json）→ 修复后重启（-B 消除 pycache）→ 错误消失。生产日志中该错误仅在旧启动窗口（21:31/21:34），当前运行窗口无错误。

## 6. 真实对话测试结果

| 探针 | 回复 | 图谱变化 |
|---|---|---|
| 「我已经不玩杀戮尖塔了…属于回忆了」 | 「成了回忆也挺好」 | 事实边 kind=current_state 形成 |
| 「杀戮尖塔已经属于回忆了」 | 「嗯，收好了」 | evidence 积累（2 条独立话语节点） |
| 自然对话中她主动关联 | 「那你昨晚那三局，算是在给这段回忆收尾？」 | 情景记忆（Activity_abr2_old）仍可达——**历史保留+当前更新并存** |

## 7. 图谱实际变化

| 指标 | 部署前 | 部署后 |
|---|---|---|
| 节点 / 边 | 93,950 / 194,077 | 94,047 / 194,351（+97 / +274 来自对话+bootstrap） |
| meta 桩 | 81,916（archived） | 不变（无新增——生成器修复在位） |
| superseded 节点 | 0 | 0（无异常修正） |
| fact 边（杀戮尖塔） | 无 | 杀戮尖塔-[属于]->回忆 w=0.91 kind=current_state |

## 8. Top-K / FAISS / basis_pool

- topk：superseded 排除已部署（本轮无 superseded 节点产生，排除逻辑待自然触发验证）
- basis_pool：superseded 排除已部署（同上）
- faiss search：superseded 过滤已部署（epistemic 表在 refresh 时全量填充）
- 情景记忆可达性：**Activity_abr2_old 系列经历仍可被召回**（历史保留 ✓）

## 9. 性能与资源

| 指标 | 值 |
|---|---|
| RSS | 1,877MB（启动期；稳定后预计 1.5-2GB，与清理前 2.1-2.8GB 相比下降） |
| 线程 | 113 |
| 回合延迟 | 8-56s（含 LLM 调用串行链；LLM 3.7s，其余为本地计算+GIL 共享） |
| sediment 执行 | <1ms（规则分类） |
| 启动时间 | ~80s（含 185MB 图谱加载 + faiss 读取） |

## 10. 是否出现异常

| 异常 | 严重度 | 处置 |
|---|---|---|
| `json is not defined`（首启） | 低——try/except 捕获不阻断 | 已修复（补 import json + -B 重启），当前运行无此错误 |
| 分类 "plain" 未命中 current_state | 中——"已经属于"不在标记表 | 已修复（追加 "已经属于"/"变成了"/"成了"） |
| 无锁死/循环/资源增长 | — | 未观察到 |

## 11. 是否需要回滚

**不需要**。当前运行稳定，无异常修正、无递归再生成、无资源异常。如需回滚：恢复 `data/backups/20261129_abr2_deploy/` 中 5 文件 + 重启即可（dialogue_sediment.py 删除即可——生产原有文件无此模块）。

## 12. 未完成能力（ABR-2.1）

| 项 | 状态 |
|---|---|
| 复杂自然语言纠正（场景 G） | 待 LLM 抽取关系扩展 |
| 条件化规则表示法 | ABR-1 边界确认 |
| 语义级来源独立性 | 当前按 URL 近似 |
| 长期信念演化观察 | 需持续运行数天 |
| superseded 从表达材料排除 | 已部署，待自然触发验证 |

## 13. 是否值得推广到 ABR-1 的沙盒修复

**是**：ABR-1 的假设层修复（counter 独立性、supersede 撤销影响力三件套）已在沙盒验证，建议与 ABR-2 一起纳入下一次生产部署窗口。

---

## 最终回答：**ABR-2 已经真正进入生产运行。**

证据链：新 PID 加载了包含 dialogue_sediment.py 的 app.py → 真实对话触发 DialogueSediment 日志 → 生产图谱中形成了 kind=current_state 的修订事实边 → superseded 从 topk/basis/faiss 三层排除已部署 → 对话行为自然连贯。**不是沙盒测试通过或文件复制完成——是生产图谱中实际发生了由对话驱动的信念修订。**
