# FAS_COLLABORATIVE_WORK_M41_DELIVERY_20261121.md
## LLM 故障诊断与真实 Agent 执行闭环（R-协作 M4.1）

**日期**：2026-11-21　**前置**：M0-M3.4 + M4（Bridge↔真实 Server 协议兼容已验证，真实 run 阻塞于 LLM）
**新增**：`tests/test_collab_m41_real_run.py`（真跑闸门 `FAS_M41_REAL=1`，默认 SKIP 保回归密闭性）
**模式**：真实执行（真实 OpenHands Server 1.63.1 + 真实 Qwen3.8-flash LLM + 隔离 tmp 工作区/台账/图）。零生产写入。

---

## 1. 根因诊断（三层假象剥出真相）

M4 交付文档的阻塞假设是"litellm 模型格式 / 网络 / key 有效性"——**全部排除**：

| 排查项 | 方法 | 结论 |
|---|---|---|
| 模型格式 | `litellm.get_llm_provider('deepseek/deepseek-chat')` | **合法**（provider=deepseek，请求正确到达 DeepSeek 并返回认证错误） |
| 网络连通 | 真实错误事件（persistence events） | **通**（DeepSeek 返回带 request_id 的 401） |
| key 有效性 | 直接 curl `api.deepseek.com/v1/models`（零 token） | **401 invalid（尾号 13KU = FAS 唯一 key）** |
| 真实根因 | 同 key 打 `maas.qianwenaiapi.com/compatible-mode/v1/models` | **200 OK——这个 key 是 Qwen MaaS 的 key，从来不是 DeepSeek 的** |

**结论链**：M4 文档"LLM | DeepSeek（data/llm_secret.json）"是错误假设。FAS 的 116 字符 key 实际属于 Qwen MaaS（maas.qianwenaiapi.com）；FAS 2026-10-12 起默认 provider 就是 Qwen（runtime.log 实锤 `provider=Qwen model=qwen3.8-flash` 调用成功），DeepSeekBackend 同 key 打官方 API 一样会 401（FAS 日常不用它所以从未暴露）。

**修复**：OpenHands 会话级 LLM 配置 = `openai/qwen3.8-flash` + `base_url=https://maas.qianwenaiapi.com/compatible-mode/v1` + 同 key。litellm 的 `openai/` 前缀保留自定义 base_url（`deepseek/` 前缀会改写为官方 beta 端点——已验证路由）。

## 2. 真实执行中的第二层根因（LLM 通了之后暴露）

首跑真实会话事件（persistence events 逐条还原）：Agent 收到任务→回复"我只被授予了 finish 这一个工具，没有终端/文件读写能力"。`base_state.json` 实锤：

```
tools: []  include_default_tools: ['FinishTool']
```

**原因**：裸 `agent` dict（`{"kind":"Agent","llm":…}`）走 SDK AgentBase 默认——内置工具只有 FinishTool；terminal/file_editor 等 23 个工具必须走 **`agent_settings`** 通道（server 端按 OpenHandsAgentSettings 构建 CodeActAgent 全工具集，官方 REST 示例同通道）。

## 3. 修改清单

| 文件 | 改动 |
|---|---|
| `FAS-Cognitive/agent_env.py` | ① `agent_spec`/`agent_settings` 透传 create_conversation（state/restore 含）② submit 分支吞 `CollabConflictError`（带 initial_message 的会话 server 端自动开跑，409=已在跑=提交生效）③ **received_initials.append 移到 run() 之前**（run 异常路径不再静默丢 externally_observed 证据层） |
| `FAS-Cognitive/taskloop_host.py` | `_build_env` agent 分支传 `cfg.get("agent_spec")/cfg.get("agent_settings")` |
| `app.py` `_tl_on_terminal` | ① final_response 改用 env_state.conversation_id（原传 task_id——Mock 下 404 被吞，真实下永远取不到声明）② full_brief=env_state.brief+guidance（原取 expected.limits）③ 证据采集传台账记录（原传 loop.report() 只有计数，host_observed 层恒空）④ evidence_levels 完整 attr（截断不再损证据构成）⑤ evidence attr 800→2000 |
| `FAS-Cognitive/collab_eval.py` | ① raw_ref 300→120 ② **无关防线修复**：adapt 相关性过滤 goal 缺失时回退 summary（原实现无 goal 的反馈绕过过滤——1f/3b 实锤） |
| `tests/test_collab_m41_real_run.py` | 新增（R 11 断言 + C/T 5 断言） |

## 4. 真实执行结果（R 段 11/11 + C/T 对照 5/5）

### R：真实 Agent 任务全链（65s，decisions CONTINUE→REPLAN→CONTINUE→COMPLETED）

| 断言 | 级别 | 结果 |
|---|---|---|
| R1/R2 提案→批准（宿主真实入口） | — | ✓ |
| R4 宿主独立核验：修复后 `test_mood.py` 真实通过 | **host_observed** | ✓（不经 Agent 声明——宿主 subprocess 真跑） |
| R5 台账 completed 不变量 | taskloop_observed | ✓ |
| R6 final_response 非空 | **agent_claimed** | ✓ |
| R7/R8 collab_experience + collab_action_outcome 落图 | — | ✓ |
| R9 三级证据齐备（host_observed/externally_observed/agent_claimed） | — | ✓ |
| R10/R11 guidance 关联结构 + recall 命中真实经验 | — | ✓ |

### C/T 行为对照（同款任务 Control 无指导 / Treatment 带 M3.2 验证要求指导）

| | Control | Treatment |
|---|---|---|
| 宿主独立核验 | ✓ 修复真实完成 | ✓ 修复真实完成 |
| 指导进 Agent 指令 | —（无指导） | **✓ externally_observed**（服务端持久化 initial_message 含指导文本） |
| judge_adopted | — | **True**（"回复体现指导要求 1/1 行命中"） |

**归因纪律**：correlational（无对照随机化、n=1，不宣称指导导致了成功——M3.3 硬约束的代码化）。

**跨尝试观察（真实数据认识论纪律再验证）**：attempt 5 同款指导 `adopted=False`，attempt 7 `adopted=True`——指导**能**被采纳但**不必然**（LLM 非确定性），"一次有效≠普遍有效"不是纸面条文。

## 5. 全量回归（10 文件 221 断言）

pilot 30 + informed 25 + reasoning 20 + feedback 27 + action_outcome 20 + adaptation 16 + execution_evidence 10 + work_m1 24 + bridge 31 + agent_env 18 —— 全绿（含 M4.1 修复后重跑验证）。

## 6. 生产隔离确认

全程 tmp index/ledger/图 + tmp 任务工作区；生产 data/、KG、ledger、chat_log 零写入；真实 LLM 调用仅 M4.1 任务书批准范围内（修复 bug 任务 + C/T 对照，Qwen flash 档最小成本）；`test_collab_m41_real_run.py` 无 `FAS_M41_REAL=1` 时 SKIP exit 0。

## 7. 能力边界（诚实声明）

1. **单次成功 ≠ 闭环稳定**：真实执行 7 次尝试才全绿，REPLAN 轮询超时是常态路径（poll_deadline 45s < 真实 agent 步时）；生产化需要更长的 deadline 或事件驱动等待
2. **采纳是概率性的**：C/T 对照 n=1，adopted=True 不构成"指导有效"的证据——需要批量对照才能谈相关强度
3. **宿主核验仅覆盖测试可跑性**：agent 在工作区的其它副作用（中间文件、网络访问）FAS 不观测
4. **成本闸**：max_budget_per_run=0.3 生效（base_state.stats.usage_to_metrics 可查），但 accumulated_cost 显示 0.0——Qwen MaaS 未回传成本计量，预算闸对自定义 base_url 可能失效（需独立确认）
