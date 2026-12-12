# FAS / Haru · 表达生命周期统一设计审查（第二轮）

## 零、本轮性质与边界

| 项 | 内容 |
|---|---|
| 性质 | 结构设计（第二轮深化），**不是实施** |
| 本轮动作 | 未改代码、未改配置、未写生产图谱、未部署、未重启生产；只产出本设计文档 |
| 依据 | 第一轮审计 `FAS_EXPRESSION_ARCHITECTURE_AUDIT_20261207.md` + 本轮对六个模块的逐行复核 + 生产 `data/runtime_graph.json` / `data/chat_log.json` / `data/config_overlay.json` 只读抽样 |
| 目标 | 把方案二从概念建议转为职责清晰、可实施、可回滚的架构设计；解决用户列出的五个必答问题，产出 A–G 交付物，并通过 10 项反模式自检 |
| 口径 | 事实标注「已证实（代码/数据）」「设计决策」「待验证」；凡上一轮审计与代码不符处，明确纠正 |

---

## 一、对上一轮审计的事实纠正（已证实，代码证据）

本轮逐行复核发现 5 处需要纠正或补充的事实，直接影响设计约束。

| # | 上一轮表述 | 本轮核实结果 | 代码/数据证据 | 对设计的影响 |
|---|---|---|---|---|
| 1 | `_semantic_repeat_hit` 用「1h 内存环 + `_has_new_evidence` 放行」，环里应有主动表达 | **主动表达从未进入语义环。** `note_delivery` 中 `_ring_data = None`（5975）后再未赋值，6068–6074 的 `_spoken_ring.append` 是**死代码**；全文件仅两处 append：2414 `note_spoken`（仅回复路径，`core=set()`、`goal="passive"`）与 6072 死代码 | `continuous_cognition.py:5975,6068-6074,2399-2416,420` | 语义去重的「core-basis 路」对回复项恒为 0（core 空集）；主动表达完全不受环约束。设计必须把「表达文本入环」变成 **settle 阶段显式动作**，不能假设它已存在 |
| 2 | 活动分支 12h 内直接 return | **方向与结论正确，机制需精确**：`_activity_seed_candidates()` 位于 `_social_seed_candidates()` **内部**、全局 `social_seed_gap_s`（默认 12h）早退（1658-1659）**之后**（约 1718）。只有从未物化 topic/interest 种子（`_last_social_seed_ts=0`）时活动配额才不受 12h 阻 | `cc:1657-1659,1716-1723,1760` | 活动「独立配额」是假的——它共享上游早退。第 5 章决策分工必须把「种子调度」与「表达决策」解耦；本轮不改它，但列入 G 阶段之外的已知债 |
| 3 | 建议「删除 cc:5870 的 `buffer.add_expression` 单独写入」 | `record_expression` **内部已经写** buffer 视图（145-156）。若直接删 5870 而不在主动路径调用 `record_expression`，主动表达将失去 buffer 兼容视图 | `expression_feedback.py:142-158`；`cc:5867-5880` | 统一入口迁移时必须**先接调用、再删旧写**，顺序不能反 |
| 4 | 未提及反馈注视与主动表达的耦合 | `record_expression` 每次写**单值** `_反馈注视` 指针（138 `_set_pending`），下一轮 `observe_response` 据此找「上一句表达」。主动表达若直接复用该入口，会覆盖回复的注视指针 | `expression_feedback.py:137-141,169-189,202-215` | 统一入口必须 lane-aware，且 pending 指针只在 `delivered` 后设置；否则回复反馈链被污染 |
| 5 | `_evaluate_expression_v2` 是「唯一最终决策者」 | 对生产成立（`data/config_overlay.json:18` = `true`），但 **v1 仍在**（2079 flag 门控），v1 路径**完全没有** `duplicate_recent`/`_cg_allows`/`_semantic_repeat_hit` 三道闸。flag 翻转即全部去重失效 | `cc:2079-2080`；`data/config_overlay.json:18`；`FAS-Cognitive/config.py:263-264` | 「唯一决策权」设计必须覆盖两条路径：要么废弃 v1，要么把三闸提升为两条路径共同的前置判定。列为 G4 前置条件 |

另确认与审计一致的事实：`expression_event` 节点 460 个（`silence=3`、`answer_head=441`），12-07 三条主动表达 0 命中；`chat_log` 1079 条，`proactive=595`、`epistemic=424`、`claims=232`，`ci_id/delivery/success/topic_key` 均为 0；`comm_state.stamp_told` 是**幂等追加**（已有 cg 只补 `reminds`、不重置 told ts），与 `_stamp_shared` 的单值覆盖语义不同——它天然可作为迁移锚点。

---

## 二、五个必答问题 — 结论摘要

| 问题 | 一句话结论 |
|---|---|
| 1 表达事件权威记录 | `expression_feedback` 的**结构位置正确、接口不适合直接复用**；升级为 lane-aware 的双阶段 writer（`open`/`settle`），权威在表达事件节点，chat_log 只做话语流水，CI 只留引用，cg/last_shared 为派生账 |
| 2 Topic/Proposition/Evidence | 三层分别复用「概念节点 + topic_key 索引」「`comm_state.prop_text` 命题节点 + cg 账」「CI.basis 真实节点 + 既有图边 + belief_revision」；**不新增数据库/模块/节点类型** |
| 3 真正的认知变化 | 六态判定输出 `{state, confidence, reason, evidence_refs}`；激活强度、basis 组合、新节点出现一律不算新证据；新证据必须与命题有可解释关系；判不了标 `uncertain`，认知通道 fail-closed，社交通道可独立成立 |
| 4 完整生命周期 | 11 状态状态机；事件在候选形成后创建、治理通过后写 final_text、只认 `note_delivery` 为送达；重试复用 expression_id + 原文本；提交无回执走恢复扫描而非重发；保留 `_propose_communicate` 的「先写 pending 再 propose」时序 |
| 5 统一决策不巨型化 | 7 个职责各自独立；`_evaluate_expression_v2` 只读前序结果做组合；所有通道共用同一条表达史闸，但 Cognitive/Social/Activity 各有独立价值标准；「回应你刚才的话」与「又说一遍旧结论」用**锚点不同**（用户当下输入 vs 旧 CI）区分，不用同一把尺 |

---

# A. 目标架构图

## A.1 数据流与职责关系

```
[外部输入 / 内部节拍]
   │
   ├─ app.py: process_nlp          → chat_log.record(回复原文)   [话语流水]
   │                               → expression_feedback.record_expression(回复)
   │                               → cc.note_spoken(text)       [仅回复入语义环]
   │
   └─ cc:_pulse → 扩散 → basis_pool → CI(_merge_or_form)
                                        │
                                        ▼
   ┌──────────── 认知状态（CI.extra_attrs，图节点）────────────┐
   │ basis / activation / score / explain / born_ts /          │
   │ last_change_ts / viewpoint_ts / kind / reply_goal / status │
   │ + expr_event_id（新增：唯一指向表达事件的引用）              │
   └───────────────────────────┬──────────────────────────────┘
                               │
       ┌───────────────────────┼───────────────────────┐
       ▼                       ▼                       ▼
 ①候选生成              ②新颖性判定(新,统一)         ③社交语境判定
 _expression_candidates   classify_novelty()          _social_context()
 /_topic/_social/_activity   ↓ 六态+confidence          _topic_response_state()
 只产出真实 CI            读 表达事件历史索引          A/B/C/D + 用户当下锚
 不判"说过没有"            + 命题 cg 账 + revision     只判"此刻有无真实交流"
       │                       │                       │
       └───────────────────────┼───────────────────────┘
                               ▼
 ④表达资格判定 _share_eligible/_basis_evidence
   只判"材料真实在场"，不判重复、不判时机
                               │
                               ▼
 ⑤最终决策 _evaluate_expression_v2（唯一 verdict，只读前序结果）
   成本轴(冷却/小时帽) + lane 分流 + 统一历史闸 + argmax(owed 优先)
   verdict = express / defer / suppress / vetoed
                               │
                               ▼
 ⑥内容生成 + 治理 _express（唯一 LLM 点）
   echo/grounding/provenance/ENV/audit_veto/leak_guard
   治理通过 → 写 final_text（GENERATED）
                               │
              ┌────────────────┼────────────────┐
              ▼                ▼                ▼
      chat_log.record    ⑦提交发送          channels.deliver
      (话语流水,带         _propose_communicate   (桌面气泡,呈现出口
       expression_id)      → pending+action_id    ≠送达回执)
                              │
                              ▼
                   action_system.propose → _settle
                              │
                              ▼
                   ⑧note_delivery（唯一送达真相）
                   按 (action_id, status=pending) CAS
                              │
              ┌───────────────┴───────────────┐
              ▼                               ▼
      delivered                      say_failed / pending_retry
      → sent_at / delivery_receipt    → 不盖 cg / 不盖 last_shared
      → 写命题 cg 账（幂等追加）       → 重试复用原 expression_id
      → 盖 last_shared_ts（派生缓存）  → 一次性后 abandoned
      → 表达文本入语义环（显式）
      → 设反馈注视（delivered 后）
```

## A.2 四类记录的关系（权威 / 索引 / 派生）

| 载体 | 定位 | 权威什么 | 不权威什么 | 跨重启 |
|---|---|---|---|---|
| **表达事件节点** (`expression_event`) | 一等事实，事件本体 | 身份、阶段、final_text、basis 快照、送达回执、新颖性判定快照 | 命题的语义状态（那是 cg 的事） | 是（图谱） |
| **chat_log** (`data/chat_log.json`) | 话语流水（谁在何时说了什么） | 原文文本、时间、proactive 标记 | 是否送达、是否认知事实、ci_id 归属 | 是（JSON） |
| **CI.extra_attrs** | 认知意图的运行时状态 | basis / activation / status / 时间轴 | 说了什么、送没送到（只留 `expr_event_id`） | 是（图谱，但会被剪枝） |
| **comm_state.cg**（命题节点上） | 命题级「我说过这个」账本 | 命题是否已告知、告知时刻、remind 历史 | 文本、送达（由 delivered 触发写入） | 是（图谱） |
| **last_shared_ts**（材料节点上） | 材料级去重缓存 | 最近一次成功送达的时间 | 历史（单值覆盖），非权威 | 是（图谱，可由事件重算） |
| **_spoken_ring** | 短期语义回声 | 最近文本的向量/核心簇 | 跨重启（内存），非权威 | 否 |

## A.3 关键原则

> **一条表达 = 一个表达事件（图节点）。它连接三样东西：触发它的 CI（引用）、它实际说到的命题（cg 账）、它的送达真相（receipt）。**
> 认知状态与表达状态通过 `expr_event_id` 单向引用，**不再混装**；所有通道通过同一条历史闸，但价值标准按通道分离。

---

# B. 数据模型

以下均为**设计示例**，字段落点标注清楚。所有新增字段都放在**现有节点/现有文件**里，不新建数据库、不新建模块。

## B.1 Topic（主题）— 复用现有 semantic 概念节点

```json
{
  "node_id": "概念:元认知",
  "graph_space": "semantic",
  "extra_attrs": {
    "type": "concept",
    "topic_key": "元认知",              // 新增索引：_norm_topic_key("元认知")
    "topic_aliases": ["metacognition", "元认知能力"]  // 新增，多值，避免单 key 瓶颈
  },
  "relations": [
    "概念:元认知 -[关于]-> 命题:<归一化命题锚1>",
    "概念:元认知 -[关于]-> 命题:<归一化命题锚2>"
  ]
}
```

**语义**：Topic 只是**导航索引**，不是认知身份。一个 Topic 可含多个命题；一个命题可挂多个 Topic（`topic_aliases` / 多 `关于` 边）。

## B.2 Proposition（命题）— 复用现有内容节点 + cg 账

```json
{
  "node_id": "命题_fas_expr_history_gap",
  "graph_space": "semantic",
  "extra_attrs": {
    "text": "当前 FAS 的表达历史无法有效反馈到认知候选生成",
    "prop_anchor": "表达历史无法有效反馈到认知候选生成", // 新增：comm_state.norm 后前 24 字
    "epistemic": "hypothesis",                          // 复用既有认识论标注
    "cg": {                                             // 复用 comm_state，幂等追加
      "st": "told",
      "told_by": "表达_1796619871000",                  // 指向表达事件，不是 CI
      "ts": 1796619871.27,
      "reminds": []
    }
  }
}
```

**语义**：命题身份 = **节点 id（存储身份） + prop_anchor（跨节点语义身份）**。同义/换词通过 `comm_state.bigrams`(0.85 containment) 与 `anchors` 归一；命题修正走 `belief_revision` 生成新命题节点并连回旧命题，**保留历史不篡改**。

## B.3 Evidence 关联（认知依据）— 复用 basis 节点 + 既有边

```json
{
  "evidence_refs": [
    {"id": "经历_20261207_1304", "kind": "episodic", "relation": "支持", "created_at": 1796619870},
    {"id": "概念:表达生命周期",  "kind": "semantic", "relation": "关于", "created_at": 1795000000},
    {"id": "假设:一次说一件事",   "kind": "hypothesis", "relation": "被反驳", "created_at": 1796097868,
     "epistemic": "unverified", "co_structure": true}
  ],
  "note": "relation 优先复用既有 '关于/基于/涉及'；'支持/反驳' 只在 belief_revision 有明确记录时才写，否则标 uncertain"
}
```

**语义**：证据**不是新节点类型**。它是「命题节点与 basis 中真实节点之间的可解释关系」。排除集（已证实）：`话语_*`、`回答记录*`、`co_structure` 空壳 hypothesis、`activity_browse*`、`internal_trace`。

## B.4 Expression Event（表达事件）— 升级现有 `expression_event` 节点

```json
{
  "node_id": "表达_1796619871000",        // expression_id，生成前分配，重试复用
  "graph_space": "episodic",
  "extra_attrs": {
    "type": "expression_event",
    "expression_id": "表达_1796619871000",
    "ci_id": "CI_619867019",              // 引用；CI 被剪枝后仍可追溯（引用而非权威）
    "lane": "cognitive",                  // cognitive / social / activity
    "topic_key": "元认知",                // 索引，非唯一身份
    "topic_refs": ["概念:元认知"],

    "proposition_ids": ["命题_fas_expr_history_gap"],   // matched_propositions 预计算
    "claims": ["表达历史无法反馈到候选生成"],            // citation_ledger 声称，供审计
    "basis_snapshot": ["经历_20261207_1304", "概念:表达生命周期"], // 与 CI 解耦的快照

    "draft_text_head": "...",             // 兼容旧字段
    "final_text": "刚把元认知那事儿理清楚了", // 新增：不截断，治理通过后写
    "created_at": 1796619800.0,           // 事件创建（候选形成）
    "generated_at": 1796619860.0,         // 文本定稿
    "submitted_at": 1796619870.0,         // 提交 action_manager
    "sent_at": null,                      // 回执成功才写

    "delivery_status": "pending",         // 见 C 状态机
    "delivery_receipt": {
      "action_id": "act_ab12cd34",
      "attempts": 1,
      "success": null,
      "detail": null,
      "reason": null,
      "settled_at": null
    },
    "novelty_verdict": {                  // 新增：判定快照，不是布尔
      "state": "reactivation",
      "confidence": 0.82,
      "reason": "命题已表达，证据均为旧节点，无 belief_revision",
      "evidence_refs": ["经历_20261207_1304"],
      "last_related_sent_at": 1796420000.0
    },
    "related_expression_ids": ["表达_1796420000000", "表达_1796500000000"],

    // 旧字段保留兼容：behavior / context / topics / answer_head / user_text_head /
    // silence / event_time / ts / cycle_id / feedback / no_response_turns
    "feedback": null                      // observe_response 仍写这里
  },
  "edges": [
    "Haru -[经历]-> 表达_1796619871000",
    "表达_... -[关于]-> 概念:元认知",
    "表达_... -[表达]-> 命题_fas_expr_history_gap",   // 新增
    "表达_... -[基于]-> 经历_20261207_1304",           // 新增
    "表达_... -[承接]-> 表达_1796420000000"           // 新增，related 的图化
  ]
}
```

## B.5 一次失败后成功重试的事件记录

| 尝试 | 阶段 | delivery_status | action_id | sent_at | 文本来源 | 是否盖 cg / last_shared |
|---|---|---|---|---|---|---|
| 1 | 提交 | `pending` | `act_ab12cd34` | — | 原 `final_text` | 否 |
| 1 | 回执失败（bridge not_connected） | `pending_retry`（`retry_after=+15s`） | `act_ab12cd34` | — | 同上 | 否 |
| 2 | 重试提交（**复用 expression_id**，`attempts=2`，新 `action_id`） | `pending` | `act_ef56gh78` | — | **原 final_text，不重新生成** | 否 |
| 2 | 回执成功 | `delivered` | `act_ef56gh78` | `1796619900.0` | 同上 | **是**，幂等写 cg 一次 + last_shared 一次 + 文本入环一次 |

幂等键：`(expression_id, action_id)` 用于回执去重；`(expression_id, proposition_id)` 用于 cg 落账去重；`sent_at` 非空即视为已送达，后续重复回执直接丢弃。

## B.6 存储归属总表

| 内容 | 图谱 | chat_log | CI.extra_attrs | 运行时内存 |
|---|---|---|---|---|
| Topic / prop_anchor / 命题文本 | ✅ | 仅原文流水 | 引用 | — |
| proposition cg 账 | ✅（命题节点） | — | — | — |
| Evidence 关系 | ✅（边 + 快照） | — | basis（认知侧） | — |
| expression_id / lane / novelty_verdict / delivery_receipt | ✅（表达事件） | 仅 `expression_id` 索引 | 仅 `expr_event_id` 引用 | — |
| final_text | ✅（权威） | ✅（流水，可相同） | ❌ 迁出 | — |
| delivery_status / sent_at | ✅ | ❌ | ❌ 迁出 | — |
| 语义环向量 | ❌ | ❌ | ❌ | ✅（重启即失，允许） |
| 反馈注视指针 | ✅（单节点，改为 delivered 后写） | — | — | — |

---

# C. 状态机

## C.1 状态转换图

```
                    ┌──────────────────────────────────────────┐
                    │                                          │
  候选形成 ──→ DRAFT ──→ GATED ──→ GENERATED ──→ SUBMITTED ──→ DELIVERED ──→ [COMPLETE]
                 │         │            │             │              │
                 │         │            │             │              ├─→ (反馈观察 observe_response)
                 │         │            │             │              └─→ 写 cg / last_shared / 语义环 / 注视
                 │         │            │             │
                 │         │            │             ├─→ SAY_FAILED ──→ PENDING_RETRY ──→ SUBMITTED(重试,复用id)
                 │         │            │             │                       │
                 │         │            │             │                       └─→ ABANDONED(一次性机会用尽)
                 │         │            │             │
                 │         │            │             └─→ [进程重启] ─→ RECOVERY_SCAN
                 │         │            │                                   ├─ 找到回执 → 补写 DELIVERED/SAY_FAILED
                 │         │            │                                   └─ 找不到 → NO_RECEIPT（不重发）
                 │         │            │
                 │         │            └─→ VETOED (治理否决：echo/grounding/audit/leak)
                 │         │                  └─ 无 sent_at、不盖 cg、不消耗新颖性、CI 可继续
                 │         └─→ REJECTED (资格/历史闸未过)
                 │              └─ CI 保留，事件标 rejected（可选用，避免"没说"与"想过"不可分）
                 └─→ DUPLICATE_SUPPRESSED (同 expression_id/topic+proposition 链已存在)
```

## C.2 状态表

| 状态 | 进入条件 | 写入字段 | 退出条件 | 谁触发 |
|---|---|---|---|---|
| `DRAFT` | 候选进入评估前 | `expression_id,created_at,ci_id,lane,basis_snapshot` | verdict 出 | `cc:_evaluate_expression_v2` 前 |
| `GATED` | 资格 + 历史闸 + bar 通过 | `topic_key,novelty_verdict,related_expression_ids` | 生成 LLM | `_evaluate_expression_v2` |
| `GENERATED` | 全部治理闸通过 | `final_text,generated_at,proposition_ids,claims` | 提交 | `_express` 治理段末 |
| `SUBMITTED` | 写 `delivery.pending` + `action_id` 完成 | `submitted_at,delivery_receipt.action_id,attempts+1` | 回执 | `_propose_communicate` |
| `DELIVERED` | 回执 `success=True` | `sent_at,settled_at,success,cg 账,last_shared,语义环,注视` | 终态 | `note_delivery` |
| `SAY_FAILED` | 回执失败且非 bridge 类 | `reason,settled_at,success=False` | 人工/新意图 | `note_delivery` |
| `PENDING_RETRY` | 失败含 `not_connected`/`bridge` | `retry_after` | 到期重试 | `note_delivery` |
| `ABANDONED` | 重试机会用尽或文本缺失 | `reason` | 终态 | `_retry_pending_delivery` |
| `NO_RECEIPT` | 恢复扫描发现 `pending` 超时且无回执 | `recovery_note` | 终态（**不重发**） | `RECOVERY_SCAN` |
| `VETOED` | 内容治理否决 | `veto_reason` | 终态；不消耗话题新颖性 | `_express` |
| `REJECTED` | 资格/历史闸未过 | `reject_reason` | 终态；CI 可继续活 | `_evaluate_expression_v2` |
| `DUPLICATE_SUPPRESSED` | 命中同表达事件 | `duplicate_of` | 终态 | 统一历史闸 |

## C.3 必须保留的现有执行顺序（已证实，不可改动）

```
_express(5108):
  LLM → 治理 veto(5780-5814) → CI.status=EXPRESSED + expressed_text(5823-5837)
  → chat_log.record(5841-5845)   ← 当前在投递前写
  → _save_fn → _queue.append(5857) → buffer.add_expression(5870)
  → channels.deliver(5893)       ← 桌面气泡，非送达回执
  → _propose_communicate(5909)
_propose_communicate(5916):
  先写 CI.delivery={status:pending, action_id}  ← 必须先于 propose，否则同步回调找不到 CI
  → am.propose → 同步回调 note_delivery
note_delivery(5966):
  仅认领 action_id 匹配且 status==pending 的 CI
  → delivered/say_failed → 成功才 _stamp_shared + comm_state.stamp_told
```

**设计对齐决策**：
- 保留「先 pending 再 propose」的时序（5919-5932 注释已说明原因）。
- `chat_log.record` 从「投递前」移到「`GENERATED` 时写、带 `delivery_status` 索引字段」，或保留写入时机但在行上标 `delivery_status="submitted"` 并由回执更新。二者都消除「记了但没送」的语义歧义；推荐后者（侵入更小）。
- `channels.deliver` 明确为**呈现出口**，成功与否不进 `delivery_receipt`；送达真相只认 action_system 回执。
- 修复 6072 死代码：`sent_at` 写入时显式做表达文本入环（带真实 `core`，不再是 `set()`）。

---

# D. 新颖性判定模型

## D.1 六种状态定义

| 状态 | 定义 | 判定条件（确定性部分） | 需要推理的部分 | 边界案例 |
|---|---|---|---|---|
| `brand_new` | 从未表达过的新内容 | 命题 prop_anchor 在表达事件历史（含 chat_log 迁移视图）中无命中；且 basis 至少含一个 `created_at > 最近相关表达 sent_at` 的真实材料节点 | 该材料与命题是否相关 | 新 topic + 旧节点换组合 → 不是 brand_new（看命题锚） |
| `new_evidence` | 已有命题获得相关新证据 | 命题已表达；存在证据 E 满足：非排除集、`E.created_at > 上次该命题表达 sent_at`、且 E 与命题有图边或同 topic 锚 | E 是否**真的支持/反驳**命题 | 仅激活升高、仅 basis 组合变化 → 不是；history 里查不到戳 → 不是 |
| `material_change` | 已有认知发生实质改变 | `belief_revision` 有该命题的改写记录，且新文本与旧文本 bigram containment < 0.85 | 改写是否触及结论方向 | 措辞微调（≥0.85）→ `rephrase`；仅 confidence 变化 → 不是 |
| `new_inference` | 从已有材料形成新推论 | 命题锚未表达过，但 basis 证据**全部**是旧节点（`created_at < 上次表达 sent_at`） | 推论是否成立/是否实质新 | 标 `epistemic=inference`，用「我推测/我感觉」框定；不能冒充事实 |
| `reactivation` | 旧认知重新激活 | 命题与证据全部已表达，无新证据/改写/新推论；仅 CI 激活或 basis 组合变化 | —（纯确定性） | **不自动获得认知通道表达资格** |
| `rephrase` | 只是改变了表达方式 | `is_matched(历史 final_text, 候选文本)` 命中 containment ≥0.85 或 anchors 重合，且证据无新 | 同义边界情形 | 「搞清楚/捋清楚/理清楚」→ 同一命题 |

## D.2 判定输入与排除集

**输入**：表达事件历史索引（按 `topic_key` / `prop_anchor` / `related_expression_ids` 检索）+ 命题节点 `cg` + `belief_revision` 记录 + `basis_snapshot` 节点的 `created_at`/类型。

**排除集（一律不算新证据，已证实）**：`话语_*`、`回答记录*`、`co_structure` 空壳 hypothesis（`prop_text=''`）、`ActivityIntent_Suggest` 空壳、`activity_browse*`、`internal_trace*`、`Self`（身份枢纽）、`_反馈注视`/`表达_*` 等基础设施节点。

## D.3 判断分层

| 层级 | 判断内容 | 实现 | 失败策略 |
|---|---|---|---|
| 确定性规则 | 命题身份匹配、时间先后、节点类型排除、revision 存在、delivery=delivered | 复用 `comm_state.norm/bigrams/anchors/is_matched` + 事件索引查询 | 查不到 → 不猜测，输出 `uncertain` |
| 认知推理 | 新证据与支持/反驳关系、推论是否实质新、同义改写边界 | 图边 + `epistemic` 标注 + 保守阈值；**不引入每条发言的在线 LLM 裁判** | 判不了 → `uncertain` |
| 不确定状态 | `uncertain` + reason | 写入 verdict，不写死布尔 | **认知通道 fail-closed**；社交通道可独立成立 |

## D.4 与表达决策的接口

`classify_novelty()` 只回答「相对表达史，这是什么」，**不回答「说不说」**。`_evaluate_expression_v2` 消费结果：

| lane | 放行条件 | 禁止条件 |
|---|---|---|
| Cognitive | `brand_new / new_evidence / material_change / new_inference` 且 confidence ≠ low | `reactivation / rephrase / uncertain`；hypothesis 空壳；无真实 episodic/self 见证 |
| Social | 真实交流延续成立（用户当下输入 / A-open 话题 / 直接回应），形态为 `remind`/`reply` | `reactivation` 但**以旧 CI 为锚**（即「我又想到一个已说过的结论」）；治理失败 |
| Activity | `brand_new / new_evidence` + 具体新经历（标题/URL + trust=observed） | 旧活动换皮；browse 空壳 |

> **关键判别**：「我又想到一个已说过的结论」→ 锚是旧 CI，novelty=`reactivation/rephrase` → Cognitive/Activity 拦。
> 「我想继续回应你刚才说的话」→ 锚是用户当下输入（chat_log 最近非主动行 + `_topic_response_state` A/B），novelty 可以是 `reactivation` → Social 放行，但**形态必须是 remind/reply，不是新 statement**。

---

# E. 模块职责调整表

| 文件 | 函数/结构 | 当前职责（已证实） | 当前问题 | 目标职责 | 输入 → 输出 | 依赖关系 | 历史迁移 |
|---|---|---|---|---|---|---|---|
| `expression_feedback.py` | `record_expression` | 回复表达写 `表达_*` 事件 + 事实边 + 激活锚 + 单值反馈注视 + buffer 视图 | 只回复不主动；无 ci_id/delivery/topic_key；单值注视会污染；`answer_head` 截断 | 拆成 `open_expression()` + `settle_expression()`；lane-aware；只在 delivered 后设注视 | CI/文本/依据 → expression_id；回执 → 更新事件 | CC 调用；`observe_response` 消费 | 旧 460 节点按 `ts` + `answer_head` 回填索引 |
| `expression_feedback.py` | `observe_response` / `_set_pending` | 回应检测、写 SocialFeedback | 单值指针，主动表达不参与 | 注视指向**最近 delivered** 事件（任意 lane），用 expression_id 引用 | delivered 事件 → 反馈节点 | 依赖 settle 写注视 | 无 |
| `continuous_cognition.py` | `_merge_or_form` | CI 形成/合并，`last_change_ts` 在 reinforce 时更新 | 把「激活新高」当成实质变化，喂给下游当新颖性 | 保持语义不变；下游**不再**把 `last_change_ts` 当认知变化 | 焦点 → CI | 无 | 无 |
| `continuous_cognition.py` | `_share_eligible` | 三路 OR 资格（情景/情绪/未知、社交≥0.25、hypothesis 豁免） | hypothesis 无条件豁免；把资格与新颖性混在一起 | 只判「材料真实在场」；hypothesis 空壳排除；空壳 `Self+ActionIntent` 不单独给资格 | CI → bool | 被调用方 `_evaluate_expression_v2` | 无 |
| `continuous_cognition.py` | `_basis_evidence` | 证据在场性普查（episodic/emotion/unknown/concept_hot/self_ref） | `episodic` 把 co_structure hypothesis 也算「经历过」 | 排除 `type=hypothesis & source=co_structure`；`episodic=True` 只给真经历 | basis → dict | `_share_eligible`/v2 | 旧数据无 `source` 时保守判 unknown |
| `continuous_cognition.py` | `classify_novelty`（**新纯函数**） | — | 目前六态判定散落在 `_has_new_evidence`/`_cg_allows`/`_is_duplicate_recent`/`_semantic_repeat_hit` | 唯一六态判定入口，输出 verdict 对象 | CI + 表达史索引 → `{state,confidence,reason,evidence_refs}` | 复用 `comm_state`、`belief_revision` | 旧事件无 prop_anchor → 用 `answer_head` 回填 |
| `continuous_cognition.py` | `_has_new_evidence` / `_cg_allows` / `_is_duplicate_recent` / `_semantic_repeat_hit` | 四套各自判「新」 | 互不通讯、fail-open、可绕过 | 降级为 `classify_novelty` 的薄封装或删除；**不再**独立放行 | — | 被 v2 统一调用 | 保留旧函数名做兼容期 |
| `continuous_cognition.py` | `_evaluate_expression_v2` | 唯一最终决策（成本闸 + lane 分流 + 去重 + argmax） | 下游豁免上游；v1 旁路 | 只读前序四组结果做组合；把 3299/3301 改成读 `novelty_verdict`；移除 social 的 `no_new_proposition` 豁免 | 四组结果 → verdict | 依赖全部前序 | 无 |
| `continuous_cognition.py` | `_express` | LLM + 治理 + 定稿 + chat_log + queue + buffer + channels + propose | chat_log 在投递前；`_ring_data` 死代码；buffer 与 record_expression 重复 | 治理后写 final_text；显式 settle 入环；chat_log 带 status 索引；保留治理顺序 | CI → bool | settle / chat_log | 无 |
| `continuous_cognition.py` | `_propose_communicate` / `note_delivery` / `_retry_pending_delivery` | 提交、回执、一次性重试 | 提交无回执跨重启 orphan；`_ring_data` 死代码；CI 剪枝丢 delivered 副本 | settle 幂等 CAS；重试复用 expression_id；新增 `RECOVERY_SCAN` | 回执 → 事件更新 | action_system 回调 | 旧 `delivery` 字段迁入事件节点 |
| `chat_log.py` | `record` | 话语流水 JSON | 无 ci_id/delivery/topic_key；不表达送达真相 | 加 `expression_id` 与 `delivery_status` 两个**索引字段**；语义仍是流水 | 文本 → 行 | CC/app 写 | 旧 1079 行按时间 + 文本锚回填 `expression_id` |
| `comm_state.py` | `stamp_told` / `classify` / `remind_context` | 命题级 told 账，幂等追加 | `told_by` 写 CI id（CI 会剪枝） | `told_by` 改指向 expression_id；保持幂等语义 | matched 命题 → cg 更新 | note_delivery 调用 | 旧 cg 的 `told_by` 保留，新增 `expr_ref` 不覆盖 |
| `comm_state.py` | `_contain` / `anchors` / `is_matched` | 命题归一与覆盖判据 | 被多处复制使用 | 提升为 `classify_novelty` 的**唯一**归一原语 | — | 被 CC/expression_feedback 复用 | 无 |
| `action_system.py` | `_settle` | 动作结算 + `on_settled` + `cc.note_delivery` 回调 | 无持久化 pending 扫描 | 保持回调协议；新增按 action_id 查历史回执的接口供 `RECOVERY_SCAN` | 结算 → 回调 | CC | 用 `data/action_history.jsonl` 做恢复源 |
| `app.py` | `process_nlp` (7652/7675) | 回复写 chat_log + record_expression + note_spoken | 与主动路径记录不对称 | 迁移到统一 `open/settle`；保留 `note_spoken` | 回复 → 事件 | expression_feedback | 无 |
| `app.py` | 重启INIT | — | 无 pending 恢复 | 启动时调用 `RECOVERY_SCAN`（只读扫描 + 补写） | — | action_system 历史 | 无 |

**修改范围分级**：① 纯新增纯函数 `classify_novelty`（不改现有判定）；② 扩展 `expression_feedback` 双阶段接口；③ 改 v2 消费方式与 `_express` settle；④ 最后才删旧四套判定。**禁止一次性同时改 ②③④**。

---

# F. 历史数据兼容方案

| 现有数据 | 实际形态（已证实） | 可迁移？ | 迁移策略 | 最终定位 |
|---|---|---|---|---|
| `chat_log` 历史 1079 条 | time/user_input/system_response/proactive(595)/epistemic(424)/claims(232)；**无 ci_id/delivery/topic_key** | 部分 | 按 `time` + `system_response` 文本锚回填 `expression_id`（新建合成 id）；proactive 行额外回填 `topic_key = _norm_topic_key(system_response[:24])`；**不伪造 ci_id** | 话语流水 + 历史参考；不充当权威 |
| `CI.extra_attrs.expressed_text` / `delivery` | 当前 CI 5 个中 1 个有 expressed_text、1 个有 delivery；会被 `_prune_history` 按 created 剪枝 | 部分 | 启动时扫描现存 CI，把有 expressed_text/delivery 的**复制**成表达事件节点（带原 ci_id）；CI 字段保留只读兼容一个版本，之后弃用 | 权威迁到表达事件；CI 只留 `expr_event_id` |
| 图谱 `last_shared_ts`（材料节点） | 单值覆盖，表达事件节点上 32 个有；无历史 | 只读参考 | **不迁移**为事件（无法还原历史）；作为派生缓存由新 settle 重新覆盖；旧值仅用于冷启动前几拍的去重 | 派生缓存，逐步由事件重算替代 |
| `表达_*` 节点 460 个 | `answer_head` 441 条有值；`silence=3`；无 ci_id/delivery/topic_key/basis；`no_response_turns` 380 | 部分 | 就地扩展字段：`expression_id = 原 id`、`topic_key` 由 `topics[0:1]` 或 `answer_head[:24]` 回填、`final_text = answer_head`、`delivery_status` 按是否收到 feedback 推 `delivered/unknown`；**无回执证据的一律标 `unknown`，不假装 delivered** | 权威事件的历史底座 |
| `comm_state.cg.told` | 幂等追加，已有 `told_by=CI_id` | 是 | 保留 `told_by` 原值；新增 `expr_ref`（若能从时间+文本匹配到表达节点则填，否则留空）；**不覆盖原 told 时间** | 命题级权威账（已具备，只需改引用目标） |
| `_spoken_ring` | 内存 deque(maxlen=12)，重启即失 | 否 | 不迁移；settle 阶段显式重建 | 短期运行时缓存 |
| 用户叫停账 `_topic_suppression` | 内存 dict | 否 | 不迁移；与表达史无关 | 独立约束，不动 |

**兼容红线**：
1. 不给旧数据伪造 `ci_id`、`delivery`、`sent_at`、`topic_key`（用户明确要求：不能假设旧数据拥有不存在的字段）。
2. 没有真实送达证据 → 标 `unknown`，**不标 delivered**。
3. 旧 `cg.told` 不重置时间（幂等纪律），只追加新引用字段。
4. 迁移脚本只读 + 写新字段，不改旧字段语义，可在备份副本先跑。

---

# G. 分阶段实施计划

原则：**先建立可靠记录，再切换决策逻辑**；每阶段独立可验收、可回滚、互不捆绑。

| 阶段 | 修改范围 | 前置条件 | 验收标准 | 回滚方式 | 生产迁移 | 影响主动表达 |
|---|---|---|---|---|---|---|
| **G0 只读对照** | 无代码改动；在独立副本跑观察脚本，采集 7 天表达事件/命题/回执样本 | 备份 `runtime_graph.json` + `chat_log.json` + `config_overlay.json` | 能列出每次主动表达的 ci_id/topic/命题/回执四元组；确认 `_ring_data` 死代码与 activity 12h 早退 | 无需 | 无 | 无 |
| **G1 表达事件一等事实** | `expression_feedback` 加 `open/settle`；`_express` 调用 open（治理后写 final_text）、`note_delivery` 调用 settle；**不改任何决策** | G0；测试覆盖主动+回复两条路径 | 主动表达 100% 有 `表达_*` 节点，含 ci_id/topic_key/final_text/receipt；重试复用同一 expression_id；回复路径仍写 buffer | 回滚 `expression_feedback` + `_express`/`note_delivery` 两个 hunk；事件节点保留无害 | 就地扩展 460 旧节点（只读新增字段） | **行为不变**，只多记账 |
| **G2 表达史索引 + 六态判定（影子模式）** | 新增 `classify_novelty()` 与表达史索引；v2 里**只写 verdict 到日志、不参与 verdict** | G1 至少 3 天真实事件数据 | 六态在元认知四连上判 `reactivation/rephrase`；在新活动上判 `brand_new`；`uncertain` 比例可观测 | 删 `classify_novelty` 调用即可，日志字段无害 | 旧 chat_log 回填 topic_key 索引 | **行为不变** |
| **G3 统一历史闸（切决策）** | v2 的 3299/3301 改为读 `novelty_verdict`；移除 social 的 `no_new_proposition` 豁免但改走「用户当下锚」判定；`_has_new_evidence` 等四处降级为薄封装 | G2 影子判定与人工标注一致率 ≥ 阈值（建议 0.85）；v1 路径已废或同步加闸 | 元认知类不再复述；新活动/新证据仍能表达；social「回应你刚才的话」放行且形态=reply | 配置开关 `novelty_gate_enabled`（新增，默认 false→true 灰度） | 无 | **首次改变行为**，需灰度 |
| **G4 状态分离 + 恢复** | 把 `expressed_text/delivery` 从 CI 迁到事件（CI 只留 `expr_event_id`）；加 `RECOVERY_SCAN`；修复 `_ring_data` 死代码；`comm_state.told_by` 改指 expression_id | G3 稳定 1 周；v1 已废或三闸同步 | 重启后 pending 100% 落到 delivered/say_failed/no_receipt；无重复回执；CI 剪枝不影响表达史 | 保留 CI 旧字段只读一个版本；恢复扫描可单独关 | CI 现有表达字段复制成事件后弃用 | 低 |
| **G5（延后，不捆绑）** | 活动种子配额解耦（修 12h 早退）；`_norm_topic_key` 24 字截断与多别名完善；语义环落盘 | 用户单独批准 | — | — | — | 中（活动变多） |

**最小可实施版本（M3-MVP）= G1 + G2**（只记账 + 影子判定），**不改表达行为**。真正解决复读需要 G3，但 G3 必须在 G2 真实数据验证后单独批准。

---

# H. 反模式自检

| # | 反模式 | 本设计是否触犯 | 自检证据 |
|---|---|---|---|
| 1 | 用 topic_key 取代 last_shared_ts 形成新瓶颈 | **否** | `topic_key` 明确定义为索引、非唯一身份；命题锚 + 六态为最终判据；一个命题可挂多 topic（`topic_aliases`） |
| 2 | 用 last_change_ts 冒充认知变化 | **否** | D 章排除集明确「激活强度/basis 组合不算新」；`last_change_ts` 只用于 defer 退避，不作 novelty 输入 |
| 3 | 把所有判断塞进 `_has_new_evidence` | **否** | 六态由独立 `classify_novelty()` 承担；`_has_new_evidence` 降级为薄封装或删除 |
| 4 | 把所有职责塞进 `_evaluate_expression_v2` | **否** | E 章 7 职责分离；v2 只读前序结果做组合 |
| 5 | 为每个通道建独立新颖性检测 | **否** | 三通道共用 `classify_novelty()`，只换价值标准（放行条件表） |
| 6 | 把社交互动全部当认知命题 | **否** | Social 以「用户当下输入」为锚，novelty 可为 reactivation，形态限 remind/reply；不写新 statement |
| 7 | 把表达失败当已成功表达 | **否** | `sent_at` 只在回执成功写；失败不盖 cg/last_shared、不消耗新颖性；NO_RECEIPT 不重发也不标 delivered |
| 8 | 为避免复读让 Haru 过度沉默 | **否** | Social lane 独立成立；`new_inference`/`material_change` 显式放行；`uncertain` 只卡认知通道；G3 灰度开关可回滚 |
| 9 | 为新架构重复建设已有能力 | **否** | 复用 `comm_state` 归一原语、`expression_feedback` 事件节点、`belief_revision`、`_norm_topic_key`；无新数据库/模块/节点类型 |
| 10 | 理论完整但需大量额外维护/人工规则 | **部分风险，已缓解** | 六态判定主要靠确定性规则 + 既有图标注；`uncertain` 兜底而非加规则；G0–G5 分期，MVP 只做记账。最大维护源是 460 旧节点回填，已限定只读新增字段 |

---

# I. 最终判断（六问）

| # | 问题 | 结论 |
|---|---|---|
| 1 | 是否真正解决「表达历史与认知生命周期脱节」？ | **是，但分阶段成立。** G1 让表达史成为可查询的一等事实；G3 让它反馈到候选/决策。根因「系统只记得材料被分享过、不知道话题说过了」被命题级 cg 账 + 六态判定正面解决。G1/G2 阶段**尚未**改变行为，不能提前宣称解决 |
| 2 | 是否存在更简单的实现？ | **有更简单的，但不解决根因**：方案一（topic 级复述检测 + hypothesis 豁免收紧 + 语义环扩窗）只需改 5 处，但换通道/换节点组合仍绕过，且语义环本身有死代码 bug。真正简单且有效的最小版本是 **G1（记账）+ G3 中的一条统一历史闸**，六态判定的 `new_inference`/`material_change` 可延后到 G5 |
| 3 | 哪些抽象必要，哪些只是复杂度？ | **必要**：表达事件身份（expression_id）、送达真相（sent_at/receipt）、六态 verdict 对象、命题锚。 **可延后/可能多余**：`topic_aliases` 多值、`related_expression_ids` 的图边化、`RECOVERY_SCAN` 的复杂对账、`VETOED/REJECTED` 事件的显式落账（可选）。**不建议**：新建表达数据库、新建 Evidence 节点类型、每通道独立判定模块 |
| 4 | 最小可实施版本究竟改哪些文件和函数？ | `expression_feedback.py`: `record_expression`→`open/settle`、`_set_pending`；`continuous_cognition.py`: `_express`(治理后写 final_text/settle)、`note_delivery`(CAS+settle)、`_evaluate_expression_v2`(读 novelty_verdict)、新增 `classify_novelty`；`chat_log.py`: `record` 加两索引字段；`comm_state.py`: `stamp_told` 的 `told_by` 目标；`app.py`: 回复路径调用 open/settle + 启动 recovery。共 **6 文件、约 10 个函数** |
| 5 | 哪些部分必须延后，不能与第一阶段捆绑？ | `classify_novelty` 真正切决策（G3）、CI/表达状态分离（G4）、`RECOVERY_SCAN`（G4）、活动 12h 早退修复与语义环落盘（G5）、v1 路径废弃。**G1 绝不能同时改决策**——否则一旦出问题无法区分是记账错还是判定错 |
| 6 | 预计最大的回归风险？ | **两类**：① **过度沉默**——G3 切闸时若 Social 的「用户当下锚」判定过严，会把正常回应也拦掉（这是最可能的回归，必须有灰度开关 + A/B 对照）；② **误判送达**——settle 幂等 CAS 若与 action_system 同步回调时序处理不当，会重演「假丢失/假送达」。次要风险：旧 460 节点回填时把无回执证据的标成 delivered（已用红线禁止） |

---

## 结语

本设计把「表达」从散落在四个载体里的副产品，收敛为一个**有身份、有阶段、有回执、有判定快照**的一等事件；认知状态与表达状态通过引用解耦；所有通道共用一条表达史闸，但保留各自的价值标准。它不新增模块、不改扩散/激活/CI 形成、不碰模型/Token/冷却/兴趣系统，符合用户设定的边界。

**本轮完成设计，立即停止。未修改任何代码、配置、生产图谱，未部署、未重启生产。等待用户批准后再决定是否进入 G0/G1。**
