# FAS_COLLABORATIVE_WORK_M34_DELIVERY_20261120.md
## Execution Evidence & Behavioral Verification（R-协作 M3.4）

**日期**：2026-11-21　**前置**：M0-M3.3
**新增**：`tests/test_collab_execution_evidence.py`（10/10）+ `collab_eval.py` 扩展（collect_execution_evidence / associate_guidance_evidence）+ `agent_env.py`（received_initials + state/restore）+ `app.py`（evidence 采集/关联/attrs）
**模式**：常规（非最大交付）。零 LLM、零生产写入、零真实 OpenHands。

---

## 1. 修改前数据流（审计确认）

```
guidance_append（M3.2）→ initial_message → Agent 执行 → final_response
    ↓ _tl_on_terminal:
        evaluate_task_outcome（M1）
        evaluate_reasoning_outcome（M3.1）
        evaluate_action_outcome（M3.3）← 无 evidence_list 参数
    ❌ 台账 steps_log 的逐步核验记录未被采集为独立证据
    ❌ guidance 行与证据无关联
    ❌ Agent 收到的指令未被记录为 externally_observed 证据
    ❌ evidence_refs 在 guidance_lines 中为空
```

## 2. 修改后数据流

```
guidance_append → AgentTaskEnv(brief+guidance) → initial_message
    ↓ AgentTaskEnv.received_initials 记录（externally_observed）
    ↓ Agent 执行 → TaskLoop 台账（steps_log → host_observed）
    ↓ final_response（agent_claimed）
    ↓ _tl_on_terminal:
        collect_execution_evidence(task_id, rep, full_brief, agent_resp)
            → 三级证据列表（host_observed + externally_observed + agent_claimed）
        associate_guidance_evidence(guidance_lines, evidence)
            → 逐行 evidence_refs + execution_status
        evaluate_action_outcome(evidence_list=...)
            → 逐行 evidence_refs 传递
        Collab_ao_* attrs.evidence = JSON(evidence 列表)
        Collab_ao_* attrs.guidance_evidence_assoc = JSON(关联结果)
```

## 3. 三级证据来源

| 来源 | epistemic | 证据类型 |
|---|---|---|
| host_observed | 台账 steps_log（逐步核验） | task_step |
| externally_observed | Agent 实际收到的指令 | agent_instruction |
| agent_claimed | final_response | agent_claim |

## 4. 测试结果（10/10）

A 证据采集与关联（5）/ B 评价升级（2）/ C fallback（1）/ D 矛盾（1）/ E state/restore（1）。

## 5. M3.4 修复

1. `_cts`/`json`/`logging`/`re`/`time` 作用域缺失（多处）
2. `_relevance`（containment 替代 jaccard）
3. `_FBDuplicate` 移至 collab_eval（ast 提取环境可见）
4. `app.py` evidence 变量名（idx→_idx、xnodes→_xid）

## 6. 回归

collab_pilot 30/30、experience_informed 25/25、experience_reasoning 20/20、work_m1 24/24、bridge 31/31、agent_env 18/18、taskloop_loop 52/52、lifecycle 11/11、observability 14/14——全绿。

## 7. 能力边界

Mock 不提供 independently_verified 级证据。真实 OpenHands 的工具调用/文件修改/命令退出码需 M4 真机接入。guidance 与证据的关联为词面近似（2-gram 交集），语义级关联需 LLM（M4）。
