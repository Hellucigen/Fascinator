# HARU_P0_P4_DEPLOYMENT_READINESS_20261115.md
## P0–P4 统一部署就绪审计

**日期**：2026-11-15　**性质**：只读部署审计（FAS/Charon/SnowLuma 全停）
**结论**：**部署就绪，可进入统一重启窗口**

---

## 1. 当前生产 PID 与版本差异

| 项 | 状态 |
|---|---|
| FAS 进程 | **0**（已停止——B/C2 手术后未拉回） |
| Charon 进程 | **0** |
| SnowLuma 进程 | **0** |
| 图谱文件 | runtime_graph.json 9,983 节点，最后写入 01:47 |
| 工作区 | 170 文件未提交（多会话混合），git diff 37 文件 +2247/-197 |

**版本差异**：生产最后运行的代码 = 11-13 之前的版本（不含发酵/桥/沉淀/治理/时间桶重构等）。工作区已包含 P0–P4 全部改动。**重启后全部生效**。

## 2. 部署文件清单（本轮认知发展闭环）

| 类别 | 文件 | 状态 |
|---|---|---|
| **新增模块** | thought_fermentation.py, belief_revision.py, cross_integrate.py, knowledge_intake.py | 未跟踪→需加 |
| **修改核心** | continuous_cognition.py, browse_memory.py, projects.py, app.py, graph_model.py, time_chain.py, embedding_manager.py, activities.py | 已修改 |
| **新增测试** | test_thought_fermentation/lifecycle_sim/cognitive_expression_bridge/belief_revision/belief_revision_p2/cross_integrate/conf_unification/citation_strip/sediment_facts/browse_intake/self_ref_eligibility/closed_loop_p4 (12 文件) | 未跟踪 |
| **配置** | config_overlay.json（无需修改——已有键兼容） | 不动 |

## 3. 导入链与活动注册（实测）

- 全部 6 新模块导入 ✓ 零错误
- activities 注册 **16 活动**（含 7 新活动：digest/n2/wiki/track/intake/sediment/cross_relate）
- 编译全过、pyflakes 零未定义

## 4. 数据兼容性

| 项 | 结论 |
|---|---|
| 旧 conf 账残留 | **0** → 无需迁移 |
| 旧毫秒时间锚 | **0** → 无需迁移（已粗化为 184 日×时段桶） |
| PTCG 存量 | **0**（C2 已出库到查询存储） |
| graph_schema | 兼容（Node/Edge 序列化不变） |
| 启动时迁移 | **不需要**——conf 迁移函数已挂夜间批开头（幂等，当前 0 存量=毫秒级无操作） |
| 隐式写入 | **无**——所有新代码只通过已有 kg.add_node/add_edge/_note_experience 写入 |

## 5. 启动后预期行为

1. FAS 启动 → 加载 9,983 节点 → 16 活动注册 → cc 脉冲启动
2. 夜间批依次触发：intake（治理）→ sediment（事实沉淀）→ cross_relate（关系发现）→ digest（晨报）→ n2/wiki（持续项目）
3. 发酵系统：每拍 1/4 意图轮转推进（Delta 七类识别）
4. P1 桥：EXPRESSED 思想真发展 → reopen 重入候选
5. P2 修订：sediment 事实冲突 → 证据加权 → 版本化修订
6. 引用剥离：[E\d] 记号不再外显进聊天文本
7. QQ 通道：SnowLuma→FAS 自动恢复（WebUI 启用实例）

## 6. 风险与回滚

| 风险 | 等级 | 缓解 |
|---|---|---|
| 发酵系统首次生产运行 | 中 |Delta/状态机已 19+11+19 断言验证；生产观察窗关注 |
| cross_relate 首次生产运行 | 低 | 限量防爆炸（8 概念×3 候选）；候选边独立 relation 不污染事实面 |
| 引用剥离边界 | 低 | 只剥 [E\d] 正则匹配，不误伤其他文本 |
| 沉淀哨兵条件化 | 低 | 零抽取不盖哨兵；幂等由 evidence 集合保证 |

**回滚方案**：
1. 停 FAS（CommandLine 匹配确认 PID）
2. `data/backups/` 里最近备份 runtime_graph.json 覆盖回来
3. 恢复 config_overlay.json 到部署前
4. 重启 FAS → 验证 graph 200 + 脉冲推进

## 7. 统一重启窗口操作清单

1. **备份**：runtime_graph.json + config_overlay.json → data/backups/
2. **启动 FAS**（python -X utf8 app.py）→ 等装配 3-4 分钟 → graph 200
3. **验证链**：
   a. /api/graph 200
   b. cc_pulse 推进（cognition.jsonl cycle_start）
   c. /api/config：audit=True, ledger=True, 16 活动注册
   d. runtime.log 无 ImportError/Traceback
4. **启动 Charon**（vbs）→ 验证收养（FAS 保持 1 实例）
5. **启动 SnowLuma**（node index.mjs）→ WebUI 启用实例
6. **QQ 发一条消息** → 验证 input_received + 回复 + 审计链
7. **观察窗**：发酵转移/reopen 频率/sediment 升级/P3 候选→verified 产出

## 8. 结论

**部署就绪 ✓**——全部代码已实现+已测试，生产数据兼容已确认，导入链完整，无启动时迁移需求。可以进入统一重启窗口。
