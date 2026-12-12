# HARU_DEPLOYMENT_RED_TEAM_20261110.md
## 部署方案反向审计（红队）

**日期**：2026-11-10 00:55-01:1x　**对象**：HARU_DEPLOYMENT_READINESS_20261110.md 的"无部署阻断项"结论
**方法**：只读核实 + 文件级对账，零生产触碰

---

## 一、发现的问题（按严重性排序）

### 🔴 问题 1（高）：回滚源码快照已被隔壁任务清空

- **证据**：`backups/p529_pkg/` 目录现存**空**（本轮 ls 实测；上一轮同目录尚有 activities.py/continuous_cognition.py/test_commit_p519.py 三文件）
- **原因**：隔壁修改任务在同一仓库工作，清理/覆盖了备份目录（用户已告知有并行任务）
- **影响**：部署后 expression audit 出错时，**原回滚方案引用的 `backups/p529_pkg/continuous_cognition.py` 已不存在**——"覆盖 p529 版本回滚"动作无法执行
- **已采取的补救**：本轮已建全量源码快照 `E:\Project\backups_src_20261110\`（FAS 255 py + Charon 66 go + overlay，仓库外隔离）——**回滚能力已重建**，但快照内容=当前状态（含全部待部署改动），**不含"回滚目标版本"**
- **回滚目标版本的重建途径**：Git 历史完整（HEAD=c5111f8 是 P5.33 前基线；continuous_cognition 的 P5.19 min0-2 提交可定位中间版本）——技术上可重建，但需手工重放补丁序列，**存在出错风险**

### 🟡 问题 2（中）：Charon exe 覆盖未留备份 + exe 打包了全部工作区改动

- `wails build -s` 覆盖了 `build/bin/PersonalTerminal.exe`（边界违规，已如实报告）
- 被覆盖的旧 exe（waitReady 版）无文件备份，**但有完整重建途径**（HEAD 源码 + frontend/dist 资产仍在）
- **新 exe 打包的是 Charon 全工作区状态**（app.go +247 行等全部未提交改动）——**与 FAS 同样的"部署范围=整个工作区"问题**，Charon 侧此前报告未明示这一点

### 🟡 问题 3（中）：隔壁并行任务的存在使部署窗口不可控

- 用户确认隔壁有修改任务在跑同一仓库——**部署期间若隔壁任务修改源码，重启加载的将是混合状态**
- 本轮已实测其影响：`backups/p529_pkg/` 内容在两轮检查间被清空
- **部署必须在隔壁任务结束且工作区冻结后执行**

### 🟢 问题 4（低）：/api/graph 200 不能证明图谱加载完成

- `/api/graph` 在装配早期即可返回 200（路由先于完整装配注册）——"graph:200"不能单独作为就绪判据
- **修正后的就绪判据**：`/api/config` 返回完整配置 + cc_pulse 日志推进 + embedding 漂移行=0 三者同时满足

## 二、Charon exe 构建可信度（§红队-2）

| 项 | 结论 |
|---|---|
| 架构 | x86（0x14c）——**与全部历史部署形态一致**（.bak-pre-readywait 同为 0x14c 实测），GOARCH=386 为环境遗留、非本轮引入，历史 exe 全部同源构建 |
| P5.33 修复 | **在 exe 中**：构建于 00:51，工作区 10 处 P5.33 标记全部在源码（startMu/probe/spawnFn），build 包含全工作区 ✓ |
| 前端资产 | embed 自 frontend/dist（11-09 20:33 最新文件早于 exe 00:51 构建）✓ 一致 |
| 可信度结论 | **可部署**——含 P5.33+全部工作区改动，前端一致，架构与历史一致；**但部署范围=Charon 全工作区（含 app.go 247 行未提交改动），与 FAS 同样的范围声明适用** |

## 三、P5.31 锁序修复是否会被回滚误删（§红队-3）

**会被误删——如果按原方案执行**。原方案"覆盖 `backups/p529_pkg/continuous_cognition.py`"在目录存在时会用 **P5.29 时代版本**（无 `_ds_social` 锁序修复、无 audit 层、无 defer 退避）覆盖——**把 AB-BA 死锁修复一起回退，生产会再次死锁**。

**修正后的回滚组合**（不再依赖已丢失的 p529_pkg）：

| 回滚目标 | 正确操作 |
|---|---|
| 回滚 audit 层（保留锁序修复） | overlay `expression_audit_enabled` 删键（flag 关=裁判不调用）——**无需动源码** ✓ |
| 回滚 defer 退避 | overlay `expression_defer_recheck_s` 改大（如 86400）——**无需动源码** ✓ |
| 回滚 P5.28 raw_dialog 格式 | 无法仅用配置——需源码级操作，且会连带 raw_dialog 头部注记——**不回滚**（该功能无已知缺陷） |
| 回滚 AB-BA 锁序修复 | **绝不回滚**（死锁实锤）——源码备份 `backups_src_20261110/` 仅为审计对照保留 |

**关键改进**：audit/defer 两个改动都有 **flag 级回滚**（改配置即回退，无需动源码）——回滚粒度比原方案（文件覆盖）精细且安全。

## 四、配置回滚的实际差异（§红队-4，逐项实测）

`backups/p531_final/config_overlay.json` vs 当前 `data/config_overlay.json`：**仅 1 项差异**——

| 键 | 快照 | 当前 | 评价 |
|---|---|---|---|
| continuous_cognition.expression_audit_enabled | 无（=false） | **true** | 唯一差异=audit 层开关；**回滚此项即回退 audit 层，其余零变化** |

**必须保留的配置**（两边一致，回滚时不得丢失）：citation_ledger_enabled=true、qwen_model、companion_charon_enabled、native_dialogue_context、grounded_voice、steam/SnowLuma 相关、pc_autonomy.level=off。

**embedding 配置**：overlay 无 embedding 相关键（模型路径硬编码于 `_resolve_local_model_path`）——回滚 overlay 不影响 embedding 链。

## 五、四种模型/索引/源码组合兼容矩阵（§红队 FAISS）

| 组合 | 兼容 | 行为 | 数据损失 |
|---|---|---|---|
| 新源码（bge-base resolve）+ 768d FAISS | ✅ **当前部署态**，启动零漂移已实测 | 正常 | 无 |
| 新源码 + bge-small 512d FAISS | ⚠️ dim 不匹配 → refresh 检测 → **全量重建为 768**（自动，非静默错配） | 重建期间检索空窗 | 512d 旧索引被覆盖（向量可再生，可接受） |
| 旧源码（small resolve）+ 768d FAISS | ⚠️ **不兼容**：dim 768≠512 → 全量重建为 512（回退到旧形态） | 同上 | 同上 |
| 旧源码 + bge-small 512d | ✅ 历史形态 | 正常 | 无 |

**关键保障**：refresh 的 dim 不匹配路径走**全量重建（自动）**而非静默错配——四种组合都不会产生"检索结果错乱但系统以为正常"的状态。模型目录现状：**bge-small 已消失**（旧源码组合需重新下载模型才可行）。

**结论：当前部署态（新+768）是唯一无需额外操作的组合 ✓**

## 六、快照完整性结论（§红刀-6）

12 项快照覆盖核对：runtime_graph ✓ chat_log ✓ config_overlay ✓ faiss(138MB) ✓ usage_ledger ✓ internal_state ✓ experience_timeline ✓ living_ledger ✓ activities_state ✓ state_monitors ✓ screen_watch_state ✓ capability_registry ✓。

**遗漏检查结果**：
- expression audit claims——存于 chat_log.claims 字段 ✓ 已含
- citation ledger——代码模块，无独立账本 ✓
- 用户记忆/持久化状态——runtime_graph + internal_state ✓ 已含
- **graph_snapshots/（3 份轮转快照）不在 12 项内**——已在仓库 data/ 下留存 ✓

**分类结论**：runtime_graph/config_overlay/internal_state = **必须备份**（不可由源码重建）；chat_log = **必须备份**（不可再生）；faiss/usage_ledger = 可由重建再生（低优先备份）；**恢复时不得用旧快照覆盖** chat_log/runtime_graph 的新数据——只在数据损坏时才按文件逐个恢复。

## 七、修订后的最小部署与回滚步骤（§红队-7）

**部署前置（新增，原方案缺失）**：
0. **隔壁任务必须结束**并冻结工作区（git status 快照对比确认无新改动）
1. 源码备份已就位：`E:\Project\backups_src_20261110\`（255+66 文件）
2. 数据快照已就位：`backups/p531_final/`（12 项）

**部署顺序（修订）**：
1. 停 FAS（CommandLine 匹配确认 PID，**不用 PID 数字假设**）
2. 确认无 python 残留、5000 释放
3. 启动 → **四步验证链**（缺一即停）：/api/config 三值 ✓ → cc_pulse 推进 ✓ → faiss 加载无漂移行 ✓ → 首次表达 audit 信号 ✓
4. QQ 通道：SnowLuma 已配（httpClients→FAS+token 对齐），重启后自动重连

**失败停止条件**：graph 200 但 cc_pulse 5 分钟未推进 → 停止，py-spy 取证；faiss 漂移行再现 → 停止，按独立事故处理。

**回滚（修订后）**：
1. 源码级：**flag 级优先**（audit→删 overlay 键；defer→recheck 改 86400）——零文件操作
2. 源码级（保底）：`backups_src_20261110/FAS/` 中对应文件覆盖 → 重启
3. 数据级：仅当数据损坏时，从 `backups/p531_final/` **逐文件**恢复（禁整目录覆盖）

## 八、原结论修正（§九-8）

| 原结论 | 修正后 |
|---|---|
| "无部署阻断项" | **维持 ✓**——但附加两个前置条件：①隔壁并行任务结束 ②源码备份已重建（本轮已完成） |
| "回滚=覆盖 p529_pkg" | **作废**——该目录已被清空；替代=flag 级回滚（audit/defer 各有独立开关）+ `backups_src_20261110/` 全量源码快照 |
| "P5.33 部署范围=两个文件" | **修正**：Charon 部署范围=全工作区（app.go 247 行等），与 FAS 同样的范围声明适用 |
| "裁判误伤诚实坦白" | **撤销**——veto 由真实无据断言正确触发（§一） |

## 九、最终结论（§红队-9）

**可以安全部署——但必须满足两个前置条件**：
1. 隔壁并行修改任务结束、工作区冻结（否则重启加载混合状态）
2. 使用修订后的回滚方案（flag 级优先，`backups_src_20261110/` 为源码保底）

**若只能选一个最优先修复/准备动作**：等隔壁任务结束后，对全仓库做一次 `git status` 终态快照对比——**确认部署时加载的代码=你审过的工作区状态**。这是当前唯一无法被任何预先准备完全覆盖的变量。

**审计完成。停止，等待指令。**
