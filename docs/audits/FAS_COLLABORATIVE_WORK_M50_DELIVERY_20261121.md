# FAS_COLLABORATIVE_WORK_M50_DELIVERY_20261121.md
## Collaborator Modeling Foundation（R-协作 M5.0）

**日期**：2026-11-21　**前置**：M0-M4.4
**新增**：`FAS-Cognitive/collab_model.py`（协作者认知模型，~430 行）+ `tests/test_collab_m50_model.py`（28 断言）
**修改**：`app.py`（终态集成 + 经验身份字段）、`taskloop_host.py`（propose_goal 画像检索 + **补上从未定义的 logger**——5 处潜伏 NameError 隐患）
**模式**：Mock/离线，零 LLM、零真实 Token、零生产写入。

---

## 1. Collaborator 实体结构（§九.1）

KG 节点（**semantic 空间** `label=declarative-semantic`——对协作者的认识是脱离单次任务的持续事实，非情景事件）：

```
Collaborator_<cb_hash>  type=collab_collaborator
  身份：collaborator_id / provider / model / agent_type / endpoint_host
  时间：first_seen / last_seen
  counters：behavior / capability / reliability / resource / uncertainty
  processed_tasks：[]（幂等账本）
  epistemic_status=observed / trust=observed
  边：Collaborator —[协作于]→ Collab_experience（原始历史可追溯）
```

## 2. 身份识别策略（§九.2）

- **稳定键**：`sha1(provider|model|agent_type|endpoint_host)[:12]`——配置变化（如 api key 更换、路径调整）不影响身份；**不同 model 不合并**
- **来源**：`identity_from_env_state(env_state)`——终态时从 `agent_settings.llm` 提取（`openai/` 前缀 + base_url → openai-compatible）
- **敏感信息零入图**：endpoint 只存 host（`urlparse().netloc`），api_key 不读不存（4b 实锤）
- **缺身份**：provider/model=unknown 如实记录（4/6 验证），不猜测

## 3. 五维实现（§九.3，分立保留、不压缩总分）

| 维度 | 统计 | 关键纪律 |
|---|---|---|
| Behavior | guidance_adopted_**claimed** / adopted_**verified** / partial / ignored | 声明级与执行级**分字段**（13 验证；M3.3 的 adoption_status 与 guidance_evidence observed 分流） |
| Capability | 按 task_category（词面规则 6 类零 LLM）：attempts / **verified_success（只计独立核验）** / partial / failed / unresolved / budget_stopped | final_response 与 TaskLoop completed 单独都不构成正确性证明（9 验证） |
| Reliability | claimed_completion / verified_completion / **claim_evidence_gap** / unresolved | unresolved 不计 failed（10） |
| Resource | completed_tokens/durations（滚动窗口 20）/ budget_stopped_n / unobservable_n | **截停消耗不入 completed_tokens**——不当任务真实需求（11b） |
| Uncertainty | sample_n / evidence_count / independent_verification_count / **conflicting_categories** / confidence（派生） | 置信度=样本×独立核验的函数（no_data/very_low/low/medium/high），非人为赋值；各类别独立置信度 |

## 4. 历史协作经验迁移（§九.4）

`rebuild_collaborator_model(kg)`：
- 扫描 collab_experience / collab_action_outcome / collab_reasoning_feedback
- **同 task_id 多节点归并为一个任务样本**（experience 主记录 + ao/feedback 计 evidence，不重复计数——7 验证）
- 历史节点无 provider/model（M4.4 前不记录）→ **unknown 桶实体**，不强行归属（6 验证）
- **可重复运行**：幂等键 + processed_tasks 去重，重复重建不产生重复实体/统计（19 验证）
- 不伪造：历史 unknown 与当前可识别协作者（有 env_state 记录的）**保持分离**——M4.1 之前的 mock 时代经验（无 LLM 真实身份）不会被算进 qwen3.8-flash 画像

**历史数据实际恢复情况**：本轮在隔离测试 KG 上验证了迁移机制（3 任务 5 节点 → 1 unknown 实体、多节点归并、幂等重建）。**生产 KG 未执行重建**（不修改真实生产长期记忆——执行原则）；生产接入时运行 `rebuild_collaborator_model(生产kg)` 一次即可。

## 5. 画像持续更新机制（§九.5）

`_tl_on_terminal` 终态段（评价落图后独立 try，失败不拦主链）：
1. `identity_from_env_state` 取身份 → 经验节点写回 provider/model/endpoint_host（**M5.0 起的新经验自带身份**——未来重建可精确归属）
2. `update_collaborator_model` 五维幂等更新
3. 同 task_id 重复回调零副作用（集成-4 实锤）

**冲突处理**：同类别 verified_success 与 failed 并存 → 两者保留 + `conflicting_categories` 标注（15 实锤）——新的一次结果不删除旧认识。

## 6. propose_goal 集成（§九.7）

- `recall_collaborator(kg, text)` → 当前协作者五维视图 + `capability_note(category)` 措辞（"有 N 次独立核验成功——历史支持较充分，**仍需本次独立核验**" / "历史样本不足——更谨慎核验策略" / "无历史记录——证据未知"）
- `collaborator_ref` 随提案登记（可追溯）+ reply 注记
- **不绕过**：预算语义不变（20 验证）、不自动改预算、画像不替代实时核验、低置信度只作参考

## 7. 测试结果（§八 20 场景）

**M50 套件 28/28**（A 身份 4 + B 迁移 5 + C 更新语义 10 + D 集成 6 + 预算隔离 1 + 终态集成 4）+ 全量回归 **363/363**（16 文件）。

顺带修复既有隐患：`taskloop_host` 的 `logger` 从未定义——M2/M3.2/M4.4/M5.0 共 5 处异常分支的 `logger.debug` 一旦触发即 NameError（本轮 collab_model import 错误实际触发暴露）。

## 8. 实际形成的协作者画像示例（§九.9，离线测试数据）

```
collaborator_id: cb_3f2a…（openai-compatible|qwen3.8-flash|openhands|maas.qianwenaiapi.com）
behavior:       guidance_tasks=2, adopted_claimed=1, adopted_verified=1
capability:     testing {attempts=7, verified_success=3, failed=1,
                         budget_stopped=1, unresolved=2, confidence=medium}
                （conflicting_categories=["testing"]——3 成功与 1 失败并存）
reliability:    claimed=2, verified=1, claim_evidence_gap=1
resource:       completed_n=3, token_avg≈115K, token_max=130K,
                budget_stopped_n=1, unobservable_n=1
uncertainty:    sample_n=7, evidence_count=7, independent_verification_count=3,
                confidence=high（由样本派生）
```

## 9. 尚未具备证据的能力（§九.10，诚实清单）

1. **生产 KG 未执行历史重建**（隔离测试验证机制；生产接入待宿主授权——不修改真实生产记忆）
2. **environment/configure 类任务零样本**——画像 unknown，任何"环境配置能力"判断都无依据
3. **guidance_adopted_verified 样本极少**——执行级采纳的观测依赖 M3.4 evidence 关联（词面级）
4. **endpoint_host 维度未参与跨部署识别**——同一 MaaS 换域名会被视为不同协作者（保守正确：不猜测等价性）
5. **capability_note 不含自动策略执行**——只是措辞参考，谨慎核验策略本身由宿主/用户决策

## 10. 状态区分声明（§九 末）

- **已实现**：collab_model 全部接口 + 终态/提案集成
- **离线测试通过**：28/28 断言（Mock KG）
- **历史数据实际恢复**：隔离测试 KG 上验证机制；生产 KG 未运行
- **真实 Agent 验证**：本轮零真实 Token（任务书要求）；画像的真实数据填充依赖后续 M4.1 式真实任务自然积累
