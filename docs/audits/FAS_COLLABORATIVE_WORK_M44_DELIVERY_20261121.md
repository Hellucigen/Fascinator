# FAS_COLLABORATIVE_WORK_M44_DELIVERY_20261121.md
## Default-Safe Collaboration & Resource-Aware Learning（R-协作 M4.4）

**日期**：2026-11-21　**前置**：M0-M4.3
**新增**：`tests/test_collab_m44_resource.py`（22 断言，Mock/离线零 LLM）
**模式**：Mock/离线优先。零 LLM、零真实 Token、零生产写入。

---

## 1. 默认预算是否真正生效（§二）

**生效**。预算解析 `_resolve_budget(cfg)`（taskloop_host）：

| 配置 | 行为 |
|---|---|
| `agent_max_tokens_per_run` 未设置 | **默认档 300,000 tokens**（default）——不再绕过 |
| 设置数值 | custom（用指定值） |
| 设置 `"off"` | **显式关闭**——可识别配置行为，不是默认状态 |
| `agent_default_tokens_per_run` | 覆盖默认档数值 |

**默认值依据真实样本**（非拍脑袋）：M4.1-M4.3 会话实测——正常完成的简单修复任务 8-16 万 tokens（中位数 ~13 万）；失控跑法（同任务无指导 4.5 分钟）~60 万。300K = 正常中位数 ~2 倍：正常任务有余量完成，失控跑法被截停并成为资源经验。

**受保护的任务入口**：`taskloop_host._build_env`（agent 适配器唯一创建入口——propose_goal/祈使直起步/队列消费全部经过）。**恢复路径同样受保护**（`_rebuild_env`）：custom 用创建时值（不随宿主配置漂移）、off 保持、**旧任务（M4.4 前创建、无预算记录）恢复时应用默认档**——不允许通过恢复意外绕过。

## 2. 预算如何跨恢复与重试保持（§二.5）

- `budget_stopped` 进 env_state 持久化（M4.2/M4.3 已有）→ 重试立即拒绝、重启后恢复仍拦截
- M4.4 新增 `budget_mode`（default/custom/off）持久化——预算**语义**跨恢复一致（4c-2/4d/4e 验证）

## 3. 资源经验如何写入（§三）

`collab_experience` 节点新增字段（全部真实观测值，不写估算成本）：

| 字段 | 来源 |
|---|---|
| token_input / token_output / token_total | `usage_info`（server events 观测） |
| usage_observable | False=观测链不可用（无 token 数字——不编造） |
| budget_cap / budget_mode / budget_stopped | env_state |
| execution_duration | submit → responded 真实秒数 |
| **outcome_kind** | **五分类**：completed / partial / agent_failed / budget_stopped / unresolved——预算与观测截停**不混入** Agent 失败 |
| evidence_level | ledger_verified / claims_unverified / partial_observed / no_outcome |

## 4. 后续提案如何使用资源经验（§四）

`collab_eval.recall_resource_experience(kg, text)`（纯规则、零 LLM、可解释）：
- 相似任务统计：sample_n / success_rate / budget_stop_rate / unobservable_rate / token_avg / token_max / duration_avg
- 建议规则（保守措辞，经验是参考不是规则）：
  - 曾发生预算中断 → "预估预算可上调至历史 max×1.5（**封顶**，防无限加码），或先拆分任务范围"
  - usage 多次不可观测 → "先解决观测问题，不要盲目重试"
  - 成功率高且 token_max 低 → "可采用较低预算"
- **低样本纪律**：n=1 → confidence=low + "低置信度，仅作参考，不构成调整依据"；n=0 → 空结果不编造
- `propose_goal` 集成：resource_estimate 随任务登记（可追溯）+ reply 附带置信度注记——**预算本身由配置决定，经验只是参考信息**（不自动改预算）

## 5. 测试结果（§五 10 场景）

**M44 套件 22/22** + 全量回归 **335/335**（pilot 30 + informed 25 + reasoning 20 + feedback 27 + action_outcome 20 + adaptation 16 + execution_evidence 10 + work_m1 24 + bridge 31 + agent_env 18 + m42 22 + m43 18 + m44 22 + taskloop_loop 52）。

关键断言：缺省预算自动生效（1/4a）✓ off 可识别（3/4b）✓ custom 恢复不漂移（4c-2）✓ 旧任务恢复上闸（4d）✓ 终局保持（5）✓ budget_stopped 经验不误判 failed（6/11）✓ 不可观测如实落图（7）✓ 统计正确（8）✓ 低样本不强结论（9）✓ 提案携带资源参考（10/10b/10c）✓

## 6. 当前能力边界

1. **单一默认档**：尚无分档系统（任务书允许"少量简单档位"）——现有样本（正常 8-16 万 vs 失控 60 万）支持单档 300K；分档待更多 outcome_kind 数据积累
2. **资源经验词面检索**：与 M2 经验回忆同源（2-gram），语义级相似需要 embedding/LLM（未引入——任务书禁止额外 LLM 调用）
3. **预算调整是参考不是自动**：propose_goal 不自动改预算——需要宿主/Haru 基于建议显式配置（保守：自动加码有失控风险）
4. **金额仍不可观测**（M2/M4.3 结论保持）：token 是唯一可执行预算单位
5. **预算中断任务的 token 统计单独标注**：截停值 ≤cap，不是任务真实需求（recall_resource_experience 注释与实现均区分）
