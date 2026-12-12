# FAS / Haru · 表达系统架构级审计（2026-12-07）

## 审计性质与边界

| 项 | 内容 |
|---|---|
| 性质 | 只读架构审计 |
| 本轮动作 | 未改代码、未改配置、未写图谱、未部署、未重启生产 |
| 生产状态 | 审计期间 HTTP 200、进程在跑，全程只读访问 |
| 证据来源 | `FAS-Cognitive/continuous_cognition.py`、`chat_log.py`、`expression_feedback.py`、`action_system.py`、`app.py`；生产 `data/runtime_graph.json`、`data/chat_log.json`、`logs/fas_all.jsonl` |
| 结论口径 | 每条结论标注「已证实（代码/运行证据）」「推测」「待验证」 |

---

## 结论先行

**FAS 目前没有形成一个完整、统一、可追溯的认知与表达生命周期。**

最根本的缺陷不是文本去重算法不够强，而是：

> **系统记住的是「某块材料节点被分享过」，不是「这个话题/命题我说过了」。**
> 表达历史不是认知系统的一等事实，只是散落在四个互不通气的载体里的副产品；
> 于是陈旧念头只要换一个节点组合、换一个 CI 身份，就能重新获得「新」的身份。

元认知四次复读（11-30 / 12-02 / 12-03 / 12-07）不是四个 bug，是这个结构性缺口的一次可复现实例。

---

# A. 现有架构图（实际代码）

## A.1 完整调用链

```
[外部输入 / 内部节拍]
   │
   ├─ app.py:internal_cycles → nlp_processor.activate_from_inputs
   ├─ diffusion_engine.diffuse_step → get_topk → basis_pool
   │
   ▼
① 认知产生        continuous_cognition.py:781  _pulse()
                  └─ 焦点统计 830-924：continuity / novelty / drive_support / social_drive
                  └─ 合并成 CI 1059 _merge_or_form()
                     ├─ basis 重叠≥40% → merge（同一意图保持连续，1117-1153）
                     └─ 否则 add_node(Node(type=communication_intention, status=FORMING/READY))
   │
   ▼
② 图谱存储        graph_model.KnowledgeGraph.nodes / edges
                  CI.extra_attrs = {basis, activation, explain, status, born_ts, ...}
   │
   ▼
③ 候选生成        continuous_cognition.py:1768 _expression_candidates()
                  ├─ _active_cis()（FORMING/READY）
                  ├─ _share_eligible()  1360  ← 资格路 a/b/c 三路 OR
                  └─ _social_seed_candidates() 1640
                       ├─ global social_seed_gap_s 默认 12h ← 1657-1659 提前 return
                       ├─ topic / interest 存活闸
                       └─ _activity_seed_candidates() 1488（M2.3.1 活动独立配额）
   │
   ▼
④ 表达决策        tick_express_check() 6421 → _evaluate_expression() 2050
                  → _evaluate_expression_v2() 3146   ← 唯一最终决策者
                  ├─ 入口退避：defer/suppress recheck（3194-3210）
                  ├─ P-a 纯枢纽闸（3217-3258）
                  ├─ 成本闸：小时帽 → duplicate_recent → no_new_proposition
                  │                              （3297-3308，social lane 可豁免后者）
                  ├─ 通道分流（3320-3351）
                  │   ├─ social  → social_context_bar_met（不要求新认知增量）
                  │   └─ cognitive → episodic/emotion/concept_hot/self_ref → statement_bar_met
                  └─ argmax → best CI（owed 优先）
   │
   ▼
⑤ 消息发送        _express() 5108
                  ├─ LLM 调用 nlp.ask("proactive_express")（全系统唯一主动表达 LLM 点）
                  ├─ 出口治理：echo / grounding / provenance / ENV / audit / leak_guard
                  ├─ comm_state.stamp_told（5631-5653，文本定稿后）
                  ├─ CI.status = ST_EXPRESSED + expressed_text/expressed_at_ts（5823-5837）
                  ├─ chat_log.record(user_input="(主动)", proactive=True)（5843）  ← 写于投递前
                  ├─ self._queue.append（5857，有界 deque，网页轮询取走）
                  ├─ channels.deliver(Utterance)（5893，Charon 桌面气泡）
                  └─ _propose_communicate() 5916
                       └─ action_manager.propose(communicate) → action_system
                          └─ note_delivery() 5966（回执）
                             └─ _stamp_shared() 2418（送达成功才盖材料分享戳）
   │
   ▼
⑥ 表达记录（四条平行轨道，互不通讯）
   ├─ chat_log.json：1079 条，595 主动 / 484 回复，含 time/user_input/system_response/proactive/claims
   │                  ❌ 无 ci_id、无 delivery、无 success、无 topic_key
   ├─ CI.extra_attrs：expressed_text（会被剪枝）
   ├─ _spoken_ring：内存 deque(maxlen=12)、3600s 窗口、重启即失
   └─ 表达_* 图节点：460 个，仅回复路径经 expression_feedback.record_expression 写入
                      ❌ 主动表达一条都没有（已用生产图验证）
```

## A.2 关键数据结构与状态变化

| 阶段 | 结构 | 状态变化 |
|---|---|---|
| 认知形成 | `CI.extra_attrs`（type=communication_intention） | 无 → ST_FORMING → ST_READY |
| 认知合并 | basis 重叠≥40% | 同 CI 强化，`reinforced+1`，`last_change_ts` 更新 |
| 候选入池 | `_expression_candidates()` 返回 list | 无状态写入（每拍重算） |
| 决策 | `ea["expression_eval"]` | verdict=express/defer/suppress；盖 `last_defer_ts` / `last_suppress_ts` |
| 定稿 | `ea["status"]` | ST_READY → ST_EXPRESSED；写 `expressed_text`、`expressed_at_ts` |
| 投递 | `ea["delivery"]` | pending → delivered / say_failed / pending_retry |
| 材料记忆 | basis 节点 `last_shared_ts` | 仅 note_delivery(success=True) 时覆盖写入（单值，非历史） |

---

# B. 根因分析

## B.1 元认知四连的逐步复现（已证实，生产证据）

`CI_619867019`（2026-12-07 13:04:30「刚把元认知那事儿理清楚了」）：

| 环节 | 实际读数 | 为什么没拦住 |
|---|---|---|
| `expression_eval` | `verdict=express, reason=statement_bar_met, score=0.858, bar=0.67` | 过了最终闸 |
| `evidence` | `episodic=True, self_ref=True` | hypothesis 节点位于 **episodic 空间**，被当成"经历过" |
| basis #1 | `Self`（self 空间） | `self_ref=True` 足以单独给认知通道资格（3335-3339） |
| basis #2 | `假设：立场: 一次说一件事与…`（`type=hypothesis, source=co_structure`，episodic 空间） | 空壳共现提问，`prop_text()=''`；`_share_eligible` 的 hypothesis 豁免直接放行（1387-1392） |
| basis #3-6 | 4 个 `ActionIntent_Suggest`（3 天前的 12-04） | 同样 `prop_text()=''` |
| `_cg_allows` | 提取到 **0 个命题** → `return True`（2694-2695） | 命题级去重完全失效 |
| `_is_duplicate_recent` | 13:04 时这批节点尚无分享戳 → `all_told=False` → 放行 | "从未分享" 等于 "新"，即使内容是四天前的 |
| `_semantic_repeat_hit` | 1 小时内存环 + `_has_new_evidence()` 放行（2979-2980） | 距上次 11-30 / 12-02 / 12-03 已数天，环里根本没有 |

**覆盖盖戳的直接证据**：13:04:31 `note_delivery` 给这批 basis 盖上 `last_shared_ts=1796619871.27`；13:34:47 另一条表达（「对，是我刚才多嘴」）用了一个把 `ActionIntent_Suggest_1796097868` 替换成 `1796618050` 的新 basis 组合，把另外 5 个节点的戳覆盖成 `1796621690.52`（13:34:50）。`_stamp_shared` 只存**最后一次**，不存历史。

**chat_log 里的四次**（已证实）：

| 时间 | 原文 | 通道 |
|---|---|---|
| 11-30 21:17:12 | 刚把「元认知」这个词彻底搞清楚。 | 主动 |
| 12-02 20:03:56 | 刚把「元认知」这个词彻底捋清楚了 | 主动 |
| 12-03 00:07:13 | 刚在整理白天记下的东西，脑子里忽然蹦出个词——"元认知"。 | 主动 |
| **12-07 13:04:30** | **刚把元认知那事儿理清楚了** | 主动 |
| 12-07 13:12:09 | 用户："不是之前已经理清楚了吗" → "对，是我刚才多嘴了" | 回复 |
| 12-07 13:34:47 | 对，是我刚才多嘴 | 主动（再次复述 13:12 的回复） |

## B.2 直接触发原因 vs 深层设计缺陷 vs 相关非根因

| 层级 | 条目 | 代码证据 |
|---|---|---|
| **直接触发** | ① `novelty=0.0` 不阻止表达：它只是 `focus_score` 的 0.10 权重分量，`social_drive` 权重 0.30，且 `val=salience-supp` 里的 salience 不含 novelty | `continuous_cognition.py:905-911`、`3262` |
| | ② hypothesis 无条件豁免跨过 `_share_eligible` | `1387-1392` |
| | ③ 空壳 hypothesis 位于 episodic 空间 → 伪造 `episodic=True` | `2213-2214` + 生产图 `graph_space=episodic, source=co_structure` |
| | ④ `_cg_allows` 对 0 命题 basis 直接放行 | `2694-2695` |
| | ⑤ `_is_duplicate_recent` 的 `all_told` 要求 `last_shared_basis` Jaccard≥0.5；basis 漂移即判"不同配方"放行 | `3054-3067` |
| | ⑥ `_has_new_evidence` 中"查不到/无戳 → 当新" | `2495-2496`、`2510-2512` |
| | ⑦ `_semantic_repeat_hit` 1h 内存环，且 `_has_new_evidence` 为真时整段跳过 | `2977-2980`、`420` |
| **深层设计缺陷** | A. 表达历史不是一等事实：无 ci_id / 送达状态 / topic_key，主动表达不建 `表达_*` 节点 | `chat_log.py:84-117`、`app.py:7652`、`cc:5843`、`cc:5870`、生产图 460 个表达节点中 0 条对应今天的主动表达 |
| | B. 「新」被绑定到**节点是否首次分享**，而非**命题/话题是否首次表达** | `3010-3026`、`2480-2513` |
| | C. 三套平行的"说过没有"判定互不通讯：图谱 `last_shared_ts` / 内存 `_spoken_ring` / `comm_state.told` | `2418`、`2967`、`comm_state.py` |
| | D. 认知状态与表达状态混在同一个 `CI.extra_attrs`（status/basis/delivery/expressed_text 共存） | `5823-5837`、`5928-5932` |
| | E. 下游通道可豁免上游约束：social lane 跳过 `no_new_proposition`，`_has_new_evidence` 跳过语义去重 | `3301-3308`、`2979-2980` |
| **相关但非根因** | 全局 12h 种子间隔导致 activity SocialSeed=0 | `1657-1659`；这是"不说"，不是"说错" |
| | 24 字去重截断 | 是换词绕过的表现层，非根因 |
| | 生产停机 12-04~12-06 | 加剧了间隔，但不产生复读 |
| | hypothesis 节点本身存在 | 结构副产品本身无害，问题是被当作经历证据 |

## B.3 七类架构缺陷逐条核对

| # | 缺陷假设 | 是否存在 | 实际代码证据 |
|---|---|---|---|
| 1 | 同一事实在不同模块含义不同 | ✅ 存在 | ① `novelty` 在 `_pulse` 是"焦点相对上一拍变化"，在任务语境中被当作"内容新"；② `episodic` 空间既承载真实经历也承载 `co_structure` hypothesis；③ `last_shared_ts` 是"材料盖戳"，被当成"表达历史" |
| 2 | 认知状态与表达状态未区分 | ✅ 存在 | 同一个 `CI.extra_attrs` 同时装 `basis/activation`（认知）与 `status/expressed_text/delivery`（表达） |
| 3 | 表达历史无法反馈到候选生成 | ✅ 存在 | `_topic_candidates` 明确"绝不读 system_response"（3992-3995）；主去重链全程不查 chat_log；只有活动候选单独读 60 条（1506-1523） |
| 4 | 表达资格由多模块分散决定 | ✅ 存在 | `_share_eligible` / `_cg_allows` / `_is_duplicate_recent` / `_semantic_repeat_hit` / `_evaluate_expression_v2` 五处各自判定 |
| 5 | 下游指标绕过上游约束 | ✅ 存在 | social lane 豁免 `no_new_proposition`（3301-3308）；`_has_new_evidence` 豁免语义去重（2979）；hypothesis 豁免 `_share_eligible` |
| 6 | 缺乏对自身表达行为的可追溯记录 | ✅ 存在 | chat_log 1079 条中 `ci_id/delivery/success` 字段数均为 0；460 个 `表达_*` 节点里今天 3 条主动表达一条都没有 |
| 7 | 模块重复职责或矛盾判断 | ✅ 存在 | 三套去重各用一套判据：图谱戳（节点级）、语义环（1h 内存）、told（命题级）；同一句话可能一套判新、一套判旧 |

---

# C. 两种修复方案

## C.1 方案一：最小局部修复（不改架构）

| 项 | 修改位置 | 做法 | 副作用 |
|---|---|---|---|
| 1 | `_evaluate_expression_v2` 入口（约 3297 前） | 新增「主题级复述检测」：从 `chat_log.recent()` 取 proactive 行，规范化 topic_key；对 `verdict=express` 的候选，若同 topic_key 在历史中出现过且 `CI` 无 `last_change_ts` 晚于该时间 → 改 `suppress` | 读 chat_log 增加开销；阈值需调；可能误杀同主题真进展 |
| 2 | `_share_eligible`（1387-1392） | hypothesis 豁免加条件：仅当 hypothesis 节点有 `content` 且非 `source=co_structure` 才放行 | 部分合法新假设被挡，需补替代路径 |
| 3 | `_basis_evidence`（2213-2214） | `episodic=True` 排除 `type=hypothesis` 且 `source=co_structure` 的节点 | 依赖字段稳定性；旧数据无 source 时行为变化需评估 |
| 4 | `_cg_allows`（2694-2695） | `pairs==0` 时不再无条件 `return True`，改为对 `Self+hypothesis+ActionIntent` 组合返回 False | 纯元认知念头整体沉默，违反"自我反思可分享"的设计意图 |
| 5 | `_semantic_repeat_hit`（2977、2987） | 窗口从 3600s 扩到 7d，`spoken_ring` 从内存改为落盘 | 误杀风险上升；需要持久化层 |

**局限**：五处补丁分别修五个症状，没有建立统一的表达历史事实。将来新增通道（contextual / 新 activity 路径）仍会绕过。这正是用户要求避免的"补丁集合"。

## C.2 方案二：结构性修复（调整已有模块，不新增独立系统）

核心思路：**把"表达"提升为认知系统的一等事实，让所有通道共用同一个"相对表达史的新颖性"判定。**

| 步骤 | 调整已有模块 | 具体内容 |
|---|---|---|
| ① 统一表达事件 | `expression_feedback.record_expression`（已有） | 主动表达也调用它，写 `表达_*` 情景节点；字段补 `ci_id`、`topic_key`、`basis`、`delivered`、`sent_at`。删除 `cc:5870` 的 `buffer.add_expression` 单独写入 |
| ② 建立话题身份 | `chat_log.py` + `expression_feedback` | 表达时抽出 `topic_key`（复用 `_norm_topic_key`），同时写进 chat_log 行与表达事件节点；这是"我说过这个话题"的锚 |
| ③ 统一新颖性判定 | `continuous_cognition._has_new_evidence`（改造为唯一入口） | 输出四态：`brand_new` / `new_evidence` / `material_change` / `reactivation` / `rephrase`。输入 = 表达事件节点 + 图谱材料变化。所有通道共用 |
| ④ 决策单一化 | `_evaluate_expression_v2` | 保留唯一最终决策权；各通道只提供"语境合法性"，不再豁免去重。`social lane` 的 `no_new_proposition` 豁免移除，改由统一新颖性判定决定 |
| ⑤ 状态分离 | CI 与表达事件节点 | CI 只保留认知状态（`basis/activation/status`）；`expressed_text/delivery` 迁到表达事件节点，CI 用 `expr_event_id` 引用 |
| ⑥ 允许真进展 | 统一新颖性判定 | 新证据/实质变化到达时更新 `topic_key.last_change_ts`，旧话题可重新分享；无新内容的完成态陈述（"刚把 X 理清楚了"）一律查历史 topic_key 拦下 |
| ⑦ 避免过沉默 | `expression_feedback` + 决策 | 表达事件节点记录"尝试过但被治理 veto"，区分"没说"与"说了没送到"；去重只针对实际送达，失败不误伤 |

**关键性质**：不新增模块、不新增语义去重器、不降 social_drive、不加黑名单。只是把已经存在的三套表达记录合成一套一等事实。

---

# D. 方案对比与推荐

| 维度 | 最小局部修复 | 结构性修复 |
|---|---|---|
| 根因解决程度 | 低：修 5 个症状，"换一个通道/换一种节点组合"仍可绕过 | 高：表达历史成为统一事实，所有通道共用一套新颖性判定 |
| 代码侵入性 | 中：5 处分散改动，每处都要回归 | 中高：改 `expression_feedback`、`chat_log`、CC 三个模块的接口与数据流 |
| 长期维护成本 | 高：每发现一种新绕过就加一条规则，规则集合持续膨胀 | 低：新增通道自动继承统一判定 |
| 运行性能 | 每拍多读若干 chat_log 行；无额外写图 | 每次表达多写一个图节点；判定集中后反而减少重复扫描 |
| 对现有认知能力影响 | 中：hypothesis / self_ref 资格收紧可能减少合法反思表达 | 低：不动扩散、激活、CI 形成；只动"表达侧的记账与判定" |
| 对主动表达能力影响 | 有过度沉默风险（历史 topic 一律拦） | 可控：四态新颖性明确放行"新证据/实质变化" |
| 潜在副作用 | 阈值难调；复发路径多 | 表达事件节点增加图谱规模；历史数据迁移需兼容旧 chat_log |

**明确推荐：方案二（结构性修复），分两步落地。**

| 步骤 | 内容 | 理由 |
|---|---|---|
| 第一步 | 只做 ①②（主动表达写入 `表达_*` 事件节点 + topic_key） | 低风险、纯增量；先让"她说过什么"成为可查询事实，不马上改变任何决策 |
| 第二步 | 做 ③-⑦（统一新颖性 + 决策单一化 + 状态分离） | 在第一步拿到真实表达事件数据后再切判定，避免盲调 |

**不建议方案一作为终点**：它要同时维护五条判据，正是审计任务明确禁止的"补丁集合"。可作为方案二落地期间的临时止血，但必须标注为临时。

---

# E. 测试设计（10 项，可区分"该说"与"不该说"）

| # | 场景 | 构造 | 期望 | 防误杀检查 |
|---|---|---|---|---|
| 1 | 同一主题连续换词 | chat_log 有"搞清楚/捋清楚/理清楚 X"三条，新 CI 为"刚把 X 想明白了"，basis 无新节点 | **不说**（suppress，topic 级复述） | 同场景给 CI 加一个新证据节点 → 必须说 |
| 2 | 同一假设重新激活 | hypothesis 节点被重新激活，无新证据，无新表达事件 | **不说** | hypothesis 附带新 `content` → 必须说 |
| 3 | 同一主题出现真正新证据 | chat_log 有 X，新 CI basis 含 `last_change_ts` 晚于上次表达的新节点 | **说**（new_evidence） | 验证四态输出为 `new_evidence` 而非 `rephrase` |
| 4 | 旧认知发生实质变化 | 旧命题被 `belief_revision` 改写，basis 有 `viewpoint_ts` 晚于上次分享 | **说**（material_change） | 仅激活升高、内容未变 → 不说 |
| 5 | 不同主题内容相似 | 两个 CI 语义余弦高但 topic_key 不同，各有独立真实材料 | **说**（不同话题） | 防止用相似度一刀切 |
| 6 | 社交驱动力高但无新信息 | `social_drive=3.07`, `novelty=0`, basis 无新料，chat_log 有同话题 | **不说** | 有真实未聊完的用户话题（A/open）→ 允许说，但换 `remind` 而非 `statement` |
| 7 | 表达发送失败 | 治理后 `note_delivery(success=False)` | 表达事件节点标 `delivered=false`；材料分享戳**不盖**；重试允许 | 验证不会因失败永久封杀该话题 |
| 8 | 同一候选被多路径重复生成 | cognitive + social + activity 三条路径同拍产出同 topic_key | 只投一条，其余标记"同表达事件已存在" | 三条路径各自有独立新料时 → 允许三条 |
| 9 | 长时间未表达后重激活旧主题 | 距上次 7 天，无新证据 | **不说**（时间不是新信息） | 有 `revisit_reason`（真经历+兴趣锚+间隔+次数）→ 允许说，标 `revisit` |
| 10 | Haru 分享真正有价值的新发现 | 新 `activity_experience` 节点（具体标题+URL），chat_log 无同 topic | **说**（brand_new），且表达事件节点完整记录 ci_id/topic_key/basis | 验证不会因新增 topic_key 判定而过度沉默 |

**统一断言口径**：每项测试同时断言 `verdict` 与 `novelty_state`；禁止只靠"全面禁止重复分享"获得通过率。

---

# F. 最终判断

| 判断项 | 结论 |
|---|---|
| FAS 是否已有完整、统一、可追溯的认知与表达生命周期？ | **否。** 认知侧（`_pulse` → CI → 扩散）相对完整；表达侧是一组分散的判定与四条互不通讯的记录轨道 |
| 最根本缺陷 | **表达历史不是认知系统的一等事实。** 系统知道"材料被分享过"，不知道"这个话题我说过了"，于是换节点组合即可重获"新"身份 |
| 次要缺陷 | 新颖性语义被分裂为多个互不兼容的定义；下游通道可豁免上游约束；认知状态与表达状态混装 |
| 是否已经证实的复发机制 | 是：元认知 4 次 + 13:34 对 13:12 回复的主动复述，均有 chat_log 与 CI 证据 |
| 是否需要新增模块 | 不需要；调整已有 `expression_feedback`、`chat_log`、`continuous_cognition` 即可 |
| 本轮是否修改任何东西 | **没有。** 只读审计，生产未动 |

---

## 证据索引

| 结论 | 证据位置 |
|---|---|
| 唯一最终决策者 | `FAS-Cognitive/continuous_cognition.py:3146-3386` |
| 资格三路 OR / hypothesis 豁免 | 同文件 `1360-1393` |
| 社交 lane 豁免 no_new_proposition | 同文件 `3301-3308` |
| 新颖性定义 = 1−焦点连续性 | 同文件 `839-842`、`905-911` |
| 材料去重靠 `last_shared_ts`，判不了放行 | 同文件 `3009-3118`、`2480-2513` |
| 语义去重 1h 内存环 | 同文件 `2967-3007`、`420` |
| 分享戳只在送达回执盖 | 同文件 `6001`、`2418-2440` |
| 主动表达写 chat_log 在投递前 | 同文件 `5841-5845`、`5893-5911` |
| 主动表达不建表达事件节点 | 同文件 `5870`；生产图 460 个 `表达_*` 中今天 3 条主动表达 0 命中 |
| chat_log 结构 | `FAS-Cognitive/chat_log.py:84-135`；生产 `data/chat_log.json` 1079 条，关键字段计数为 0 |
| 全局 12h 种子间隔 | `FAS-Cognitive/continuous_cognition.py:1657-1659` |

**审计完成，停止。等待确认下一步。**
