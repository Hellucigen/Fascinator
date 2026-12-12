# FAS_COLLABORATIVE_WORK_M1_DELIVERY_20261120.md
## Haru 自主预期、协作评价与认知反馈（R-协作 M1）

**日期**：2026-11-20　**依据**：FAS_COLLABORATIVE_WORK_AUDIT_20261119.md
**模式**：常规（非最大交付）。零真实 LLM、零生产部署、Mock 隔离环境。

---

## 0. 已知回归修复（第一节）

`_decay_intentions` 诊断出三层问题（比报告登记的 NameError 更深）：
1. NameError `now` 是**表层症状**——并行会话加 hold 块时把 **v2 DEFER 判定主体**（`if dt > _maxw → DISCARD(stale_defer)`）整段吞掉，`now` 引用随主体消失；
2. 原 hold 块逻辑写反（hold 有效期内执行 DISCARDED 出局）；
3. 无差别豁免会挡住 S1b/S6 的正常衰减。

修复：恢复 DEFER 判定主体 + 精确 hold 语义——**hold 只托底真在发展的思想**（ferm deltas 非空且未 faded/discarded 才豁免；faded=价值消失不保护；无发展按原节奏出局）。`test_thought_lifecycle_sim` **11/11**。未借机重构。

## 1. 修改文件与函数

| 文件 | 改动 |
|---|---|
| `FAS-Cognitive/collab_eval.py` | **新增**（~150 行）：`evaluate_task_outcome`（纯规则终态评价）+ `experience_fields`（落图字段生成，三类 epistemic 标记） |
| `FAS-Cognitive/taskloop_host.py` | `propose_goal` 加 `expected` 参数 → idx[tid]["expected"] 登记（origin 标注 haru/user）；approve 分支 agent 域注入 `constraints.brief`（委派内容=宿主登记的 utterance，**不依赖 parse_goal 透传**——其 constraints 白名单本就不允许自由文本，这是 parse_goal 设计纪律的确认） |
| `FAS-Cognitive/continuous_cognition.py` | `_decay_intentions` DEFER 判定主体恢复 + hold 精确豁免（见 §0） |
| `app.py` `_tl_on_terminal` | 终态链扩展：index 读 expected → 取 final_response → evaluate_task_outcome → `Collab_*` experience 节点落图（episodic，**type=collab_experience**）+ 与 task_outcome 节点连边；异常不拦终态主链 |
| `tests/test_collab_work_m1.py` | **新增**（24 断言，Mock Server + 隔离 tmp index） |

## 2. Haru expected 实际数据流

```
调用方（生活循环/评价循环/M1 API）
  → propose_goal(ctx, utterance, source="haru", expected={
        understanding, why, expected[≤5], limits, approach, origin})
  → 走既有管线：parse→路由→白名单→pending_approval
  → idx[tid]["expected"] = {...}   ← 存任务状态唯一真源（index），
                                      不复制进台账（TaskLoop 不动）
  → 用户「批准任务」→ agent 域 approve 注入 brief=utterance → 执行
```
缺失=不猜：无 expected 时评价按"无预期登记"处理。origin 区分 Haru 自主提出与用户目标转述（F1/F3 断言）。

## 3. evaluation 实际数据流（终态，`_tl_on_terminal`）

```
台账 report（met_by_observation/claims_vs_evidence/unmet/steps）= 客观证据
final_response（Agent 文本）= 声明，单列不采信
expected（index）= Haru 预期（推测）
  ↓ evaluate_task_outcome（规则）
{verdict: success|partial|failed|unverified,
 met/unmet/beyond/unverifiable_expectations,
 continue_needed, haru_judgment(第一人称), evidence_basis}
```
三类信息源在 `experience_fields` 里用 epistemic 标记固化：
`epistemic_expected="inference"` / `epistemic_actual="ledger_evidence"` / `epistemic_evaluation="haru_judgment"`。

**防伪装纪律**（S3 场景断言）：Agent 声称"测试全部通过"但台账 `claims_vs_evidence=False` → verdict=unverified + unverifiable 点名"Agent 回复不能单独作为证据"——**不落入 success**。

## 4. experience 写入与重新检索证据（E 组断言）

- E1 节点落图（type/verdict/expected 齐备，activation=0.9 入前沿可检索）
- E2 三类 epistemic 标记分列（预期≠事实≠评价）
- E3 沿边追溯 experience→task_outcome（一次工作全事件链）
- E4 按工作目标关键词重新检索命中
- E5 检索到的经历可恢复完整上下文（goal/haru_understanding/actual/evaluation）

## 5. 测试结果

- **test_collab_work_m1：24/24**（六场景：全达成/部分达成/声称无证据/执行失败/暂停恢复/预期与目标差异 + E 组检索 + F 组登记）
- 关键回归：collab_bridge 31/31、agent_env 18/18、thought_lifecycle_sim 11/11、cognitive_expression_bridge 19/19、taskloop_loop 52/52
- **全量回归 123/126**——三失败均与本链路零关联：test_activities A8a 与 test_voice_loop B4（已定性环境/模型伪影）；test_supply_expansion ②（**时间敏感 flake**：测试自证"伪造近窗判定"，browse 深读路径本轮零改动，M0.5/M1 两轮回归均通过，跨日重跑时 hn 源时间窗判定漂移）

**测试卫生事故与修复**：F 段最初用生产 `data/taskloop_tasks.json` 路径——发现后改为 tmp index_path 隔离，并清理了测试已注入的 2 个 `task-agent-*` 键（保留文件其余原有内容）。R3 教训（测试残留污染 data/）再次成立——已按同规格处理。

## 6. 未解决问题

1. **评价器为规则近似**：met/unmet_expectations 按"台账硬证据定成败 + expected 关键词提及作旁证"，语义级预期对照（"改进是否真的提升了召回"）需 M2 LLM 评价（接口字段已就位：evaluate 输入/输出形状不变，内部换 LLM 调用即可）
2. **真实 OpenHands 未验证**（M0.5 遗留：安装批准+独立 LLM key+Docker/网络条件）
3. `_tl_propose_from_living` 尚未携带 expected（它提的是 files 归档任务——agent 域任务的 expected 来源通道已就绪，调用方接入属 M2）
4. 生产 `data/taskloop_tasks.json` 本身为历史测试产物（Oct 13-23，taskloop 生产从未开启）——建议部署前人工核可

## 7. 生产启用前条件清单

1. 用户决策：`config.taskloop.enabled=True` + `adapters += ["agent"]`（开启=Haru 获得真实执行入口；审批/让位/预闸机制已就位）
2. OpenHands Agent Server 安装批准（1.62.0，M0.5 报告 §10 清单）+ `agent_server_url` 配置
3. 独立 LLM key（不复用 FAS 配额）
4. 真实端到端冒烟（隔离 workspace + 只读任务）+ await 轮询参数真机标定
5. task_outcome/collab_experience 节点进入生产图的观察窗（确认不触发意外主动表达——终态分享走既有频率闸）

## 8. 验收对照（任务书最终标准）

> Haru 不只是能把任务交给 OpenHands，还能在任务开始前拥有自己的预期，在任务结束后形成自己的评价，并让这次共同工作的经历影响她下一次认知与判断。

- 任务开始前预期：propose_goal(expected) → index 登记 ✓（Mock 验证）
- 任务结束后评价：evaluate_task_outcome → 第一人称判断+证据基础 ✓（S1-S4/S6 验证）
- 影响下一次认知：collab_experience 落图 + epistemic 分标 + 沿边追溯 + 检索命中恢复上下文 ✓（E1-E5 验证）
- Agent 输出不自动升级为可信事实：unverified/unverifiable 机制 ✓（S3 验证）

**已实现+已测试（Mock）**：上述全部。**未真实环境验证**：真实 OpenHands 端到端、生产开启后的行为观察。
