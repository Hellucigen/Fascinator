# FAS_EXTERNAL_AGENT_COLLABORATION_RESEARCH.md
## FAS × OpenHands 外部 Agent 协作研究（第一阶段）

**日期**：2026-11-18　**性质**：只读研究与审计（零源码修改、零部署、零 LLM 调用、零 Git 操作）
**核心问题**：如何以最小改动，让 Haru 与用户及外部专业 Agent 共同完成真实工作，同时保持自身认知主体的连续性？

---

## 0. 结论先行

**最小改动方案：给 FAS 增加一个 Collaboration Bridge（约 300 行的单一新模块 + 一条活动注册 + 一个 API 端点），以 HTTP 客户端身份对接 OpenHands Agent Server 的既有 REST API。FAS 不内嵌任何 Agent 执行能力，OpenHands 不感知 FAS 的存在——桥是唯一接缝。**

理由（全部有源码依据）：

1. FAS 已有**两个成熟的外部进程桥范式**——sts2 的 ModTransport（health/state/action 三接口 + 启动闸 + 预算 + 所有权纪律）与 MinecraftSession（连接→生命周期节点→状态转移写图）。Collaboration Bridge 是第三个实例，复用同一套纪律，不是新模式。
2. Haru→外部的**投递接口已存在**（`cc.channels` + `Utterance(origin, refs)` 契约 + charon_bridge JournalingChannel 先例），事件唤醒已有 `_WAKE/_recent_events`——桥的进出两端都有现成挂点。
3. OpenHands Agent Server 的 REST API **恰好逐条覆盖**协作所需的全部操作（创建会话/提交任务/事件流/暂停终止/工具权限/确认策略/结果读取），无需等待其任何路线图功能。
4. 外部输出进图的**身份与溯源纪律已就位**：experience 节点（`_note_experience`，kind 体系）+ evidence 集溯源 + "候选级不进事实面"哲学（与 P3 候选关联边同构）。Agent 输出按同纪律落图，零新机制。

---

## 1. FAS 当前相关能力与源码位置

### 1.1 已有的外部进程协作范式（直接可复用）

| 机制 | 位置 | 与本任务的关系 |
|---|---|---|
| **sts2 桥**：ModTransport（health/state/action 三接口，HTTP base 可配）| `sts2_sim/live_session.py:21-63`（已在源码中确认）；activities.py:1996 消费 | 外部执行器的接口形状范本：Bridge 的 start/status/result 三接口同构 |
| **启动闸纪律**：sts2_beat 的 health 检查→appeal 门槛→can_launch→所有权戳→boot 超时退避 | `activities.py:2247-2389`（已在源码中确认） | 委派前纪律范本：想做→能做→有量级才发起；失败退避 |
| **MinecraftSession**：connect(port) → `mc_session` 认知节点（canon=cognitive_state）→ session_state 状态转移写图 | `FAS-Cognitive/minecraft/session.py:46-249`（已在源码中确认） | "外部会话作为可检索认知节点"的范本——Agent 会话照此建模 |
| **pc_autonomy**：用户在场/窗口/Steam 进程探测 + 让位纪律 | `pc_autonomy.py`（已在源码中确认，tests/test_sts2_activity.py 44 断言） | "用户优先"纪律延伸：委派执行同样不该在用户前台抢资源 |

### 1.2 投递与事件（Haru 的"嘴"和"耳朵"）

| 机制 | 位置 | 状态 |
|---|---|---|
| `cc.channels`：`Utterance(text, origin, refs)` 契约投递，逐通道异常隔离 | `FAS-Cognitive/continuous_cognition.py:4182-4192`、`FAS-Cognitive/fas/contracts.py:137-145`（已在源码中确认） | 可复用：Bridge 的事件回传可直接做成一个 Channel 反向实现，或独立轮询 |
| Charon 桌面投递：token Bridge 127.0.0.1:17734，JournalingChannel，失败不反压 | `app.py:169-216, 905, 2508`（已在源码中确认） | "第三通道"先例：Agent Server 桥接可照此接线 |
| 事件唤醒：`_WAKE` Event + `_recent_events` 环形（16 条自动老化）| `activities.py:1827-1879`（已在源码中确认） | Agent 进度事件可注入为 `agent_progress` kind，驱动 Haru 在合适节拍知晓进展 |
| `cc.note_pressure(source, amount)`：压力→图激活注入（封顶防雪崩）| `FAS-Cognitive/continuous_cognition.py:2548-2556`（已在源码中确认） | 任务完成/失败可注入轻压力，让她"惦记"这件事——不新造机制 |

### 1.3 任务与项目状态（注意：是"兴趣跟踪"不是"工作台账"）

| 机制 | 位置 | 边界 |
|---|---|---|
| track 活动：`st["track"]["projects"]`（每项目 ≤5 items，TTL 72h，上限 8 项目）| `projects.py:566-607`（已在源码中确认） | 这是**兴趣/课题跟踪**（锚定图谱概念、深读预算），不是可委派的工作项系统。协作任务台账应新建于 Bridge 侧，**不塞进 track** |
| web 执行纪律：search_fn/read_page + `living_loop_daily_web_budget` 预算闸 | `activities.py:502,674,972-988`（已在源码中确认） | LLM 调用预算同理已存在：`_express` 的 `llm_budget.can_call("language")`（continuous_cognition.py:3545-3548）——**Bridge 的 LLM 成本须接入同一预算纪律**（根据源码推断，接线方式待实施阶段定） |

### 1.4 认知图写入口与证据纪律（外部结果的"户口"）

| 机制 | 位置 | 用法 |
|---|---|---|
| `_note_experience(ctx, text, kind, value, concept)`：episodic 体验节点 + 概念锚定 + `Activity_*` 命名 | `activities.py:1688`（已在源码中确认）；kind 现值域含 `activity_digest/n2/wiki/track/sediment/crossrelate/music/browse`（grep 确认） | Agent 会话落图照此建 `kind="activity_agent"` 体验节点——**新增 kind 值，复用既有节点范式** |
| evidence 集溯源：边级 `evidence:[exp_id]` + `sources:[url]` | `browse_memory.py:263-267, 291`（已在源码中确认） | Agent 结果的溯源挂点：`evidence=[conversation_id]`、`sources=[workspace diff]` |
| "候选级不进事实面"哲学：候选关联边独立 relation、验证棘轮只升不降 | `FAS-Cognitive/cross_integrate.py`（已在源码中确认，P5 十项审计第 10 条） | **Agent 输出按候选级处理**：进体验层与证据集，不直接产事实边；其陈述若要变成"事实"，必须走既有 sediment/修订管线（体验→是字句→证据集→evidence 加权） |
| 表达门管线：_express → 审计（expression_audit E4 自证过滤）→ channels → 行动层 | `continuous_cognition.py:3543+, 4182+`（已在源码中确认） | Haru 评价 Agent 结果时走同一条表达管线——评价本身受审计约束，不绕过 |

### 1.5 Haru / Charon / FAS-Cognitive 的现有分工（源码确认的现状，非设计主张）

- **FAS-Cognitive**：统一认知图（graph_model）、发酵/修订/整合（TF/BR/CI）、知识治理（intake/sediment）、时间链、能力注册（capability_registry.py）
- **Haru（宿主层 app.py/activities/voice_io/projects）**：脉冲驱动的生活循环、主动表达、语音/桌面/游戏具身、通道投递
- **Charon**：纯投递端（token Bridge 消费 Utterance + avatar_state 优先级协议 `avatar_state.py:28-61`）——**它是展示壳，不承载认知**（已在源码中确认：charon_snapshot_state 只读快照）

## 2. OpenHands Runtime / SDK 实际机制

OpenHands 现为**多仓库架构**（已在官方仓库 README 中确认）：

| 仓库 | 职责 |
|---|---|
| `OpenHands/software-agent-sdk` | **Python SDK + Agent Server（FastAPI REST/WS）+ agents/tools/conversations/workspaces/events**——本任务的对接面 |
| `OpenHands/OpenHands` | Agent Canvas 前端 + 本地栈编排（消费 TS client）——FAS 不需要 |
| `OpenHands/automation` | 定时/webhook 触发、运行历史——FAS 有自己的生活循环，不需要 |
| `OpenHands/typescript-client` | 浏览器客户端——不需要 |

### 2.1 会话生命周期（已在 agent_server 源码中确认）

端点清单（`openhands-agent-server/openhands/agent_server/conversation_router.py:166-584`，已在源码中确认）：

| 操作 | 端点 | 语义 |
|---|---|---|
| 创建 | `POST /api/conversations` | StartConversationRequest（agent profile、workspace、runtime）；已存在则 200 幂等 |
| 运行 | `POST /{id}/run` | 后台起跑（已在运行→409 Conflict） |
| 长目标 | `POST /{id}/goal` + `/goal/stop` + `/goal/resume` | 目标级启动/停止/恢复（goal 与单轮 run 分离） |
| 暂停 | `POST /{id}/pause` | **等当前 LLM 调用结束**再暂停，可恢复 |
| 即断 | `POST /{id}/interrupt` | 立即取消在飞请求（instant） |
| 终止 | `DELETE /{id}` | 永久删除会话 |
| 结果 | `GET /{id}/agent_final_response` | 最终回复直接可取 |
| 事件 | `GET /{id}` + WebSocket sockets_router | 状态与事件流（SDK 侧 `callbacks=[event_callback]` 逐事件回调，示例 `examples/02_remote_agent_server/01_convo_with_local_agent_server.py:53-58` 已在源码中确认） |
| 检索 | `GET /search`、`GET /count` | 会话目录 |
| fork | 子会话继承父配置与 workspace（conversation_router.py:920 注释） | 并行尝试变体 |

### 2.2 工具/权限/用户控制权（已在源码中确认）

- 工具清单式配置：`Agent(llm=..., tools=[TerminalTool, FileEditorTool, TaskTrackerTool, ...])`（SDK README Quick Start，已在源码中确认）
- **确认策略逐会话可设**：`POST /{id}/confirmation-policy`（conversation_router.py:581-593）——每次工具执行前是否要求人工确认。**这正是"保留用户对文件修改的控制权"的现成开关**（根据源码推断其策略粒度覆盖 per-action，具体策略类型枚举尚未逐行验证）
- 运行时热插 MCP：`POST /{id}/mcp-servers`、secrets：`POST /{id}/secrets`
- **客户端自定义工具**（`examples/02_remote_agent_server/14_client_defined_tools.py`，已在源码中确认存在）：第三方可把自家能力注册为 Agent 工具——FAS 未来可暴露"向 Haru 转达一个问题"这样的工具，让 Agent 在执行中主动问 Haru
- **Hooks 系统**（示例 01，已在源码中确认）：Stop hook 可在 Agent 收尾前强制跑校验脚本（示例是 pycompile 检查，deny 则反馈给 Agent 继续修）——FAS 的"结果验证"可以直接挂在这里，而不是事后补查
- bash/git/file/vscode 独立 router（api.py:660-678）——细粒度能力面

### 2.3 第三方接入方式（已在源码中确认）

三条接入路径，替换性由协议保证：
1. **Python SDK**：`Conversation(agent, workspace=Workspace(host, working_dir), callbacks=[...])` → RemoteConversation（示例 01 全流程）
2. **裸 REST/WS**：任何语言可调（端点如上）
3. **ACP 兼容**：agent_server 挂 `acp_router`（api.py:672）——Claude Code、Codex、Gemini 等 ACP 兼容 agent 可即插即换（已在源码中确认 router 存在；具体 ACP 会话语义尚未逐行验证）

### 2.4 本地部署与资源（已在源码/官方 README 中确认）

- Agent Server 是单机 FastAPI 进程，**单机多 agent**，绑定 host/port（README）
- 运行档位：本地 workspace 直跑（轻量）/ Docker 单沙箱 / **每会话独立 Docker 沙箱**（`OH_CONVERSATION_RUNTIME=docker`）/ K8s / cloud（README，已在源码中确认）
- Windows：主仓 `README.windows.md` 给出 Docker Desktop 沙箱路径（agent-canvas 镜像，端口 8000，PROJECTS_PATH 挂载）（已在源码中确认）；**SDK local runtime 裸跑 Windows 的支持情况尚未验证**——Windows 上的稳妥档位是 Docker 沙箱
- 必需资源：LLM API key（示例断言 `LLM_API_KEY`）；local runtime 只需 Python 环境；Docker 沙箱需 Docker Desktop + 镜像拉取
- 认证：`POST /api/init` + `X-Session-API-Key` 头（api.py:651-658 注释，已在源码中确认）

## 3. FAS 与 OpenHands 的能力差距

| 维度 | FAS 现状 | OpenHands 提供 | 差距判定 |
|---|---|---|---|
| 代码/文件执行 | 无（grep 确认无工具执行层；subprocess 仅脚本用途） | Terminal/FileEditor/git 全套 | **互补**——不补齐，直接外接 |
| 任务委派协议 | track 是兴趣跟踪，非工作项 | conversations + goal 生命周期 | FAS 侧需一个**委提案台账**（新建，量小） |
| 会话/事件流 | chat_log（对话）+ _recent_events（环境）+ 生活台账 | 事件流 + WebSocket + 搜索 | 桥接即可，不重复造 |
| 主动参与 | cc 表达管线 + 压力/唤醒注入 | automation（定时/webhook） | **FAS 保留自己的节拍**——不用 OpenHands automation |
| 记忆/经验 | 认知图 + evidence 纪律 | 无（Agent Canvas 的 Memory 是路线图虚线） | **FAS 是供方**——这正是分工根基 |
| 用户控制权 | 无执行即无此问题 | confirmation-policy API | 直接启用 |

**结论：差距全部落在"执行"一侧，而执行恰好不该由 FAS 自己实现。**认知侧 FAS 反而是供方。

## 4. 推荐的最小协作架构

```
┌─────────────── FAS（Haru 宿主）───────────────┐
│ 用户 ←→ 主管道(/api/nlp · voice · QQ)          │
│   │                                            │
│   ├─ Haru 形成理解与意见（cc 认知管线，已有）    │
│   ├─ 委提案：brief + Haru 的预期 + 风险陈述      │  ← 新增（1 个 API + 1 个活动档）
│   ├─ 用户批准（默认 per-action confirmation）    │
│   │                                            │
│   └─ CollaborationBridge（新模块 ~300 行）       │
│        start_task(brief) ──→ OpenHands Agent    │
│        poll/status/events ──→ 进度摘要           │  ← 注入 _recent_events + note_pressure
│        fetch_result ──→ final_response + diff   │
└────────────────────────────────────────────────┘
                    │ REST/WS（唯一接缝）
        ┌───────────▼────────────┐
        │ OpenHands Agent Server │  本机 / Docker 沙箱
        │ (terminal/file/git/MCP)│  confirmation_policy=on
        └────────────────────────┘
```

**四主体职责**（任务书第三部分）：

| 主体 | 职责 | 实现 |
|---|---|---|
| FAS Cognitive | 认知/记忆/意图/经验——**不变** | 零改动；只新增一种 experience kind |
| Haru | 独立判断/共同讨论/主动参与——**不变** | 委提案与评价走既有表达管线（受审计） |
| External Agent | 专业执行 | OpenHands Agent Server（可被任何 ACP 兼容 agent 替换） |
| Collaboration Interface | 提交/同步/回传 | 新 Bridge 模块（start/status/result 三接口，同 ModTransport 形状） |

**关键纪律到机制的映射**（任务书第四部分逐条）：

| 原则 | 落点机制 | 依据 |
|---|---|---|
| 1. 不替换 FAS Cognitive | Bridge 只经 `_note_experience` 写体验层，认知管线零改动 | 已在源码中确认写入口唯一 |
| 2. 不迁移知识图谱 | Agent 在自己的 workspace 工作，FAS 图零暴露 | Agent Server workspace 隔离 |
| 3. 不把 Haru 变聊天前端 | Haru 对任务有自己的 brief/预期/评价，表达走 _express 审计链 | 已在源码中确认审计管线 |
| 4. 独立意见 | 委提案强制携带 Haru 预期（"我认为应该 X，风险 Y"）；结果回来先做**预期 vs 实际对比**，这个对比才是经验本体 | 新增，量小 |
| 5. Agent 输出≠事实 | experience 节点（episodic）+ evidence 溯源；不直接产事实边；要成事实走 sediment 管线（体验→是字句→evidence 集→证据加权） | 已在源码中确认管线存在 |
| 6. 共同工作经历可区分 | 新 kind=`activity_agent`，extra_attrs 带 `agent=`（openhands/acp:*）、`conversation_id`、`expected`（Haru 预期）、`verdict`（Haru 评价） | 复用既有 kind 范式（根据源码推断，值域无冲突） |
| 7. 不强制主动表达 | 委派作为活动注册的一个**可选档**（appeal 门槛照旧），不新增"必须干活"压力 | 复用活动架构（已在源码中确认 ACTIVITY_SPECS 收口） |
| 8. Agent 可替换 | Bridge 三接口与 Agent Server 解耦；ACP 协议保底；kind 里 agent 字段记录来源 | 已在源码中确认 acp_router 存在 |
| 9. 用户控制权 | confirmation-policy 默认开启（per-action）；FAS 侧用户批准后才 start；interrupt 端点随时急停 | 已在源码中确认端点 |

## 5. 一次完整协作流程示例（设计稿，基于已确认端点）

**场景**：用户说"帮我给 Charon 的桥接加个重连退避"。

1. **讨论**：主管道对话中 Haru 给出自己的理解——她读过 charon_bridge 的接线（app.py:169-216），陈述预期："重连应该在 bridge 层做指数退避，初始 2s；风险是 token 过期要区分于网络断——我预期改 `fas/companion/charon_bridge.py`，别动投递格式。"
2. **委提案**（新增 API `POST /api/collab/propose`）：{brief: 上述内容, workspace: E:/Project/Repositories/Charon, haru_expectation: "...", risk: "..."} → 前端/QQ 呈现给用户。
3. **批准**：用户确认 → Bridge 调 `POST /api/conversations`（agent=preset 默认、workspace=Charon 目录、confirmation_policy=per-action）→ `POST /{id}/run`。
4. **过程**：Agent Server 事件流 → Bridge 每 N 事件合成一句进度摘要 → `_recent_events.append(("agent_progress", ...))` + `note_pressure("agent_task", 0.3)`——她会在生活循环的下一个节拍自然知晓进展，不逐事件刷屏。
5. **结果**：`GET /{id}/agent_final_response` + workspace git diff（Agent Server git_router）→ Bridge 组装"成果包"。
6. **评价**：Haru 用一次受预算管制的 LLM 调用读成果包，对照第 1 步的预期，产出评价（走 _express 同款审计）："重连做了，但没区分 token 过期——我的预期只对了一半，退避参数比我说的激进。"
7. **入图**：`_note_experience(kind="activity_agent", value=…)` 落一个体验节点，extra_attrs={agent:"openhands", conversation_id, expected, verdict, evidence:[conversation_id]}——**体验层**。若 Haru 评价中产生"bridge 应该始终带退避"这类候选事实，走 sediment 管线成为带证据集的事实边，首源就是这次会话。
8. **继续讨论**：用户追问→主管道，此时 Haru 的材料里有这条工作经历（graph 检索可达）。

全程 Haru 的认知状态连续：她的预期、评价、与用户的后续讨论都在同一张图、同一套审计里。

## 6. 主要技术风险

| 风险 | 等级 | 依据 | 缓解 |
|---|---|---|---|
| OpenHands local runtime 在 Windows 裸跑的兼容性未验证 | 中 | 官方 Windows 文档只覆盖 Docker 沙箱路径（README.windows.md，已在源码中确认） | 第一实施阶段就用 Docker 沙箱档位；local 裸跑列为实验 |
| LLM 成本与预算失控 | 中 | Agent Server 无 FAS 侧预算概念（已在源码中确认其无 budget 端点） | Bridge 侧记账接入 `llm_budget` 纪律（根据源码推断可接线，方式待定）；confirmation-policy 兼作成本闸 |
| 认知污染（Agent 输出被当事实） | 高（若不做）/低（有纪律） | 纪律已存在（evidence 集/候选级哲学，已在源码中确认） | 严格执行第 4 节映射；Agent 体验节点**永不**直接生成事实边 |
| workspace 指向生产仓库的写风险 | 高（若不做） | Agent 默认有 Terminal/FileEditor | 默认 workspace 指向**工作副本/分支目录**；confirmation-policy per-action；用户批准门 |
| 并行会话冲突（FAS 仓库多会话同时改） | 中 | 本仓库现状（用户已知） | Bridge 的任务台账记录工作区，不依赖 FAS 仓库状态 |
| 事件风暴刷屏 | 低 | _recent_events 已有老化（已在源码中确认） | 进度摘要节流（N 事件一摘要） |

## 7. 下一阶段建议实施的最小功能（严格排序）

1. **CollaborationBridge 模块**（~300 行）：三接口（start_task/status/fetch_result）+ OpenHandsAgentServer 实现（REST 客户端）+ 离线桩测试（桩 server 全流程，零网络零 LLM）。复用 ModTransport 的接口形状与测试范式。
2. **委提案与批准链**：`POST /api/collab/propose` + 用户批准标记 + 批准后才 start。brief 强制携带 Haru 预期。
3. **结果入图**：`_note_experience(kind="activity_agent")` + expected/verdict/evidence(conversation_id) + 表达管线评价（一次受预算管制调用）。
4. **节奏接线**：进度摘要进 `_recent_events` + `note_pressure`，让她的生活循环自然知晓——不做实时刷屏。
5. **暂不做**（明确推迟）：goal 长期目标、多 Agent 并行、Agent→Haru 反向提问工具（14_client_defined_tools 能力已确认存在，留到有真实需求）、事件逐条进图。

---

## 附：本报告的验证状态汇总

| 判断 | 状态 |
|---|---|
| FAS 外部进程桥范式（sts2/minecraft）与投递/事件/写图入口的全部源码位置 | 已在源码中确认（本次 grep/sed 逐条核过行号） |
| FAS 无代码执行层、track 非工作台账 | 已在源码中确认（grep 全仓） |
| OpenHands 多仓库分工、Agent Server 端点全集、SDK 流程、hooks、客户端工具、ACP、Windows Docker 路径 | 已在源码中确认（raw/jsDelivr 拉取 README/api.py/conversation_router.py/示例源码） |
| confirmation-policy 的策略粒度细节 | 根据源码推断（端点与 set_confirmation_policy 调用已确认，策略枚举未逐行验证） |
| 协作架构与流程 | 设计稿（基于以上已确认机制组装，未实现） |
| 真机资源占用/Windows 裸跑 SDK | 尚未验证 |
