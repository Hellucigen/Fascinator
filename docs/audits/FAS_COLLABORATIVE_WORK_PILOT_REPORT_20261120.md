# FAS_COLLABORATIVE_WORK_PILOT_REPORT_20261120.md
## Collaborative Work Pilot——隔离协作验证报告

**日期**：2026-11-20　**性质**：全隔离 Mock 协作验证（零生产写入、零 LLM、零外部网络）
**新增**：`tests/test_collab_pilot.py`（30 断言全绿）+ 两处最小修复

---

## 1. 当前实现状态（实际源码核对，2026-11-20）

| 组件 | 位置 | 状态 |
|---|---|---|
| CollaborationBridge | `collab_bridge.py`（341 行） | ✓ REST 客户端 + Bridge 层（M0/M0.5） |
| AgentTaskEnv | `FAS-Cognitive/agent_env.py`（171 行） | ✓ TaskLoop 可核验环境适配器 |
| taskloop 骨架 | `FAS-Cognitive/taskloop.py`（473 行） | ✓ STRIPS 规划+观测核验+台账 |
| 宿主粘合 | `FAS-Cognitive/taskloop_host.py`（629 行） | ✓ handle/propose_goal/idle_step/drain_queue |
| 终态经验写回 | `app.py:9570 _tl_on_terminal` | ✓ task_outcome + collab_experience（M1） |
| 评价器 | `FAS-Cognitive/collab_eval.py`（161 行） | ✓ 规则评价（M1） |
| 用户审批 | taskloop_host.handle（批准/取消/继续正则）+ approve 分支 pending_approval | ✓ 已由源码确认 |
| 生活循环接线 | app.py `_tl_idle_tick`/`_tl_proposals_tick`/`_tl_propose_from_living` | ✓ 已由源码确认 |
| 生产开关 | `config.taskloop.enabled` 默认 False，grep 确认 config 无 taskloop 键 | **生产从未开启** |

**环境**：OpenHands 未安装、Docker 未安装、无独立 LLM 配置——**与 M0.5 报告一致，无差异**。

## 2. 隔离环境

- `tempfile.mkdtemp("collab_pilot_*")`：index_path/ledger_path/queue_path 全部 tmp
- 认知图：内存 KnowledgeGraph（每场景独立实例）
- Mock Agent Server：ThreadingHTTPServer @ 127.0.0.1 随机端口（真 HTTP 栈，可编程完成时机/失败模式/回复文本）
- 日志：logger 捕获于测试内
- 结束销毁：`shutil.rmtree(PILOT)`（Z 断言确认；生产 `data/` 全程零触碰——本轮全程未读写 `data/taskloop_tasks.json`）

## 3. 测试结果（30/30 全绿，逐场景）

### A 正常协作（9 断言）——全链真实入口
A1 Haru 提案（propose_goal+expected）→ pending_approval ✓；A2 expected.origin=haru ✓；A3 用户「批准任务」（handle 真实对话入口）→ active ✓；A4a idle 第一步=submit（OpenHands 会话真实创建）✓；A4 TaskLoop 驱动至 COMPLETED ✓；A5 **completed 仅在全目标观测核验后写入**（台账 steps_log 全 verified）✓；A6-A9 **真实 `_tl_on_terminal` 链**（ast 提取执行，非 import app）→ collab_experience 落图 → 评价 success → 按目标检索命中 ✓

### B Agent 虚报成功（4 断言）
Agent 回复 "All tests passed."，任务说"运行测试验证"→ **不判 success**（B2）→ unverifiable 点名"无独立测试证据"（B3）→ 经验节点保留声明/证据区别（B4）。**发现并修复规则缺陷**：原评价器存在"措辞豁免"（响应含 "test" 子串即视为有测试证据）——'tests passed' 恰好触发，**已移除**：测试/验证类预期的内容级验证一律 unverifiable（任务书字面纪律的严格实现）。

### C 部分完成（4 断言）
await 轮询超时→verify_miss→REPLAN→step_cap → PARTIAL ✓；评价 partial + continue_needed ✓；未写成全部成功 ✓

### D 执行失败（3 断言）
fail_mode → 观测不通过 → 台账留痕（verify_misses/invalid_actions>0）✓；评价 failed + "原因在执行侧，我的预期本身还需要重新检查"（区分执行失败与预期不合理）✓；失败经验可追溯落图（verdict=failed）✓

### E 中断与恢复（3 断言）——**实际恢复链路**
中断点状态持久化（env_state 含 conversation_id）→ **模拟进程重建**（全新 ctx/图，仅复制 index+ledger 文件）→ `handle("继续任务")` → taskloop_host._rebuild_env 从宿主配置重建 client → 台账目标一致性校验通过 → 重新查询 Agent 状态 → completed ✓

### F 经验影响后续判断（5 断言，含负对照）
第一次工作（检查模块X测试覆盖）→ Agent 报告"2 个函数无单元测试"→ 经验落图（finding 字段）✓；第二次相关目标（为模块X补测试）→ **调用方主动检索**命中第一次经验 → expected.limits 携带"已知问题：模块X 有 2 个函数无单元测试"（有依据的变化）✓；**负对照 F4**：不检索时构造的 expected 不含该教训——**如实呈现：当前架构"检索→利用"通道可用，但"自动触发检索→影响新目标"的机制不存在**（propose_goal 的 expected 由调用方构造，认知层无自动检索注入）。未人为修改测试输入制造成功。

## 4. 协作闭环评价

| 环节 | 判定 | 证据 |
|---|---|---|
| 事前预期 | **成立**（Mock） | A1/A2/F5：expected 随候选登记，origin 区分 |
| 用户审批 | **成立**（Mock，宿主真实入口） | A3：handle("批准任务")→active；未批准不执行（propose 只进 pending_approval） |
| 外部执行 | Mock：**成立**；真实：**未验证**（条件缺） | A4a/A-C/D：真 HTTP 栈全生命周期 |
| 执行观察 | **成立**（Mock） | TaskLoop 每步重观测核验（回执≠变化） |
| 结果评价 | **成立**（Mock） | B（unverified）/C（partial）/D（failed 区分执行侧）/A（success） |
| 经验写入 | **成立**（Mock，真实 _tl_on_terminal 链） | A7/D3：collab_experience+task_outcome 双节点+连边 |
| 经验检索 | **成立**（Mock） | A9/E4/E5：目标关键词命中+上下文完整恢复 |
| 经验影响后续判断 | **部分成立**（Mock） | F3：**调用方主动检索时**expected 携带教训（利用通道可用）；F4 负对照：**自动触发机制缺失** |

## 5. Mock 与真实环境边界

- **仅 Mock 验证**：全部 A-F 场景（Mock Agent Server，真 HTTP 栈但服务器内容为桩）
- **真实 OpenHands**：**零验证**——条件缺失（未安装/Docker 无/LLM key 未批）与 M0.5 报告一致，本轮未新增任何安装或配置。1.62.0 wheel 字段核对（M0.5）仍是唯一的真实形状依据
- **真实 LLM**：零调用——parse_goal 的 goal_parse 与评价均为规则/stub

## 6. 遗留问题（按重要程度）

1. **经验→判断的自动触发缺失**（F4 负对照）：Haru 构造新目标预期时不会自动检索过往协作经验——需要"expected 构造前自动检索相关 collab_experience 并注入"的接线（M2，一次图形检索+文本注入，量小但涉及表达/提案调用方，本轮边界内不做）
2. **真实 OpenHands 端到端未验证**（条件见 M0.5 §10）
3. 评价器为规则近似——语义级预期对照（"改进是否真的提升召回"）需 LLM（M2）
4. parse_goal 对 agent 域谓词的 LLM 生成未验证（需一次受批 LLM 调用）

## 7. 下一步建议（最小）

1. **M2 最小接线**：propose_goal 调用方（委提案构造处）前置一次图检索（collab_experience 按主题命中）→ 命中则自动把 finding/limits 注入 expected.limits——把 F 场景的"调用方显式检索"变成自动行为（~30 行）
2. 真机验证获批后：装 openhands-agent-server 1.62.0 → 隔离冒烟（M0.5 §10 清单）
3. `taskloop.enabled` 生产开启为用户决策项——建议先开 files/agent 两域观察

## 8. 本轮修复清单（试点发现的最小补丁）

| # | 缺陷 | 修复 |
|---|---|---|
| 1 | **TaskLoop 构造从不传 config**——step_cap/verify_retry_cap 等配置静默无效（6 处构造点全裸默认；R4 同型"配置存在但不生效"） | 全部 6 处补 `config=ctx["config"]` |
| 2 | 用户祈使直起步的 agent 任务缺 brief（approve 分支才有注入） | _start_new_task 对称注入 brief=parse_input |
| 3 | 评价器"措辞豁免"漏洞（'tests passed' 被当测试证据） | 移除——测试类预期一律 unverifiable |
| 4 | AgentTaskEnv.restore 落默认端口（连接信息不持久化） | restore 支持宿主注入 client（_rebuild_env 从 ctx 配置构造；api_key 不入 env_state） |

修复后回归：taskloop_loop 52/52、agent_env 18/18、collab_bridge 31/31、collab_work_m1 24/24、exception_observability 14/14、thought_lifecycle_sim 11/11——**全部全绿**。
