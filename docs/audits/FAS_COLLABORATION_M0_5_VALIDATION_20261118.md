# FAS_COLLABORATION_M0_5_VALIDATION_20261118.md
## 真实 OpenHands Agent Server 兼容性验证（M0.5）

**日期**：2026-11-18　**依据**：M0 交付（collab_bridge.py）+ 任务书 M0.5
**核对基准**：**openhands-agent-server 1.62.0 + openhands-sdk 1.62.0 官方 wheel 源码级核对**（PyPI wheel 下载解包逐文件读源，未安装、未运行）
**验证状态分级**：已由真实服务器验证 / 仅由 Mock 验证 / 已由源码核对 / 尚未验证

---

## 0. 环境盘点结论（真实连通测试的先行报告）

| 项 | 现状 | 影响 |
|---|---|---|
| openhands 包 | **未安装**（Fascinator 环境无此包，pip 确认） | 真实连通测试无法立即执行 |
| Docker | **未安装**（command not found） | Docker 沙箱档位不可用 |
| uv | 0.13.1 已装 | 隔离安装就绪 |
| PyPI | `openhands-sdk` / `openhands-agent-server` 1.62.0 存在 | 安装路径明确 |

**按任务书"不擅自安装依赖"边界：第二/三阶段（真实连通+控制行为）标记为【待批准】，安装需求见 §6。本阶段完成全部源码级核对与 Bridge 兼容性修复。**

## 1. OpenHands 实际版本与部署方式（已由源码核对）

- **发行结构**（wheel 实测）：`openhands-sdk` 1.62.0（客户端 SDK，1.0MB wheel，327 文件）+ `openhands-agent-server` 1.62.0（服务端，0.4MB wheel，99 py 文件）为**两个独立 PyPI 包**；服务端直接依赖 14 个（fastapi/uvicorn/sqlalchemy/aiosqlite/docker/openhands-sdk/openhands-tools…），SDK 直接依赖 22 个（litellm/pydantic/fastmcp/httpx…）
- **Python 要求**：>=3.12（Fascinator 环境为 3.11 生态 → 隔离 venv 装 3.12）
- **部署方式**：`python -m openhands.agent_server`（uvicorn FastAPI）；沙箱档位 local / Docker（每会话 `OH_CONVERSATION_RUNTIME=docker`）/ K8s / cloud（wheel 内 docker_runtime/ 全套源码确认）
- **认证**：`X-Session-API-Key` 头，键白名单由 `POST /api/init` 投递即时生效；**未配置 session_api_keys 时不校验**（dependencies.py `check_session_api_key` 源码：`if config.session_api_keys and key not in ...`）——本地最小部署可不设 key（已由源码核对）

## 2. API 实际字段映射（wheel 源码级核对，1.62.0）

| Bridge 接口 | 真实 API（1.62.0 端点清单，conversation_router.py 逐条核对） | 请求/响应差异 | 是否需要修改 |
|---|---|---|---|
| `ping()` | `GET /`（server info） | 无 | 否 |
| `create_conversation()` | `POST /api/conversations` | **响应体 `id: UUID`（非 conversation_id）；`execution_status`（非 status）；`confirmation_policy` 默认 `NeverConfirm`；请求模型 `StartConversationRequest(ConversationConfig)` 支持 `agent_settings`（三选一：agent/agent_profile_id/agent_settings）、`initial_message`、`max_budget_per_run`（原生预算闸）；workspace 官方示例即 `{"working_dir":…}`** | **是**（已修） |
| `run(id)` | `POST /{id}/run`（在跑→409） | 无 | 否 |
| `get_conversation(id)` | `GET /{id}` | **响应 `execution_status` 字段** | **是**（已修） |
| `conv_state()` | ConversationExecutionStatus 枚举 8 值：idle/running/paused/waiting_for_confirmation/finished/error/stuck/deleting（sdk conversation/state.py:51-63） | Bridge 原双读缺 execution_status → **永远 unknown** | **是**（已修） |
| `final_response(id)` | `GET /{id}/agent_final_response` → `AgentResponseResult` | **`{"response": str}`，空串=尚无最终回复**（不是 404 也不是 None）；event_service 源码核对 | **是**（已修：空串→None） |
| `pause(id)` | `POST /{id}/pause`（等 LLM 调用结束） | 无 | 否 |
| `interrupt(id)` | `POST /{id}/interrupt`（即时取消，转 paused） | 无 | 否 |
| `delete(id)` | `DELETE /{id}` | 无 | 否 |
| 状态查询附加 | `GET /search`、`/count`、`/{id}/runtime`；goal 三端点；`/{id}/confirmation_policy`、`security_analyzer`、`secrets`、`fork/children/ask_agent` 等 26 端点 | Bridge M0 覆盖核心 8 个；confirmation_policy 设定留给 M1 用户控制权接线 | 部分（M1） |

**额外发现（对后续阶段有利）**：`max_budget_per_run` 是请求模型原生字段——研究报告 §6 的"LLM 成本失控"风险可直接用服务器原生预算闸缓解，无需 FAS 侧自建。

## 3. 真实连通测试过程

**【待批准——未执行】**。执行前置条件（§6 安装需求获批）后，按任务书场景执行：隔离临时目录 + 只读任务（列文件/计数/总结结构）+ Docker 沙箱（本机无 Docker，需先装 Docker Desktop 或改用 local runtime 实验档）+ 独立 LLM key（不复用 FAS 配额）。测试脚本可直接复用 tests/test_collab_bridge.py 的 A2/A3 链，把 Mock base_url 换成真实 server。

## 4. 各接口验证结果

| 接口 | 已由真实服务器验证 | 仅由 Mock 验证 | 已由源码核对 |
|---|---|---|---|
| ping | — | ✓（A1） | ✓ 端点存在 |
| create_conversation | — | ✓（A2a/A15 幂等/B4a 真实形状） | ✓ 请求/响应模型逐字段 |
| run | — | ✓（A2/A4a 409） | ✓ 端点+409 语义 |
| get_conversation | — | ✓（A2b/A2d） | ✓ execution_status 字段 |
| conv_state | — | ✓（B1/B2 全 8 枚举/B2b 未来值） | ✓ 枚举源码 |
| final_response | — | ✓（A2e/B3 空串） | ✓ AgentResponseResult 形状 |
| pause / interrupt / delete | — | ✓（A3） | ✓ 端点+语义 |
| 重复提交 | — | ✓（A4） | ✓ 409 源码 |
| 重试纪律 | — | ✓（A10/A11） | 设计纪律 |
| **真实服务器端到端（含 LLM 执行）** | — | — | **尚未验证** |
| **pause/interrupt 在真实长任务上的行为** | — | — | **尚未验证** |

## 5. 真实响应与 Bridge 解析结果（Mock 中的真实形状样例测试，B 组 7 断言）

以 1.62.0 wheel 提取的真实字段结构喂 Bridge：
- B1 真实 ConversationInfo（id/execution_status/confirmation_policy/workspace）→ `conv_state == "idle"` ✓
- B2 全部 8 个 ConversationExecutionStatus 枚举值逐一透传 ✓
- B2b 未来新增状态值照样透传（不白名单、不伪装）✓
- B3 `{"response": ""}` → None（空串=尚无，不伪装成已回复）✓
- B4 真实形状全链 create→run→finished→final_response ✓
- B5 `create_conversation(max_budget_per_run=…)` 参数支持 ✓

## 6. 发现的问题及实际修改（collab_bridge.py 三处必要修复）

| # | 问题（wheel 核对实锤） | 修复 |
|---|---|---|
| 1 | **conv_state 硬不兼容**：真实状态字段=`execution_status`，Bridge 原双读（status/state）永远落 unknown | conv_state 第一优先读 `execution_status`，旧字段兼容兜底，全缺→unknown |
| 2 | **final_response 空串伪装**：真实形状 `{"response": str}` 空串=尚无；Bridge 原样返回 "" 像"已回复空内容" | 空串归 None；404 归 None（部分部署无此路由） |
| 3 | create_conversation 缺 1.62.0 原生能力参数 | 增加 `agent_settings` / `initial_message` / `max_budget_per_run` 可选透传（官方示例同形） |

**未修复（有意保守）**：未扩大字段猜测范围；状态无法识别时如实 unknown；POST 不确定成功时不自动重提交（M0 纪律保持）。

**Mock 回归**：31/31 全绿（A 组 24 + 新增 B 组 7 真实形状样例）。

## 7. Mock 回归结果

- test_collab_bridge.py **31/31**（含真实形状样例组）
- **全量回归 118/120**（含本链路 collab_bridge 31 与 voice_interrupt 36）
- 两失败均与本链路无关：test_activities A8a（P5 定性的沙箱音频伪影）；test_digestion ④——**并行会话 2026-11-18 正活跃修改 digestion.py**（同日"复读实修"等改动），其测试断言落后于其自身生产变更，按"不覆盖其他会话修改"纪律不在本轮代修

## 8. 未验证事项（诚实清单）

1. **真实服务器端到端**（连通/创建/run/真实 LLM 执行/final_response 真文本）——【待批准】
2. **pause/interrupt 在真实长任务上的实际行为与耗时**——【待批准】
3. **DELETE 后持久化状态**（server 有 sqlite/alembic 持久化层，wheel 核对存在，行为未验证）
4. **Windows 裸跑 local runtime**（官方 Windows 文档只覆盖 Docker；本机无 Docker）
5. **WebSocket 事件流**（M0 用轮询，WS 留 M1+）
6. OpenHands 版本演进风险：核对基准为 1.62.0（PyPI 最新），未来版本字段变动由 conv_state 宽容解析+unknown 兜底

## 9. 是否具备进入 M1 的条件

**条件部分具备，建议附条件进入：**
- **已具备**：Bridge 与 1.62.0 真实 API 的字段级对齐（本轮修复后无已知不兼容）；Mock 全生命周期 31/31；错误/重试/幂等纪律齐备
- **待补（批准后一次会话可完成）**：安装 openhands-agent-server 1.62.0（§6 清单）→ 起真 server → 跑一轮真实只读任务 → 核对 Bridge 解析真响应 → 标定 threshold。**若真机验证发现新不兼容，属于小修（conv_state/解析层），不动架构**
- **不需要等待**：M1 的 Haru 侧接线（进度注入/委提案/结果入图）可并行开发——Bridge 接口已稳定，真机验证只影响"字段名级"的解析层

## 10. 安装需求报告（真实连通测试待批准项）

| 项 | 需求 | 预计占用 |
|---|---|---|
| Python 3.12 隔离 venv | `uv venv E:/Tools/oh-venv --python 3.12` | ~50MB |
| 服务端包 | `uv pip install --python E:/Tools/oh-venv openhands-agent-server==1.62.0 openhands-sdk==1.62.0 openhands-tools==1.62.0` | 磁盘 ~1.2–1.8GB（含 litellm/boto3/fastapi 等 36 个直接依赖） |
| 运行内存 | local runtime 单会话 | ~0.5–1GB |
| Docker Desktop | （可选，沙箱档位） | 磁盘 +3GB（含镜像 1–2GB）；**本机当前未装** |
| LLM | 独立 key（不复用 FAS 配额），只读冒烟任务一轮小模型 | <$0.01/轮 量级 |
| 网络 | pip 拉包 + LLM API | 一次性 |

**批准后执行序**：装包 → `python -m openhands.agent_server --port 8020`（隔离目录）→ Bridge 指向真实端口 → 只读冒烟任务 → 字段核验 → 补真机验证标注。
