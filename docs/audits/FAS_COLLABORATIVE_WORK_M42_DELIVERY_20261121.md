# FAS_COLLABORATIVE_WORK_M42_DELIVERY_20261121.md
## Real Execution Reliability & Cost Grounding（R-协作 M4.2）

**日期**：2026-11-21　**前置**：M4.1（真实执行闭环全绿）
**新增**：`tests/test_collab_m42_reliability.py`（22 断言，Mock 全覆盖零 LLM）+ `tests/test_collab_m42_real_run.py`（真跑闸门 `FAS_M42_REAL=1`，默认 SKIP）
**模式**：Mock/离线验证优先 + 一次低成本真实任务验证（成本保护确认后）。零生产写入。

---

## 1. 45 秒超时问题的根因及修复

**根因**：`agent_env.poll_deadline_s` 默认 45s 是**单步轮询窗口**，不是执行上限——真实 Agent 执行 65-326s（M4.1/M4.2 实测）。窗口到了 REPLAN 再 await 本可续等，但两处连带问题让它变成误判源：
① 评价层把 `blocked/partial` 一律判 `failed`（timeout 被写成 Agent 能力不足）；
② 旧默认值太小导致大量无谓 REPLAN。

**修复**：默认 45s→120s（`agent_poll_deadline_s` 可配置）；await 超时回执如实标注 `poll_deadline(running)`（running 状态透传）；评价层新增 **env_reasons 原因分级**（collab_eval.evaluate_task_outcome 新参数）：

| 终态原因 | terminal_cause | verdict |
|---|---|---|
| 等待超时（Agent 仍在跑） | wait_timeout | **unresolved**（不是 failed） |
| token 预算截停 | budget_stopped | **unresolved**（资源保护≠能力不足） |
| 真实 Agent 错误 | agent_error | failed |
| 连接/超时（server 忙慢断） | infra_unreachable | **unresolved**（不归罪 Agent） |
| 无 env_reason 的 blocked | env_refused/unknown | failed |

## 2. 真实执行状态同步

- `execution_status` 全 8 态（1.63.1 wheel 源码核对：idle/running/paused/waiting_for_confirmation/finished/error/stuck/deleting）经 `_observe` 透传；interrupt→paused→partial response 经 `agent_final_response` 可观测（C2 验证）
- **REPLAN 续等真实验证**：326s 真实任务跨 9 个 45s 窗口（`REPLAN×9 → CONTINUE → COMPLETED`），全程无重复提交、无重复会话（A3/A4：create=1、run≤1）
- idle_step 事件无 status 键的隐藏 bug 修复（评价层改从 `report().status` 取——此前真实流程 verdict 恒 unverified）

## 3. 恢复与重复提交安全

- `conversation_id`/`guidance_append`/`budget_stopped`/`usage_last` 全部进 env_state 持久化（重启恢复不丢，C3 验证 budget_stopped 跨恢复保留）
- submit 幂等（already_submitted 早返回）+ run 409=已在跑（幂等成功语义）
- **重复终态经验防护**：`_tl_on_terminal` 同 task_id 已有 collab_experience → 跳过（B1：重复 terminal callback 只生成一份）

## 4. Qwen MaaS usage 的实际可观测情况

**链路三层实况**（真实数据）：

| 环节 | 状态 |
|---|---|
| Qwen MaaS 返回 usage | ✓（prompt/completion/reasoning/cache_read 全有） |
| LiteLLM 读取累积 | ✓（`accumulated_token_usage` 真实增长） |
| Bridge.get_usage（M4.2 新增） | ✓ 从 server 持久化 events 读最新 stats 快照（REST API 不暴露 stats；同机部署降级读取，读不到=None 不编造） |

实测单任务用量：M4.1 简单修复 ~13-17 万 tokens；M4.2 验证任务 103,442；4.5 分钟复杂任务 475,774。

**UUID 陷阱修复**：REST 返回 id 带连字符、events 目录名是 uuid4().hex——get_usage 双形式兼容。

## 5. accumulated_cost 为零的根因

**litellm 价格表无 `openai/qwen3.8-flash`（自定义 base_url 的 provider）条目 → `completion_cost()` 恒 0 → accumulated_cost 恒 0.0**。tokens 可观测、费用不可计算（cost_observable=False 如实标注）——不伪造成本数字。

## 6. max_budget_per_run 是否有效

**无效**（形同虚设）。server 端每步检查 `_budget_exceeded_detail()`（local_conversation.py:858）：`spent(0.0) < max_budget(0.3)` 恒成立 → **MaxBudgetReached 永不触发**。budget 检查机制存在且运行，但输入恒 0。未验证成本闸前未做批量真实实验（任务书纪律）。

## 7. 独立预算保护（已建立）

**FAS 侧 token 预算闸**（`agent_max_tokens_per_run`，独立于 OpenHands 内部失效的金额闸）：
- await 轮询中每拍读真实 usage（server events 观测链）→ 超 `max_tokens_per_run` → `interrupt()` 真实调用 + `budget_stopped=True` 持久化 + 终局拒绝重试（D4/D5/D6）
- 评价层：预算截停 → verdict=unresolved + haru_judgment 明示"这是资源保护，不是 Agent 做错什么"
- 真实验证：300K 预算配置下 103K 任务完成不误截停（R4）

**费用估算**：tokens 真实观测；单价未配置（MaaS 公开价格页未确认）→ 不写估算账单。需要费用数字时人工配单价 × tokens（估算性质另标）。

## 8. 测试结果

- **M42 可靠性套件 22/22**（等待语义/重复防护/error-interrupted-partial 区分/usage 链/预算闸/评价分级/recall 四态）
- **全量回归 317/317**（pilot 30 + informed 25 + reasoning 20 + feedback 27 + action_outcome 20 + adaptation 16 + execution_evidence 10 + work_m1 24 + bridge 31 + agent_env 18 + m42 22 + taskloop_loop 52 + work_m1 相关全部绿）
- **真实验证 12/12**（326s 任务全链）
- 顺带修复 pilot D 场景固有测试缺陷：fail_mode 从未生效（挂在泄漏 conv 上），D 场景一直误测"永远 running 被判 failed"——M4.2 分级后如实判 unresolved，测试改为真实 error+无响应路径

## 9. 真实 Agent 验证（已进行）

成本保护确认后执行一次：326s、REPLAN×9 续等、**COMPLETED + 宿主独立核验**（测试真实通过）、usage 103,442 tokens 入经验节点、三级证据齐备、verdict=success、recall 命中。attempt 2（server 忙时 create 6s 超时）的失败如实留痕并转化为修复：create 超时 6s→60s（`FAS_COLLAB_CREATE_TIMEOUT_S` 可配）+ infra_unreachable 分级。

## 10. 当前仍未解决的边界

1. **金额闸仍无效**：需要人工确认 Qwen MaaS 单价并配置（或 litellm 注册价格）才可能有成本数字；token 闸是当前唯一有效防线
2. **server 单 worker 串行**：agent 运行期间 create 请求阻塞（attempt 2 实锤）——并发多任务需要 server 侧多 worker 或排队，当前 FAS 侧以 60s 超时容忍
3. **usage 观测依赖同机文件读取**：跨机部署时 get_usage=None（不可观测），token 闸失效——需 WS 或 API 演进
4. **C/T 统计结论仍 n=1**：批量对照需成本闸确认金额后进行
5. **test_embedding_lifecycle**：numpy 缺失（环境限制，非 M42 范围）
6. **MaaS 未回传成本计量**：accumulated_cost 即使 tokens 正确也依赖 litellm 价格表
