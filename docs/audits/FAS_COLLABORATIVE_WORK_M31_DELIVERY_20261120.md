# FAS_COLLABORATIVE_WORK_M31_DELIVERY_20261120.md
## Reasoning-Outcome Feedback（R-协作 M3.1）

**日期**：2026-11-20　**前置**：M0/M0.5/M1/Pilot/M2/M3 完成
**新增**：`tests/test_collab_reasoning_feedback.py`（27 断言全绿）+ `collab_eval.py` 扩展（evaluate_reasoning_outcome ~90 行 / FBDuplicate / recall_full 三元组 / build_reasoning feedbacks 参数）+ `app.py` fb 落图接线
**模式**：常规。零 LLM、零生产写入、零真实 OpenHands。

---

## 1. 修改前实际数据流（源码核对）

```
propose_goal（expected+reasoning → idx[tid]["expected"]，index 持久化）
    ↓ 审批 → TaskLoop 执行（台账：goals/steps_log/claims_vs_evidence）
    ↓ 终态 _tl_on_terminal：
        task_outcome 节点（台账数字）
        collab_experience 节点（experience_fields——M1）
        ❌ expected.reasoning（事前判断）从未与台账证据对照
```
**缺口**：事前 reasoning 保留在 index 但从不被读回对照；终态链只产"结果"不产"判断反馈"；反馈无落图、无图关系、无法参与下一次 reasoning。

## 2. reasoning 生命周期（修改后）

``提案（propose_goal：expected+reasoning → index）→ 审批 → 执行（台账证据）→
终态 _tl_on_terminal：evaluate_reasoning_outcome（事前判断 vs 台账证据对照）
→ Collab_fb_* 反馈节点（episodic）+ 三条图关系 → 反馈进入 recall_full
→ 下一次 propose_goal 的 reasoning.judgment 自动引用反馈 → 循环``

## 3. feedback 评价机制（evaluate_reasoning_outcome，纯规则零 LLM）

| 判定 | 依据（可验证锚点） |
|---|---|
| **supported** | 行动层判断（"重新确认/排查"）+ 台账 `completed` 且 `met_by_observation>0`（确认行动被执行并被核验——**行动级证据**，结论内容仍标注声明级） |
| **contradicted** | 预期结果条目（expected.expected）与观测明确矛盾：`agent:responded ∈ unmet` 或 status=blocked/error（Agent 未产出回复，预期被推翻） |
| **unresolved** | Agent 声称完成但 `claims_vs_evidence=False`（不采信）；宽泛判断无法与台账建立对应（不编造匹配）；partial 未在观测覆盖内 |
| **混合** | partial 的 met 覆盖内条目 supported + 超出覆盖条目 unresolved → epistemic=mixed |

**任务结果≠判断质量**（§3.2 表格机制化）：verdict 不直接映射——failed 时行动结果条目如实 contradicted 但**事前问题判断保持 unresolved**（D1 断言）；success 时结论层若仅声明级仍 unresolved（C1/C2 断言）。

## 4. 反馈节点与图关系

```
Collab_fb_<tid>_<ts>（episodic，type=collab_reasoning_feedback）
  attrs: prior_judgment/prior_approach/supported/contradicted/unresolved/
         evidence_refs/feedback/epistemic_status/confidence_basis/
         expected_ref（原始 reasoning 完整快照——不覆盖）/trust=observed+judgment
  边: Collab_fb —[评价于]→ Task_outcome   （反馈来自哪次工作）
      Collab_fb —[针对经验]→ Collab_xxx   （反馈评价哪条经验）
      activation=0.85 + mark_active（进前沿，可检索）
```

原始 reasoning 完整保留于 index 与 fb.expected_ref（G4 断言）。

## 5. 对下一次 reasoning 的实际影响（真实入口链验证）

`recall_full` 扩展：collab_reasoning_feedback 节点纳入检索（第三返回值 feedbacks）→ `build_reasoning` 新增 feedbacks 组合：
- supported 反馈 → judgment 追加"此前同类判断曾获台账证据支持——本次可沿用该判断框架，**但仍需当前观测确认**"
- contradicted 反馈 → "此前同类判断曾被证据推翻——**优先重新确认当前状态，不沿用旧结论**"

**H 场景实测**（真实 propose_goal 链）：第一次任务（事前 judgment="需重新确认缺口现状"）→ 反馈落图（supported）→ 第二次相关提案（新谓词集→新 tid，触发新提案而非 dupe）→ reasoning.judgment="**此前同类判断曾获台账证据支持——本次可沿用该判断框架，但仍需当前观测确认**；历史类似工作已完成且经台账核验——确认其结论是否仍适用于当前状态"——**反馈措辞真实出现在新判断中**（H2 断言）且 H3 要求当前观测确认（反馈不是永久事实）。

## 6. Control / Treatment / Negative 对照（因果）

| 组 | 输入 | reasoning 表现 |
|---|---|---|
| Control（无反馈） | 同目标、无 fb 节点 | judgment 仅经验组合措辞，无反馈引用 |
| Treatment（supported fb） | 同目标 + supported fb | judgment 追加"曾获台账证据支持" |
| Contradicted（推翻 fb） | 同目标 + contradicted fb | judgment 追加"优先重新确认当前状态，不沿用旧结论" |
| Negative（无关 fb） | 无关目标 | fb 不命中（I 断言） |

全部由真实被测代码产生变化（测试不预写判断）。

## 7. A-K 测试结果（27/27 全绿）

A supported×3 / B contradicted×2 / C unresolved×2 / D failed≠contradicted / E partial 分列×2 / F reasoning 缺失正常 / G 落图追溯×7（节点/关系/evidence_refs/expected_ref 保留）/ H 反馈影响下一次×3 / I 负对照 / J 更新证据 / K 重复终态不重复创建。

## 8. 回归结果

collab_pilot 30/30、experience_informed 25/25、experience_reasoning 20/20、work_m1 24/24、bridge 31/31、agent_env 18/18、taskloop_loop 52/52、thought_lifecycle_sim 11/11、exception_observability 14/14——**全绿**。

## 9. 生产隔离确认

全程 tmp index/ledger + 内存图 + Mock Server（真 HTTP 栈）；生产 data 零读写；taskloop.enabled 未开启；无 LLM/Token；无安装。

## 10. 能力边界（诚实声明）

1. **规则化对照**——judgment/approach 的锚点匹配基于行动动词与预期条目结构，非语义推理（如实标注）；语义级对照需 LLM（M4 接口形状已就位）
2. **结论层内容级验证仍缺**——Agent 声明的"缺口已补齐"在 Mock 下只能行动级支持，内容级需人工或独立测试记录（unverifiable 标注机制已就位）
3. **反馈不自动改变 approach 的数值**——只追加判断措辞与 approach 提示；行为级差异需真实执行
4. K 查重为节点级（同 task_id 的 fb 只建一次）——多轮重开同一任务的多轮反馈需 task_id+轮次复合键（留 M4）

## 11. 下一步建议

1. M4 最小接线：`_tl_on_terminal` 的 fb 产出接**主动分享通道**（终态判断反馈值得说时才说——复用既有频率闸）
2. M4.1：fb 的 contradicted 率纳入诊断面（`_tf_fail_count` 同款）
3. 真实 OpenHands 获批后：重跑 A-K（同断言换真实 base_url）+ 采集真实 reasoning-outcome 差异样本

## 12. M3.1 验收对照

| 验收项 | 状态 |
|---|---|
| 事前 reasoning 完整传递到终态 | ✓（G1a/G4） |
| 依据独立证据评价事前判断 | ✓（A/B/D——台账锚点） |
| 支持/推翻/无法确定三分 | ✓（A/B/C/D） |
| 任务结果≠判断质量 | ✓（D1/C1/C2） |
| 原始判断与历史证据完整保留 | ✓（G1b/G4） |
| 新反馈进入统一认知图 | ✓（G2/G6） |
| 后续提案自动利用反馈 | ✓（H1-H3，真实入口链） |
| 新证据修正旧判断 | ✓（J1） |
| 对照组成立 | ✓（§6） |
| 全程生产隔离 | ✓ |
