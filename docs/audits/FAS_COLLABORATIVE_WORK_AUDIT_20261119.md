# FAS_COLLABORATIVE_WORK_AUDIT_20261119.md
## Haru 共同工作能力审计与最小实现方案

**日期**：2026-11-19（审计）→ 2026-11-20（垂直切片实施完成）
**性质**：源码级审计（逐处行号核对，不依赖既有报告）+ 垂直切片实施
**核心问题**：为什么现有认知、自主性、记忆、表达和外部执行能力，尚未形成一个完整的共同工作主体？

---

## 0. 结论先行（直接回答）

**Haru 不能共同工作的真正原因只有一条：任务闭环骨架（taskloop）与外部执行能力（CollaborationBridge/OpenHands）之间缺一个适配器——taskloop 的谓词路由表里没有 `agent` 域。其余"共同工作"所需的机制全部已在源码中存在且部分已有真实调用。本报告实施了这个适配器（垂直切片），真实 TaskLoop 步进循环已能驱动 Mock OpenHands 完成完整生命周期并经观测核验到达 COMPLETED（18/18 断言）。**

**最重要的三个阻塞点**（按序）：
1. **taskloop ↔ Bridge 接线缺口**——已在本轮修复（`agent_env.py` + taskloop_host 三处接线）
2. **taskloop.enabled 默认 False**——整个任务闭环（含新 agent 域）从未在生产开启过，"共同工作"能力存在但处于关闭状态。这是**用户决策项**不是工程项（开启=Haru 获得真实执行入口，需要用户明确授权）
3. **真实 OpenHands Server 未验证**（M0.5 待批准：环境未装、Docker 缺、LLM key 未批）——Mock 全链已证，真实联通待条件

---

## 1. 七子系统源码审计结果

### 1.1 Cognitive Graph——工作目标表示（已实现，复用判定：是）

| 机制 | 源码位置 | 判定 |
|---|---|---|
| CI（communication_intention）节点：goal/dialogue_act/reply_goal 字段 | `continuous_cognition.py:1007-1008, 1063, 2033` | 已实现且有真实调用——但 goal 语义是**对话性**（follow_up/passive/information_seeking），不是工作任务 |
| CI 生命周期状态机 | `continuous_cognition.py:50-57`（forming/ready/expressed/paused/discarded…） | 已实现——表达生命周期，非工作生命周期 |
| 激活检索工作上下文 | `diffusion_engine` get_topk / `_browse_seed` 三层 | 已实现——任意图节点可被检索（task_outcome 节点同样可检） |
| **工作状态节点** | `app.py:9491 _tl_on_terminal` → `Task_<status>_<ts>` 节点（type="task_outcome"，graph_space=episodic，数字全部来自台账） | 已实现且有真实调用（turn/队列/idle 三路径共用）——**工作结果已经有图上户口** |
| task 谓词/计划表示 | `FAS-Cognitive/taskloop.py`（TaskLoop 台账：goals 谓词集/steps_log/decisions/op_stats/拉黑） | 已实现——**任务计划与执行证据的完整台账**（json_store 原子写） |

### 1.2 Desires / Intentions → 工作目标（已有真实调用链）

| 机制 | 位置 | 判定 |
|---|---|---|
| CI 产生/衰减/恢复 | `continuous_cognition.py` 脉冲轮转 + 衰减 + reopen（P1 桥） | 已实现且有真实调用 |
| **意图→任务候选** | `taskloop_host.py:426 propose_goal(ctx, utterance, source="haru")`：自主模块提交候选→**同一条**解析/校验/路由管线→pending_approval，**未经用户批准绝不执行** | 已实现且有真实调用（app.py:9487 `_tl_propose_from_living`：生活循环完成的调研→写成 workspace/inbox 笔记→提出"归档笔记"的可核验任务；每条 done 活动只提议一次） |
| 意图→行动真实调用链 | `taskloop.py TaskLoop.step()`（live snapshot→差距→回归式规划→至多一步→执行→**重观测核验**→记证据）| 已实现——STRIPS 风格可核验闭环 |

### 1.3 Living Loop（已有接线，默认关闭）

| 机制 | 位置 | 判定 |
|---|---|---|
| 任务闭环宿主节拍 | `app.py:9420 _tl_idle_tick`（context-poller 线程内）：候选→批准流→idle 步进 | 已实现且有真实调用（poller 常驻） |
| 感知未完成工作 | `taskloop_host.idle_step`：FIFO 取最早 active 任务推一步；busy 让位；autopilot 关时仅跑 approved_by_user | 已实现 |
| 工作进展影响认知 | `_tl_on_terminal` → 图节点 + `_proactive_share` 主动分享（终态才发，频率天然有界） | 已实现且有真实调用 |
| 状态与循环连接 | `handle()` 进 process_nlp 门控（app.py:5842）；异步队列 `drain_queue`；外部提案文件队列 `_tl_proposals_tick`（任何模块可投候选） | 已实现 |
| **总开关** | `config.taskloop.enabled` **默认 False** | **从未在生产开启**——这是"能力存在但未工作"的直接原因之一 |

### 1.4 Expression（主动发起/判断表达已具备）

| 机制 | 位置 | 判定 |
|---|---|---|
| 主动提出工作建议 | `propose_goal` 返回话术"我想试个任务：…说「批准任务」我就开始" → `_proactive_share` 投递 | 已实现且有真实调用 |
| 表达判断/质疑 | 表达管线 v2（场景/立场读数/沉默先验）+ E4 自证过滤 + 33+ 闸 | 已实现（continuous_cognition._express, 3543+） |
| 进展/阻碍时发起 | `_tl_on_terminal` 终态分享；进度查询走对话（"任务进度"正则→台账直读零 LLM 猜测） | 已实现 |
| 只响应消息？ | 否——channels 主动投递 + cc 脉冲触发 + 终态分享三路 | 已实现 |

### 1.5 Experience / Memory（部分缺口）

| 机制 | 位置 | 判定 |
|---|---|---|
| 协作经历记录 | `_note_experience`（activities.py:1688，kind 体系）+ `_tl_on_terminal` 的 task_outcome 节点 | 已实现——但 task_outcome 只含台账数字（goals_met/steps），**不含 Haru 预期与评价** |
| 预期/实际/证据区分 | taskloop 台账天然区分（goals=核验目标 / steps_log=实际 / claims_vs_evidence）；**expected（Haru 的预期）与 evaluation（Haru 的评价）无落点** | **缺口**（M1：委提案强制携带 expected，评价走表达管线） |
| 经验影响未来判断 | 图检索可达 + sediment 管线可升事实 | 已实现（通道在） |

### 1.6 Channels / External Communication

| 机制 | 位置 | 判定 |
|---|---|---|
| 向外发请求 | 三范式：sts2 ModTransport（health/state/action）/ MinecraftSession（connect→节点）/ **CollaborationBridge**（collab_bridge.py，M0） | 已实现 |
| 结果回进认知 | `_tl_on_terminal`（task 域）/ `_tl_idle_tick`→`_proactive_share`（进程内） | 已实现 |
| 一次工作全事件关联 | taskloop 台账（steps_log 全事件）+ task_id 贯穿（index/ledger/图节点/task_id 字段） | 已实现 |

### 1.7 Collaboration Bridge（M0 现状）

| 项 | 判定 |
|---|---|
| 接口与调用方式 | `collab_bridge.py`：AgentServerClient（ping/create/run/get/final_response/pause/interrupt/delete，纯标准库 urllib）+ CollaborationBridge（start_task/status/result/pause_task/interrupt_task/delete_task + 内存台账）——已在源码确认 |
| M0 测试覆盖 | `tests/test_collab_bridge.py` 31/31（Mock Server 真 HTTP 栈全生命周期 + 错误语义 + 重试纪律 + 1.62.0 真实形状样例）——已通过测试验证 |
| 真实 OpenHands Server 接入 | **未验证**——M0.5 已做 1.62.0 wheel 源码级字段核对并修复三处不兼容（execution_status/空串 response/预算参数），但环境未装（openhands 包无、Docker 无、LLM key 未批）——**记录：真实联通的缺失条件=安装批准 + 独立 LLM key + 本机无 Docker（Docker 档位需先装 Docker Desktop）** |
| Bridge 接入生命周期的入口 | **本轮实施前：不存在**（taskloop NS_ROUTER 无 agent 域）——**本轮已建**（agent_env.py + taskloop_host 三处接线） |

## 2. 四条调用链追踪

### 链 A：自主认知 → 工作目标 —— **已实现且有真实调用**
`生活循环调研完成（living_ledger done）→ _tl_propose_from_living（app.py:9487，写 inbox 笔记+提出归档任务）→ taskloop_host.propose_goal → parse_goal(LLM) → 路由校验 → pending_approval → _proactive_share 请求批准`。Haru 自主发现→结构化候选→请求授权，全链在。

### 链 B：工作目标 → 外部执行 —— **本轮前：接口齐但 agent 域缺失；本轮已接（Mock 验证）**
`用户祈使（TASKLIKE 预闸→parse_goal）或批准候选 → _route 谓词域路由 → **[缺口：agent 域]** → _build_env → TaskLoop.step 一拍一步`。本轮：`agent_env.AgentTaskEnv`（Bridge 包装为 STRIPS 可核验环境：submit/await 两算子 + agent:submitted/responded 两谓词 + 实时观测真值化）+ taskloop_host NS_ROUTER/_build_env/_rebuild_env 三处接线。**已由 Mock 验证（18/18），真实 OpenHands 未验证。**

### 链 C：外部执行 → 认知反馈 —— **已实现且有真实调用（taskloop 域内）**
`TaskLoop 重观测核验（回执≠变化，claims_vs_evidence 语义）→ 台账证据 → 终态 _tl_on_terminal → task_outcome 图节点 + 主动分享`。OpenHands 的 final_response 回传后由同机制核验（agent:responded 观测）。**缺口**：Haru 的"评价"（比较预期与实际）未接——task_outcome 只记台账数字；Haru 评价需 LLM 一次调用走表达管线（M1）。

### 链 D：工作经历 → 长期认知 —— **已实现且有真实调用**
`task_outcome 节点（episodic，task_id 贯穿）→ 图检索可达 → sediment 管线可升级为事实（evidence 集）`。"下次恢复上下文"：进度查询读台账（零 LLM）+ 图检索 task_outcome。

## 3. 共同工作模型判断（任务书 §4）

**不需要新建轻量工作状态对象——taskloop 的 index+ledger 就是稳定工作状态**（源码核对）：

| 任务书参考字段 | taskloop 现有承载 | 判定 |
|---|---|---|
| work_id | task_id（谓词哈希，FIFO 台账） | 已有 |
| objective | goals 谓词集（parse_goal 结构化） | 已有 |
| context | constraints（blacklist/forbid/seed_items/brief） | 已有（brief 为本轮新增通道） |
| intention（Haru 意图） | propose_goal 的 utterance + source | 已有雏形 |
| expected_outcome | **无** | M1：委提案强制携带（experience/CI 承载，不进台账） |
| plan | TaskLoop 重规划决策序列（decisions） | 已有 |
| status | index.status + ledger.status | 已有 |
| observations | steps_log（逐步核验证据） | 已有 |
| external_task | adapter + env_state（conversation_id 本轮新增） | 本轮补齐 |
| actual_outcome | report()（met_by_observation/unmet/steps） | 已有 |
| evidence | 台账核验记录 + task_outcome 图节点 | 已有 |
| evaluation | **无** | M1：表达管线评价 |
| next_step | unmet 谓词（下一步可核验目标） | 已有 |

**分工原则落地**：稳定工作状态=taskloop 台账（唯一真源，不复制）；认知图只收 task_outcome 体验节点（终态、结果向）；episodic experience 承载 Haru 预期/评价（M1）；同一事实单点维护（台账数字零 LLM 编造——_tl_on_terminal 注释即此纪律）。

**不把 track 改造为任务平台**：track 是兴趣跟踪（概念锚定/深读预算），taskloop 是可核验工作闭环——两者并存，职责不同（源码确认 track_beat 与 TaskLoop 无共享状态）。

## 4. 最小共同工作闭环——垂直切片实施记录

### 4.1 场景走查（任务书 §5 的 11 步 vs 切片后能力）

「我想改进 FAS 的记忆检索机制，希望你和我一起完成。」

| 步 | 切片后能力 | 状态 |
|---|---|---|
| 1 理解目标 | 主管道对话（/api/nlp 已有） | ✓（已实现） |
| 2 形成判断/预期 | Haru 表达管线 + M1 的 expected 字段 | 部分能力在，字段缺 |
| 3 提出自己的方案 | 表达管线主动通道 + propose_goal | ✓（已实现） |
| 4 讨论确定范围 | 自然对话 + 用户祈使「任务：…」或「批准任务」 | ✓（已实现） |
| 5 确认任务交 OpenHands | **本轮新接**：agent 域 → AgentTaskEnv.submit | ✓（Mock 验证） |
| 6 持续查询状态 | 「任务进度」→ 台账直读 + idle_step 轮转 | ✓（已实现+Mock） |
| 7 比较预期与实际 | 台账 claims_vs_evidence 语义 + M1 expected | 部分 |
| 8 指出问题/修改意见 | 表达管线 + interrupt/pause（agent 域轮询内支持） | 部分（评价缺） |
| 9 工作状态更新 | TaskLoop 台账 + index 原子写 | ✓（Mock 验证） |
| 10 长期可检索经验 | _tl_on_terminal task_outcome 节点 | ✓（已实现） |
| 11 下次恢复上下文 | 进度查询 + 图检索 + 恢复协议（AgentTaskEnv.restore） | ✓（Mock 验证） |

### 4.2 实际修改文件

| 文件 | 内容 |
|---|---|
| `FAS-Cognitive/agent_env.py` | **新增**（~170 行）：AgentTaskEnv——Bridge 生命周期包装为 TaskLoop 可核验环境（snapshot 实时观测真值化 / ops 静态 STRIPS 算子集 / execute 幂等交互+轮询窗口 / state+restore 持久协议） |
| `FAS-Cognitive/taskloop_host.py` | 三处接线：NS_ROUTER 加 agent 域（:33）；_build_env 加 agent 分支（brief 走 constraints.brief、workspace 宿主配置、无 brief 拒绝）；_rebuild_env 加 agent 恢复分支 |
| `tests/test_agent_env.py` | **新增**（18 断言） |

### 4.3 测试结果（tests/test_agent_env.py，18/18 全绿）

- **A 适配器单元 ×9**：初始快照/静态算子集/submit 真实 HTTP/快照观测/await 轮询至 responded/恢复往返/恢复后观测保持
- **B 真实 TaskLoop 全链 ×3**：step 循环驱动至 **COMPLETED**（台账/重规划/观测核验全真）；`met_by_observation == goals`（claims_vs_evidence 语义）；台账步进全核验
- **C host 接线 ×5**：谓词路由→agent 域；_build_env（brief 进环境）；host 链 submit 真实 HTTP；_rebuild_env 确定性重建；**无 brief 拒绝构建**（不猜委派内容）
- **D 边界 ×1**：适配器层不自带授权（授权永远在宿主白名单/批准层）

打磨中断言驱动的修复：① ops() 错误按当前状态裁剪算子（STRIPS 正确用法=静态算子集+pre 表达顺序，否则规划器在初始快照看不到 await 算子→不可达 BLOCKED）；② _build_env 变量名覆盖（CollabConfig 覆盖 taskloop cfg → AttributeError）。

### 4.4 Mock 回归

全量回归 **121/124**（新增 test_agent_env 18/18 全绿）：
- test_activities A8a（已定性沙箱音频伪影）+ test_voice_loop B4（ASR 对正弦音幻觉，模型层波动）——既有伪影
- **test_thought_lifecycle_sim：并行会话 2026-11-20 新改动引入的阻断级 bug**——`continuous_cognition.py:1300`（"婴儿期死亡修复"块）使用未定义的 `now` → `_decay_intentions` 每拍必炸（线程兜底捕获留痕，但衰减阶段持续失效）。属并行活跃领域（同日提交），按"不覆盖其他会话修改"纪律不代修，**需其作者补 `now = time.time()`**——这正是 R4 可观测性治理的价值实证：该失败在本轮回归中被立即捕获，而非静默数天

## 5. 未验证事项（诚实清单）

1. **真实 OpenHands Server 端到端**——缺失条件：①安装批准（openhands-agent-server 1.62.0，隔离 venv，清单见 M0.5 报告 §10）②独立 LLM key ③Docker Desktop（本机未装；或 local runtime 实验档）。**Mock 不冒充真实联通。**
2. parse_goal 对 agent 域谓词的生成（LLM 层）——切片用构造 spec 测适配器层；parse prompt 是否需要教 LLM 产出 agent:responded+constraints.brief 属 M1（需一次受批 LLM 调用）
3. 真实 Agent 分钟级任务的 await 轮转步进（poll_deadline/step_cap 配比需真机标定）
4. Haru 评价（expected vs actual 的 LLM 比较）——M1

## 6. 下一步具体修改清单（M1）

1. `projects.py`/新 `collab_work.py`：委提案 API（POST /api/collab/propose）——brief 强制携带 Haru expected；走 propose_goal 进 pending_approval
2. `FAS-Cognitive/expression_feedback.py` 或评价模块：终态评价（读 task_outcome + expected → 表达管线一次受预算调用）
3. `app.py`：`_tl_on_terminal` 扩展 expected/verdict 字段落图（kind=activity_agent 或 task_outcome 扩展字段）
4. `taskloop.py` parse_goal prompt：教 LLM 对委派类话语产出 agent:responded 谓词 + constraints.brief（需一次受批 LLM 调用验证）
5. 配置：`config.taskloop.enabled/adapters+=["agent"]/agent_server_url/agent_workspace`——**用户决策项**（开启=Haru 获得真实执行入口）
