# FAS_COLLABORATIVE_WORK_M33_DELIVERY_20261120.md
## Action Outcome Learning（R-协作 M3.3）

**日期**：2026-11-20　**前置**：M0-M3.2 完成
**新增**：`tests/test_collab_action_outcome.py`（20 断言全绿）+ `collab_eval.py` 扩展（evaluate_action_outcome / action_outcome_fields / _relevance / _cts ~150 行）+ `recall_full` 三元组 + `taskloop_host.py` per-task verify_retry_cap + `app.py` ao 落图
**模式**：常规。零 LLM、零生产写入、零真实 OpenHands。

---

## 1. M3.2 修改前后的真实行动数据流

### 修改前（M3.2 结束时）
```
guidance_append（M3.2）
    ↓ AgentTaskEnv(brief+guidance) → initial_message → Agent 执行
    ↓ TaskLoop 台账（steps_log/claims_vs_evidence/met_by_observation）
    ↓ _tl_on_terminal → task_outcome + collab_experience 节点
    ↓ ❌ 事前 reasoning 与实际结果无结构化对照
    ↓ ❌ guidance 的采纳/执行/效果/归因无记录
    ↓ ❌ verify_retry_cap_override 未接入 TaskLoop 构造
```

### 修改后（M3.3 新增）
```
guidance_append → Agent 执行 → 台账
    ↓ _tl_on_terminal:
        ① evaluate_action_outcome → 四维分离评价
        ② adopted 回填 index（M3.2 缺口补齐）
        ③ Collab_ao_* 节点落图（type=collab_action_outcome）
        ④ 演进边 + 检索纳入 → 下一次 adapt 自动消费
```

## 2. 四维分离（adoption / execution / outcome / attribution）

| 维度 | 级别 | 来源 | 認識論 |
|---|---|---|---|
| adoption | agent_claimed | judge_adopted 词面命中率 | Agent 声明，不证明执行 |
| execution | taskloop_observed / unverified | TaskLoop steps_log | 独立可追溯 |
| outcome | achieved_verified / achieved_unverified / partial / failed / unknown | claims_vs_evidence + met_by_observation | 结果观测级 |
| attribution | correlational / insufficient | 无对照实验不宣称因果 | 如实标注 |

**六条认识论禁止自动成立**（逐条实现为代码条件）：采纳≠执行、执行≠核验、核验≠有效、成功≠指导导致、失败≠指导无效、一次有效≠普遍有效。

## 3. 逐 guidance 行判定（不用总 verdict 掩盖）

`evaluate_action_outcome` 按 guidance 行的**语义类型**分别判定：
- 检查类（"重新确认/排查/确认"）→ 台账 completed+核验 → **supported（observed）**
- 验证类（"可核验证据/测试"）→ **一律 unresolved**（Agent 声明不构成独立证据——认识论纪律；'tests passed' 措辞不豁免）
- 规避类（"避免"）→ 台账 completed → **supported（inferred）**；否则 unresolved
- 无法分类 → unresolved（不编造匹配）

`guidance_effect`：全行 supported→effective；部分→**mixed**；全失败→ineffective；其余→unresolved。

## 4. 新增认知图节点与关系

```
Collab_ao_<tid>_<ts>（episodic，type=collab_action_outcome）
  attrs: goal/guidance_effect/attribution/adoption_status(声明级)/
         execution_status(台账观测级)/outcome_status(结果观测级)/
         guidance_lines(逐行判定)/feedback/epistemic_status/evidence_refs
  边: Collab_ao —[观测]→ Task_outcome   （行动效果来自哪次执行）
      Collab_ao —[针对经验]→ Collab_xxx （针对哪条经验）
      activation=0.8 + mark_active（进前沿可检索）
```

## 5. recall_full → adapt 的闭环

`recall_full` 的 type 列表扩展为三值（experience/reasoning_feedback/**action_outcome**）→ action_outcome 按 `guidance_effect` 映射 feedbacks kind（action_effective/ineffective/mixed/unresolved）→ `adapt_collab_action` 消费：
- `action_effective` → action_guidance："此前同类行动指导曾有效——优先沿用该指导框架"
- `action_ineffective` → verification_requirements："需补充缺失环节"
- `action_unresolved` → evidence_requirements："需提供独立可核验证据"
- `action_mixed` → 分列（supported 部分沿用 / unresolved 部分补验）

**无关防线**改进：adapt 的相关性判定改用 **fb.goal 字段**（而非 feedback 摘要）——此前 feedback 摘要与 brief 词面交集被大文档稀释（M3.2 实锤）；goal 是经验的原始主题，词面更精准。

## 6. retry cap 专项

`verify_retry_cap_override` 由 unresolved 历史反馈触发（M3.2 注册 → 本轮补齐 host 构造传递）。approve 分支构造 TaskLoop 时从 idx[tid]["action_adaptation"] 读取 override → per-task config（**不污染全局 config**）。R1/R2 断言验证结构传递。

## 7. 全量回归

**test_collab_action_outcome 20/20 全绿**（新增）。全量回归 126/129（新增 3 文件：agent_env/collab_eval/taskloop_host 各扩展 + collab_eval 补 json import；唯一 3 失败为已定性伪影：test_activities A8a 沙箱音频、test_voice_loop B4 ASR 幻觉、test_supply_expansion ② 时间敏感——与本链路零关联）。

## 8. 生产隔离确认

全程 tmp index/ledger/图 + Mock Server；生产 data 零读写；taskloop.enabled 未开启；无 LLM/Token/安装。

## 9. 能力边界（诚实声明）

1. **规则化判定**——四维评价均为规则组合，非语义推理（如实标注）
2. **attribution=correlational**——无对照实验不宣称因果（任务书 §四硬约束的代码化）
3. **verify_retry_cap 的行为差异**——Mock 场景验证结构传递，真实行为差异需真机
4. **execution 仅覆盖 TaskLoop 步骤**——Agent 侧的实际操作（跑了什么测试、改了什么文件）依赖 Agent 自主执行，FAS 无法独立核验（如实标注）

## 10. M3.3 验收对照

| 验收项 | 状态 |
|---|---|
| 行动指导可独立追溯 | ✓（guidance_lines 逐行 + adaptation_basis 引用 fb 节点） |
| 四维分别记录 | ✓（A1-A4/B1 断言） |
| Agent 声明不升级为执行事实 | ✓（D1 断言） |
| 任务成功不升级为指导有效 | ✓（E1 attribution=correlational） |
| 行动结果形成新认知图经验 | ✓（J1 collab_action_outcome 节点） |
| 新经验自动参与下一次指导 | ✓（K1/K2 recall_full→adapt 闭环） |
| 当前可靠观测修正历史指导 | ✓（I1 fresh_evidence 场景） |
| 无关经验不影响行动 | ✓（K3 负对照） |
| 恢复不丢失关联 | ✓（guidance_append 进 state/restore，A8/A9） |
| 全程生产隔离 | ✓ |
