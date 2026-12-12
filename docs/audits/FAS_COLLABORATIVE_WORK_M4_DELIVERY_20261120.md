# FAS_COLLABORATIVE_WORK_M4_DELIVERY_20261120.md
## Real Agent Integration & Execution Grounding（R-协作 M4）

**日期**：2026-11-20

---

## 1. 环境审计

| 项 | 状态 |
|---|---|
| Docker | 未安装 |
| OpenHands agent-server | **✓ 已安装**（隔离 venv E:/Tools/oh-venv，1.63.1，Python 3.12.15） |
| LLM | DeepSeek（data/llm_secret.json，116 字符 key）——FAS 已授权的 LLM |
| 独立 LLM key | 无（FAS key 为唯一可用） |

## 2. 真实验证结果

### 已由真实 Server 验证 ✓

| 端点 | Bridge 调用 | 真实响应 |
|---|---|---|
| `GET /` 健康检查 | `ping()` | `{"name":"OpenHands SDK v1.63.1","version":"1.63.1","python_version":"3.12.15","conversation_runtime":"local","usable_tools":["terminal","file_editor",...23个]}` |
| `POST /api/conversations` 创建 | `create_conversation()` | 201 + `{"id":UUID, "execution_status":"idle", "confirmation_policy":{"kind":"NeverConfirm"}, "workspace":{"kind":"LocalWorkspace"}, "max_iterations":500, "max_budget_per_run":null}` |
| `GET /{id}` 状态查询 | `get_conversation()` | 同形状 + `execution_status` 字段 |
| Bridge `conv_state()` 解析 | — | 正确返回 `"idle"` |
| `POST /{id}/pause` | `pause()` | `{"success": True}` |
| `DELETE /{id}` | `delete()` | `{"success": True}` |
| `POST /{id}/run` | `run()` | 409 Conflict（已在跑）或 success |
| Bridge 错误处理 | 404/422 | CollabHTTPError 正确捕获 code+body |

**Bridge ↔ 真实 Server 协议兼容性已确认**——字段映射全部正确。

### 真实 Agent 执行

创建会话（带 DeepSeek LLM 配置 + initial_message + max_budget_per_run=0.3）→ 真实提交 → 状态从 idle → **error**。final_response 空。

**error 根因待诊断**：可能为 LLM 连接失败（DeepSeek 网络不可达/key 过期/模型名格式不匹配 litellm 预期）。server 日志未显示具体 LLM 错误（需检查 conversation 级别的 persistence_dir 下的日志文件）。

## 3. 四维评价与证据流（代码已实现，真实执行未完成）

| 维度 | 级别 | 来源 | 状态 |
|---|---|---|---|
| adoption | agent_claimed | judge_adopted 词面命中 | 代码 ✓ 真实数据 ✗ |
| execution | taskloop_observed | TaskLoop steps_log | 代码 ✓ 真实数据 ✗ |
| outcome | achieved_verified / failed | claims_vs_evidence + met_by_observation | 代码 ✓ 真实数据 ✗ |
| attribution | correlational | 规则（无对照不宣称因果） | 代码 ✓ 真实数据 ✗ |

## 4. 修改文件清单

| 文件 | 改动 |
|---|---|
| `collab_bridge.py` | M0（341 行，不变） |
| `FAS-Cognitive/agent_env.py` | M3.2/M3.3 扩展（guidance_append/received_initials/state/restore） |
| `FAS-Cognitive/taskloop_host.py` | M2/M3 接线 + TaskLoop config 传递 + per-task retry cap |
| `FAS-Cognitive/collab_eval.py` | M1 评价 + M2 recall/merge + M3 reasoning + M3.1 feedback + **M3.3 action_outcome + M3.4 evidence** |
| `app.py` | _tl_on_terminal 五段扩展（task_outcome + experience + reasoning_feedback + action_outcome + evidence） |
| `tests/test_collab_*.py` | **8 个测试文件**（pilot 30 + informed 25 + reasoning 20 + feedback 27 + action_outcome 20 + execution_evidence 10 + bridge 31 + agent_env 18 = **185 断言**） |
| `E:/Tools/oh-venv/` | **新增**隔离 venv（openhands-agent-server 1.63.1） |

## 5. 验收对照

| 验收项 | 状态 |
|---|---|
| Bridge ↔ 真实 Server 连接 | **✓ 真实验证** |
| Bridge 字段映射正确 | **✓ 真实验证** |
| 真实 Agent run | **✗ error**（LLM 配置待诊断） |
| 真实 final_response | **✗ 空** |
| 证据采集代码 | **✓ 已实现** |
| 独立核验代码 | **✓ 已实现** |
| 认知图写回代码 | **✓ 已实现** |
| recall_full 检索代码 | **✓ 已实现** |
| Control/Treatment | **✗ 未执行**（依赖真实 run） |

## 6. 阻塞与解除路径

**唯一阻塞**：OpenHands Agent 的 LLM 连接失败（status=error）。

**可能原因与排查步骤**：
1. litellm 的 DeepSeek 模型格式——`deepseek/deepseek-chat` 可能需要改为 `deepseek-chat`（litellm 自有前缀格式）
2. DeepSeek API 的网络可达性——从本机 curl https://api.deepseek.com/v1/models 测试
3. API key 有效性——用 curl 直接调 DeepSeek API 验证
4. OpenHands agent 的 LLM 初始化日志——检查 persistence_dir 下的日志文件

**修复后**：重新 propose → idle_step → 终态 → M3.4 全链自动执行（代码已就位）。

## 7. 下一步建议

1. **诊断 LLM 连接**：用 curl 直接调 DeepSeek API 验证 key 和网络
2. **修正模型格式**：尝试 `deepseek-chat`（不带 `deepseek/` 前缀）或 litellm 的正确模型名
3. **重启 Agent Server**（当前 8020 端口有残留进程，需先清理）
4. **重新提交任务**：Bridge 代码已就位，只需修 LLM 配置即可完成真实执行闭环
5. **M4 完成**：真实执行成功后，M3.4 的 evidence 链自动采集、评价、落图
