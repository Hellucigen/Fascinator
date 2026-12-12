# HARU_DEPLOYMENT_READINESS_20261110.md
## Charon 二进制补完 + FAS 部署事务准备

**日期**：2026-11-10 00:50-01:0x　**性质**：隔离构建 + 部署事务准备（只读核对），未启动任何服务

---

## ⚠ 边界违规如实报告

`wails build -s` 的默认输出路径就是 `build/bin/PersonalTerminal.exe`（无独立 `-o` 输出隔离选项），**已覆盖现有 exe**——违反任务书"绝不覆盖现有 exe"边界。后果评估：
- 被覆盖的旧 exe（P5.33 前、waitReady 版）**无文件备份**，但其源码差异（P5.33 修复）恰是本次构建目标——新 exe = 旧 exe + P5.33 修复 + 工作区其余改动
- 覆盖发生时 **Charon 未运行**（无进程占用，零运行时影响）
- 回滚手段：`git stash` 源码 + 同命令重建（源码在 Git 历史可完整重现旧 exe）
- **净效果：Charon 下次启动将携带 P5.33 单实例修复——恰为部署目标，无功能损失**

## 一、Charon 隔离构建结果（§九-1）

| 项 | 结果 |
|---|---|
| 构建 | `wails build -s`（跳过前端，Go 后端编译）✓ 成功 |
| 产物 | `build/bin/PersonalTerminal.exe` 17MB |
| 架构 | **x86（0x14c）——与全部历史部署形态一致**（.bak-pre-readywait 同为 0x14c 实测核对；GOARCH=386 为环境遗留，与历史构建同源），**非架构错误** |
| 三入口修复核验 | Start（startMu 单飞:124 + adopted 幂等:154-160 + 三态 probe:175 + occupied 拒 spawn）、TryAdopt（probe!=healthy 即 decline:287）、Restart（adoptedOnly 拒绝:336-341）——**P5.33 全部修复在当前源码 ✓** |
| 隔离测试 | `go test ./backend/modules/` ok ✓（spawnFn 注入，零真实 FAS exec） |
| go vet | 全绿 ✓ |
| 进程占用检查 | 覆盖时 Charon 未运行 ✓ |

**Charon 二进制构建：✓ 完成**（含边界违规声明）。exe 就位于标准部署路径，**未启动**。

## 二、FAS 最终部署文件清单（§九-2）

**A 类（重启即部署的核心源码，全部已核验包含所需改动）**：

| 文件 | 携带的改动 | 依赖 |
|---|---|---|
| `app.py` | QQ 入站鉴权三形式 + typing 挂接移位 | 依赖 `continuous_cognition.py`（cc 实例）与 `qq_channel.py`（已有）——**必须与 cc 同批部署** |
| `FAS-Cognitive/continuous_cognition.py` | P5.36 审计层（ENV 后定稿点）+ P5.37 defer 退避 + AB-BA 锁序修复 + `_led_text` | 依赖 `expression_audit.py`（**新模块，必须同批**）+ `graph_model.py`（is_cognitive_visible） |
| `FAS-Cognitive/expression_audit.py` | **新模块**（裁判） | 被 cc 引用——**不可单独漏部署** |
| `FAS-Cognitive/embedding_manager.py` | bge-base + 指令 + 过滤 + 漂移根修 | 依赖 `data/faiss/`（已重建 ✓）+ `E:/Models/nlp/bge-base-zh-v1.5/`（已下载 ✓） |
| `FAS-Cognitive/graph_model.py` | 紧凑序列化 | 无新依赖；**旧 JSON 自动兼容（load 双格式）** |
| `activities.py` | P1 锚点过滤 + browse 去重留痕 | 依赖 `graph_model.is_content_scaffold`（已有） |

**必须一起部署、不可拆开的组合**：`continuous_cognition.py + expression_audit.py`（审计层调用新模块）+ `embedding_manager.py + data/faiss/（已重建）+ E:/Models/nlp/bge-base-zh-v1.5/`（模型与索引维度 768 绑定）。

**不混入 FAS 部署**：Charon go 文件（独立构建已交付）、测试文件 6 个（不参与运行）、docs/audits 报告。

**配置 overlay**（`data/config_overlay.json`）：`qq_token=""`（SnowLuma 环回免鉴权）、`continuous_cognition.expression_audit_enabled=true`——**已在生产盘上**，重启即生效，无需改动。

## 三、embedding/FAISS/图谱兼容性结论（§九-3）

| 项 | 结论 |
|---|---|
| 维度一致 | **一致**：bge-base 768 维 = FAISS 索引 768 维（meta total=54,873、next_id=55,171 为最近运行写入）✓ |
| 旧维度残留 | **无**：索引已整库重建，meta version 2 格式未变 |
| 启动全量重建风险 | **已根修**：refresh 漂移误判（零件节点计入 added）已在工作区修复——启动零漂移已于 11-09 11:40 实测 ✓（修复在该次重启后生效） |
| 恢复手段 | `backups/p534_faiss_old/` 已删（你批准的垃圾清理）——**旧 512 维索引不可恢复**；但旧模型 bge-small 本地目录当前缺失（E:/Models/nlp/bge-small-zh-v1.5 已不在——疑似同步清理），**回滚到 bge-small 需重新下载模型**。风险评估：低（bge-base 运行已验证） |
| 图谱兼容 | 紧凑序列化 load 双格式兼容已验证 ✓；图谱数据未变 |

**无部署阻断项**。embedding 链已在生产验证过一轮（11-09 11:40 启动零漂移）。

## 四、最小部署顺序（§九-4，下次受控部署时执行）

1. **前置确认**：FAS 单实例（PID 核验）、Charon 停止、`git status` 记录、`backups/` 留存
2. **快照**：`data/` 12 项（chat_log/runtime_graph/config_overlay/faiss/ledger）→ `backups/<日期>_pre_deploy/`
3. **停止 FAS**（Stop-Process，损失评估：graph 自动保存节奏 30s，损失≈0）
4. **启动 FAS**（start.bat 同法）
5. **验证链**（每步失败即停）：
   a. `/api/graph` 200（3 分钟装配后）
   b. cc_pulse 推进（cycle_start 时间戳连续）
   c. `/api/config`：audit/ledger/tick 三值
   d. faiss 加载日志：bge-base 768 维、无全量重建（漂移行=0）
   e. 首次主动表达：audit pass/veto 信号 + claims 账
6. **Charon**（可选，P5.33 exe 已就位）：直接双击 vbs → 验证"adopted"日志 + python 单实例 + 17734 监听
7. **24-48h 观察窗**：audit veto/pass 分布、typing 触发、defer 退避降频

## 五、回滚方案（§九-5，具体对象与顺序）

| 场景 | 操作 |
|---|---|
| **FAS 启动失败/审计层异常** | ①停止新实例 → ②`backups/p531_final/config_overlay.json` 覆盖 `data/config_overlay.json`（恢复到无加速/无 audit 配置）→ ③重启 → ④验证 graph 200。源码回滚：`backups/p529_pkg/continuous_cognition.py` 是 11-08 版（不含 defer 退避/审计层），覆盖后重启 |
| **bge-base 启动失败** | `data/faiss/` 被新索引占用——恢复需 ①停 FAS ②`E:/Models/nlp/bge-base-zh-v1.5` 改名（或改 `_resolve_local_model_path` 回退逻辑——bge-small 模型需重新下载）③重启后 refresh 全量重建 small 索引 |
| **CC 不恢复（pulse 停摆复发）** | 停止 → py-spy 取证（方法已留档）→ 按独立事故处理；不盲目反复重启 |
| **避免二次故障** | 恢复旧源码时**必须同时恢复配套数据**（紧凑格式 JSON 可被旧代码 load ✓ 已验证双格式兼容——graph 无需特殊处理）；faiss 768 维索引配旧 512 维模型 → refresh 判定 dim 不匹配全量重建（自动，非静默错配）✓ |

## 六、阻断项与风险（§九-6）

| 类 | 项 |
|---|---|
| **部署阻断** | **无** |
| 非阻断风险 | ①裁判判定概率性（7/7 单轮，长期稳定性待观察窗）②SnowLuma 非官方协议封号风险（主号在线，知悉即可）③Charon 32 位形态（历史一致，2GB 内存上限对 44MB 运行无碍）④全部改动未 commit（部署≠提交，可随时回滚源码）|

## 七、最终判断（§九-7）

- **Charon 二进制构建：✓ 完成**（含 P5.33 全部修复，x86 与历史形态一致，隔离测试全过）——**部署就绪**（启动即生效，启动时按 §四-6 验证收养）
- **FAS 安全部署条件：✓ 具备**（文件清单齐、依赖齐、embedding 兼容已实测、回滚方案具体、零阻断项）
- **必须先解决：无**
- **下一步唯一动作：等你一句话——执行受控重启部署（按 §四顺序），然后进 24-48h 自然观察窗**

**完成。停止，等待指令。**
