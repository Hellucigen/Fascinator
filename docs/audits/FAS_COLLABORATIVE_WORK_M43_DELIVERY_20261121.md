# FAS_COLLABORATIVE_WORK_M43_DELIVERY_20261121.md
## Budget Enforcement & Execution Safety（R-协作 M4.3）

**日期**：2026-11-21　**前置**：M4.2（token 观测链 + 预算闸雏形）
**新增**：`tests/test_collab_m43_budget.py`（18 断言，Mock 全覆盖零 LLM）+ `tests/test_collab_m43_real_stop.py`（真跑闸门 `FAS_M43_REAL=1`，默认 SKIP）
**模式**：Mock 优先 + 一次受控真实超限验证（极低阈值 1500 tokens）。零生产写入。

---

## 1. 预算闸实际执行路径（M0 审计 + M1 修复）

```
submit（幂等，无消耗入口重复）→ run（409=已在跑）
  → await 轮询（每拍 2s）：
      usage = get_usage(cid)                 ← server events 真实观测
      ├─ 有值：记录 usage_last；> cap → _stop_and_verify() → budget_stopped
      │        ├─ 曾有值后连续 ≥2 次 None → usage_unobservable(after_data) → 安全停止
      │        └─ 从未有值超过宽限期（30 拍≈60s）→ usage_unobservable(never_observable) → 安全停止
      ├─ 无值但在宽限期内：继续（agent 首次 LLM 调用前尚无 stats——不是故障）
      └─ 值持平：不截停（空闲≠观测故障）
  → REPLAN（await 超时）→ 再次 await → 闸每拍都在
  → budget_stopped=True 持久化 → 重试/恢复/重启全部立即拒绝
```

**M0 审计发现的绕过点及修复**：

| 绕过点 | 修复 |
|---|---|
| `usage=None` 时闸静默失效（观测链故障=无限执行） | **安全停止语义**：曾有值后 2 次 None / 从未有值超宽限 → interrupt + budget_stopped（M1.5） |
| interrupt 失败被静默吞掉（`except: pass`） | `_stop_and_verify()`：interrupt + 最多 3 拍观测确认离开 running；失败如实记录 `interrupt_unconfirmed`——本地 budget_stopped 仍生效（防重试烧 token），但**绝不声称 server 端已停**（M1.4） |
| （已确认安全）REPLAN/恢复/重试 | budget_stopped 终局拒绝 + 跨恢复持久 + submit 不新建会话（8a/8b/8c） |
| （已确认安全）usage 重复累计 | get_usage 读最新快照幂等，三次同值（M1.7） |

## 2. usage 可靠性

- 观测链：server 持久化 events（key=stats 的 ConversationStateUpdateEvent）→ Bridge.get_usage（双 UUID 形式兼容）→ 幂等读取
- 可观测性分级处理：宽限期（首次调用前无 stats，正常）／值持平（空闲，不截停）／曾有值后中断（立即安全停止）／从未可观测（宽限后安全停止）
- 诚实边界：usage 依赖同机文件读取；跨机部署 get_usage=None → **安全停止**（不无限执行）

## 3. 超限中断结果（M3 真实受控验证）

**真实 server + 真实 Qwen3.8-flash，cap=1500 tokens（极低阈值）**：

| 断言 | 结果 |
|---|---|
| S1 真实会话创建 | ✓ |
| S2 预算闸真实触发（首次 LLM 调用 10,525 tokens > 1500，5s 内） | ✓ |
| S3 interrupt 得到验证（无 unconfirmed） | ✓ |
| **S4 会话真实停止（server 端 execution_status ≠ running）** | ✓ **paused——验证的是真实停止，非标记** |
| S5 budget_stopped 终局（重试被拒） | ✓ |
| S6 用量真实记录且截住（10,525，未失控） | ✓ |

真实消耗 ≈ 一次首次调用（~10.5K tokens），符合"极低阈值、一次受控、不故意大量消耗"。

## 4. usage 无法获取时的行为

安全停止（interrupt + budget_stopped + `budget_usage_unobservable` 回执），评价层归 `budget_stopped` → verdict=**unresolved**（资源保护，不是 Agent 失败）。绝不无限制执行。

## 5. 金额成本是否可观测

**不可观测，保持诚实**（M2 调查结论）：
- maas.qianwenaiapi.com 无公开定价页（/pricing、/docs、/v1/pricing 全 404）
- litellm 价格表无 `qwen3.8-flash`/`openai/qwen3.8-flash` 条目（→ accumulated_cost 恒 0 的根因，M4.2 已证）
- litellm 有 `dashscope/qwen3.8-flash`（input $0.15/M、output $0.47/M）——**是 dashscope 官方价，非本 MaaS 价，不冒用**
- 结论：保留 `cost_observable=False`；不换算未经确认的金额；金额预算不宣称生效。**Token 闸是当前唯一有效防线**（真实超限中断已验证）

## 6. 测试结果

- **M43 预算套件 18/18**（8 场景全覆盖 + 评价归因）
- 全量回归：pilot 30 + informed 25 + reasoning 20 + feedback 27 + action_outcome 20 + adaptation 16 + execution_evidence 10 + work_m1 24 + bridge 31 + agent_env 18 + m42 22 + m43 18 + taskloop_loop 52 —— **全绿**
- 真实超限验证 **6/6**

## 7. 尚存的绕过路径（如实清单）

1. **`max_tokens_per_run=None`（未配置）时闸完全关闭**——设计为 opt-in；宿主配置是唯一启用点。若要"默认安全"可改为默认值（待宿主决策，未擅自改）
2. **宽限期内无监督执行**：首次 LLM 调用前（≤60s）闸无法观测——结构性限制（stats 由 server 在首次调用后才产出）；真实消耗上限=宽限期内的调用量（实测 ~10-15K tokens）
3. **usage 观测依赖同机文件**：跨机部署 → 安全停止（不会无限执行，但也无法完成需要预算余量的长任务）
4. **interrupt 验证窗口 3 拍**：极慢的 server 响应可能误报 unconfirmed（如实保守——不会假装已停）
5. **金额闸仍无效**（见 §5）——需要 MaaS 官方价格来源后配置

## 8. 执行原则遵守确认

零生产写入；无批量真实任务（仅一次受控验证 ~10.5K tokens）；评价标准未改（unresolved≠failed 语义保持）；Mock 验证与真实验证分开报告；interrupt 失败不假装成功（4b 实锤测试）。
