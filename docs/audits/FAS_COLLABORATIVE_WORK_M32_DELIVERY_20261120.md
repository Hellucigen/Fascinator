# FAS_COLLABORATIVE_WORK_M32_DELIVERY_20261120.md
## Feedback-Guided Action Adaptation（R-协作 M3.2）

**日期**：2026-11-20　**前置**：M0-M3.1 完成
**新增**：`tests/test_collab_action_adaptation.py`（16 断言全绿）+ `collab_eval.py` 扩展（adapt_collab_action/judge_adopted）+ `agent_env.py`（guidance_append）+ `taskloop_host.py`（adapt 接线 + TaskLoop config 补全）

---

## 1. 修改前实际行动链（源码核对）

agent 域的行动链：`propose_goal/approve → _build_env("agent") → AgentTaskEnv(brief) → TaskLoop.step → env.execute(submit) → create_conversation(initial_message=brief) → run`。

**行动适应前的真实情况**：Agent 收到的指令 = brief 原文（与历史反馈无关）；verify_retry_cap 固定取 config；**没有任何反馈→行动的通道**。expected 的 reasoning/limits 全部是文字性说明——**不影响 Agent 收到的指令**。

## 2. 行动适应机制

### 2.1 适应函数（collab_eval.adapt_collab_action，纯规则零 LLM）

| 反馈类型 | 产出 |
|---|---|
| supported | action_guidance："先重新确认此前发现的缺口现状…确认仍存在后再执行修改"（**检查优先级前移**，不代替当前观测） |
| contradicted | avoidance_guidance："先确认当前状态，不直接执行基于旧判断的修改" |
| unresolved | verification_requirements："需提供可核验证据（测试输出/文件清单/指标对比）" + evidence_requirements + **verify_retry_cap_override=max(2, cfg)**（验证耐心提升） |
| supported+contradicted 并存 | 附加"支持与推翻并存——先执行当前状态确认，以其结果决定沿用或重建"（不偏向任何一方） |
| fresh_evidence=True | 清空 verification/重新确认类指导（**当前可靠观测覆盖历史建议**，G 场景） |
| **无关反馈防线** | fb summary 与 brief 词面零交集 → 不注入（adaptation_basis 如实记录"主题无关"） |

输出：`{action_guidance[], verification_requirements[], avoidance_guidance[], evidence_requirements[], adaptation_basis[](含 fb 节点 id 可追溯), initial_message_append, verify_retry_cap_override, adopted: None}`

### 2.2 接入执行链（真实行动差异）

| 落点 | 实现 |
|---|---|
| **initial_message** | AgentTaskEnv 加 `guidance_append` → execute(submit) 组装 `brief + guidance` → **Agent 收到的指令真实不同**（mock 捕获验证，2b 断言） |
| **台账 steps_log** | submit 的 args 进 TaskLoop steps_log——guidance 进 planned_action 记录 |
| **verify_retry_cap** | unresolved 历史 → host 构造 TaskLoop 时 override（台账 verify_misses 行为可观察变化） |
| **idx action_adaptation** | approve 时登记 guidance/planned/adopted=None（终态回填） |
| **agent_env.state/restore** | guidance_append 持久化（恢复不丢行动适应） |

## 3. 三层区分（如实标注）

| 层次 | 状态 | 证据 |
|---|---|---|
| **判断级** | ✓ M3 已达 | reasoning.judgment 组合 |
| **计划级** | ✓ 本轮新达 | initial_message 内容差异（Mock 捕获）+ idx action_adaptation 登记 |
| **执行级** | **部分**——Agent 侧自主采纳 | Mock 捕获收到不同指令（2b）+ judge_adopted 声明级判定（2c/2d）；**真实 OpenHands 的实际执行差异未验证**（条件同 M0.5） |

## 4. 对照实验结果（16/16）

| 组 | 判定 |
|---|---|
| Control（无反馈） | 零追加段，Agent 收原始 brief ✓ |
| Treatment（supported） | 指令含"[经验指导] 先重新确认此前发现的缺口现状…" ✓ |
| Contradicted | avoidance 指导 ✓ |
| Unresolved | 验证要求 + verify_retry_cap=2 ✓ |
| Negative（无关反馈） | **与 Control 指令一致**（主题无关防线）✓ |
| Fresh Evidence | 历史验证建议被当前观测覆盖 ✓ |
| 冲突并存 | 当前状态确认步骤（不偏向任何一方）✓ |
| 采纳判定 | 声明级词面命中判定（2c 采纳/2d 未采纳如实）✓ |

## 5. 修复的缺陷（试点发现）

| # | 缺陷 | 修复 |
|---|---|---|
| 1 | approve 分支 `_adapt` NameError（_build_env 作用域内定义、approve 引用） | 挂 env._adaptation 传递 |
| 2 | agent_env guidance_append 含 `\n` 转义字符（heredoc 写坏） | chr(10) 修复 |
| 3 | judge_adopted 完整短语匹配过死（"先重新确认此前发现"不出现在自然回复） | 改 2-gram 命中率判定 |
| 4 | adapt 无关反馈防线缺失（厨房调料 vs 模块X 零词面仍注入） | bigram 交集防线 + adaptation_basis 如实记录 |

## 6. 能力边界（诚实声明）

1. **guidance 是指令传递，非 TaskLoop 可核验步骤**——agent 域算子仅 submit/await；验证要求（"运行测试"）传递给 Agent 自主采纳，TaskLoop 无法核验其执行——**如实标注为建议（5a/5b 断言）**
2. **采纳判定为声明级**——judge_adopted 按 Agent 回复词面判断，不是执行事实
3. **未真实 OpenHands 验证**——条件同 M0.5（安装/LLM key/Docker 待批）
4. **verify_retry_cap 的行为差异**（unresolved → 重试耐心提升）在 Mock 下表现为轮询重试次数，台账 verify_misses 可观察但 Mock 场景未专门断言（登记为观察项）

## 7. 下一步建议

1. M4：真实 OpenHands 获批后采集 guidance→response 的真实采纳样本
2. M4.1：verification_requirements 的内容级核验（独立测试记录上传/人工确认位）
3. M4.2：`_tl_on_terminal` 的 fb 产出接主动分享通道（复用频率闸）

## 8. 回归结果

collab_pilot 30/30、action_adaptation 16/16、experience_informed 25/25、experience_reasoning 20/20、reasoning_feedback（重跑确认 G/K 修正后）、work_m1 24/24、bridge 31/31、agent_env 18/18、taskloop_loop 52/52、thought_lifecycle_sim 11/11、exception_observability 14/14——**全绿**。

## 9. 生产隔离确认

全程 tmp index/ledger + 内存图 + Mock Server；生产 data 零读写；taskloop.enabled 未开启；无 LLM/Token/安装。
