# FAS / Haru · 表达生命周期设计修订（第三轮）

## 零、本轮性质、边界与取证口径

| 项 | 内容 |
|---|---|
| 性质 | 第二轮设计的**最小修订**，不是重新设计，不是实施 |
| 本轮动作 | 未改代码、未改配置、未写生产图谱、未改历史数据、未部署、未重启生产；只产出本文件 |
| 取证范围 | 仅读取为四个问题所必需的源码与数据：`expression_feedback.py`、`comm_state.py`、`belief_revision.py`、`action_system.py`、`minecraft/embodiment.py`、`continuous_cognition.py` 相关段、`app.py` 相关段、`episodic_buffer.py`、`diffusion_engine.py` 相关段；生产 `data/runtime_graph.json`、`data/chat_log.json`、`data/action_history.jsonl`、`logs/action.jsonl` 只读抽样 |
| 口径 | 「已证实」= 代码行或生产数据实测；「实测」= 用真实文本调用现有纯函数得到的结果；「设计决策」= 本轮提出的改法；「未知」= 现有系统无法判定 |
| 修订原则 | 能不改就不改；能复用就不新增；判不了就 `unknown`；不引入新状态去掩盖旧状态无法判定 |

---

# 一、问题 1 修订结论：G1 实施边界

## 1.1 `record_expression()` 五项副作用的逐一归属（已证实）

源码：`expression_feedback.py:78-164`。该函数是一次调用捆绑五件事：

| # | 副作用 | 代码位置 | 归属 | 主动表达能否直接复用 | 理由 |
|---|---|---|---|---|---|
| 1 | 写 `表达_*` 事件节点 + `Haru -[经历]->` / `-[涉及]->行为` / `-[关于]->话题` 三类边 | 94-129 | **表达事件记录（核心）** | 可以，但必须去掉激活点火 | 节点/边本身是记录；激活是另一个后果（见 #2） |
| 2 | `node.activation = max(..., 0.4)` + `engine.mark_active([nid])` | 132-136 | **表达事件记录附带的认知点火**，不是纯记账 | **不可以** | 新增激活源会进入扩散前沿（`diffusion_engine.py:176-181,517-519`），改变后续候选竞争＝改变表达行为，违反「G1 不改决策」 |
| 3 | `_set_pending(kg, {expr_id, behavior, context, ts, ...})` | 137-141 | **回复反馈机制** | **不可以** | `_反馈注视` 是**单值**指针；主动表达写入会顶掉上一句回复表达，`observe_response`（`app.py:6275`）随后测的就是错误对象 |
| 4 | `buffer.add_expression({...})`（内存兼容视图） | 142-158 | **兼容性视图** | **不可以** | 主动路径已有自己的 buffer 写入（`cc:5867-5880`，带 `proactive=True`）。再写一次会造成同一句话两条 buffer 项，`app.py:6281` 的 `last_unannotated_expression()` 会指向错误的一条，改变 reflection 回填 |
| 5 | 返回 `nid`；整体 `try/except` 吞异常返回 `None` | 88-89,162-164 | 调用契约 | 可以 | 「不阻塞回合」纪律需保留，但 G1 必须让失败可观测 |

**结论**：`expression_feedback` 的**结构位置**仍适合作为表达事件入口，但 `record_expression()` **不能整体复用**。第二轮「先接调用、再删旧写」的方向正确，但当时未识别 #2 的认知点火后果，因此该方案在 G1 会改变行为。

## 1.2 两条路径的真实调用时序与每步失败状态

### A. 回复表达（`app.py`，已证实）

| 步 | 代码 | 动作 | 失败后状态 |
|---|---|---|---|
| R1 | `app.py:5426` | `expression_feedback.pre_baseline(kg, engine)` 取 `_反馈注视` 指向表达的激活基线 | 无 pending → 返回 `None`，本轮 `observe_response` 直接不观察，不记任何反馈 |
| R2 | `app.py:4793` 之后 | 用户输入激活 + 扩散 | 与本问题无关 |
| R3 | `app.py:6275-6277` | `observe_response(pre=_fb_pre, ...)` | 未成立回应 → 只在当前表达节点 `no_response_turns+1`（`ef:254-259`）；成立 → 建用户表达/反馈节点、写回 `feedback`、**`_clear_pending()`**（`ef:364`） |
| R4 | `app.py:7652-7660` | `chat_log.record(user_input, system_response, ...)` | 对话流水缺失，不影响事件记录 |
| R5 | `app.py:7663-7667` | `cc.note_spoken(llm_answer)`（仅回复路径写语义环） | 静默跳过，语义环少一条 |
| R6 | `app.py:7673-7692` | `record_expression(...)` = 事件节点 + 边 + 激活锚 + `_set_pending` + buffer 视图 | 整体异常吞掉返回 `None`：**可能半写**（节点已建但注视/buffer 未写），当前无补偿 |
| R7 | 下一轮 R1 | 新的 `pre_baseline` 取刚写的注视 | 若 R6 半写到 #3 之前 → 注视仍指上一句，下一轮反馈测错对象 |

> 注意 R3 先于 R6：本轮观察的是**上一轮**表达，本轮回复的事件在 R6 才建。这个顺序不能在 G1 改动。

### B. 主动表达（`continuous_cognition.py`，已证实）

| 步 | 代码 | 动作 | 失败后状态 |
|---|---|---|---|
| P1 | `cc:5780-5837` | LLM 生成 → 治理 veto → `CI.status=EXPRESSED` + `expressed_text` | 治理否决 → 无文本，无后续步骤 |
| P2 | `cc:5841-5847` | `chat_log.record(..., proactive=True, claims=...)` | 流水缺一条，仍继续 |
| P3 | `cc:5848-5850` | `_save_fn()` 落盘 | 落盘失败仅告警 |
| P4 | `cc:5851-5866` | `_queue.append`（前端取走用） | 队列有界，溢出淘汰计数，消息本体仍在图/日志 |
| P5 | `cc:5867-5880` | `buffer.add_expression({proactive: True, ...})` | 静默跳过 |
| P6 | `cc:5890-5904` | `channels.deliver`（桌面气泡等） | **呈现出口，不是送达回执**；异常只 debug |
| P7 | `cc:5916-5932` | `_propose_communicate`：先写 `CI.delivery={status:pending, action_id}` 再 propose（顺序不可反，注释已说明同步回调依赖） | 无 action_manager → `no_action_manager` |
| P8 | `cc:5944-5964` | `am.propose(...)`；被拒 → `pending_retry` + `retry_after` | 一次性重投机会，见 P11 |
| P9 | `action_system._start → _communicate`（`embodiment.py:580-619`） | 走 `channel_hub.send_text("charon", text)`；`ok=True` 返回 success | 失败如实返回 `say_failed` + detail；**不对用户话兜底进 MC 桥** |
| P10 | `action_system._settle:590-676` | 统计 + `action_history.jsonl` 落盘 + `on_settled` + **`cc.note_delivery` 回调（645-651）** | 回调异常被吞；此时历史已有结算但 CI 仍 pending |
| P11 | `cc:5966-6081` `note_delivery` | 只认领 `action_id` 匹配且 `status==pending` 的 CI；成功 → `_stamp_shared` + `comm_state.stamp_told`；失败含 bridge → `pending_retry` | 二次同 action_id 回调不匹配，天然不重复 |
| P12 | `cc:6445-6449,6083-6119` | 每拍 `_retry_pending_delivery()` 只处理 `pending_retry` 且 `attempts<2` | 仍拒 → `abandoned`；**`pending`（已提交无回执）不在处理范围** |

## 1.3 修订后的 G1 最小实施范围

**设计决策**：G1 只做「主动表达留下一个持久表达事件」，且**只在行动层结算后写**（P10/P11 之后），不在候选形成或生成时写。这是相对第二轮「候选形成即创建 DRAFT 事件」的**收缩**：草案/资格/生成阶段事件全部延后到 G3+。理由：结算后写，事件节点不可能反馈进本次决策，行为中立性最容易证明。

| 改动 | 文件/函数 | 内容 | 不改什么 |
|---|---|---|---|
| G1-a | `expression_feedback.py`：新增窄函数 `create_expression_event(kg, ci_id, lane, text, basis, topic_key, receipt, ...)` | 只做 #1（节点 + 三类边），**activation 保持 0、不 `mark_active`、不 `_set_pending`、不写 buffer**；返回 `nid`；确定性 id 由 `(ci_id, action_id)` 派生以便幂等；已存在则直接返回原 id | 不改 `record_expression` 的外部行为 |
| G1-b | `expression_feedback.py`：`record_expression` 内部把 #1 的实现替换为调用 G1-a，然后**原样保留** #2/#3/#4 的顺序、参数、异常边界 | 纯代码搬移，回复路径逐字段等价 | 不改 `observe_response`、`pre_baseline`、`_set_pending` 语义 |
| G1-c | `continuous_cognition.py`：`note_delivery` 在 `with kg._lock` 块外、拿到 `hit` 之后调用 G1-a | 成功与失败都写事件；`delivery_status` 记 `channel_accepted` / `say_failed` / `pending_retry`；`sent_at` 只在 `success=True` 时写 | 不改 `_stamp_shared` / `stamp_told` / 承诺销账 / 返回值；写入异常只告警，不影响回执 |
| G1-d | 测试（独立副本） | 回复路径字段级等价测试；主动路径 18 场景回放；**新增节点/边不改变扩散的 A/B 对照测试** | 不接生产 |

**明确不做**（G1 内禁止）：
- 不改 `_evaluate_expression_v2` / `_share_eligible` / `_has_new_evidence` / `_cg_allows` / `_semantic_repeat_hit`。
- 不新增 `classify_novelty` 调用（第二轮 G2 才影子运行）。
- 不把主动表达写进 `_反馈注视`（R3 的观察对象不变）。
- 不新增主动 buffer 写入（P5 保持原样）。
- 不把 `P6 channels.deliver` 当作送达回执。
- 不为旧 460 个节点批量回填字段（第二轮 F 章的迁移整体延后到 G4；G1 只写新事件）。

## 1.4 无法证明 G1「行为完全不变」的阻塞点（必须诚实列出）

| # | 阻塞点 | 为什么现在不能证明 | 解除条件 |
|---|---|---|---|
| B1 | 新增节点 + 三类边是否绝对不影响扩散 | 静态分析支持中立：`diffusion_engine.py:176-181,517-519` 只把 `activation>0` 的节点/边纳入前沿；`get_topk` 从前沿取；新增节点是 `declarative-episodic`（非 `procedural`，不进动作队列，727-739）。但这是**静态推断，不是实测证明** | 独立副本上做 18 场景 A/B 回放，逐拍比对 top-k、CI 集合、verdict 完全一致 |
| B2 | G1-b 的代码搬移是否逐字段等价 | `record_expression` 的 #1 与 #2/#3/#4 共用一个 `kg._lock` 块（94-129）外的锁后逻辑；拆函数后若锁边界或异常吞没点变了，回复路径的失败状态会变 | 字段级等价单元测试：`kg.nodes` 快照、`_反馈注视`、buffer 三项逐字段比对，含 #1 失败注入 |
| B3 | 半写状态 | 现有 `record_expression` 整体 `try` 吞异常，节点建成后 #3 失败会留下无注视的事件；G1-a 若被调用失败，可能留下有事件无回执更新 | 确定性 id + 存在即返回；事件写入失败只告警并保留 CI 原 delivery，绝不回滚已成功的回执 |
| B4 | `note_delivery` 的送达语义 | `success=True` 只表示 `channel_hub.send_text` 返回 ok（`embodiment.py:591-602`），不等于用户已看到／已读 | G1 的字段名用 `channel_accepted`，**不写 `sent_at` 作为"用户收到"**；`sent_at` 的语义在文档中限定为"通道回执时刻" |

> **结论**：G1 可以在「静态中立 + A/B 回放通过」的前提下进入；在此之前不能宣称「已证明不改变行为」。B1/B2 是放行闸。

---

# 二、问题 2 修订结论：六态新颖性模型校准

## 2.1 三条硬约束（本轮明确写入判据）

1. **激活强度变化不算认知变化**；`last_change_ts` 只在 reinforce 时更新（`cc:_merge_or_form`），不得作为 novelty 输入。
2. **basis 节点组合变化不算新颖性**；换了几个节点但命题与证据都没变 → `reactivation`。
3. **新节点出现不等于新证据**；节点必须是非排除集、非 `internal_trace`、非 `activity_browse*`，且与原命题有可解释的支持/反驳关系（`_has_new_evidence:2480-2513` 现有的「查不到就当新」fail-open 必须废弃）。

## 2.2 修订后的六态定义（判定 + 正例 + 反例）

> 示例来源标注：【真】= 生产数据实测；【合】= 合成案例，无真实样本。

| 状态 | 判定依据（确定性优先） | 需要语义推理的部分 | 正例 ≥2 | 反例 ≥2 |
|---|---|---|---|---|
| `brand_new` | 命题文本与已有表达事件**全文本**比对均不匹配（`_contain` 双向 <0.85 且 `is_matched` 双向 false），且存在至少一条晚于该命题相关历史的真实材料节点 | 该材料与命题是否相关 | 【真】12-07 13:34「守望先锋和猪猪侠联动了，12月6号官宣的」（新活动节点）；【真】12-07 12:10「刚逛到一篇讲 LLM UI 常见毛病…」（新浏览材料） | 【真】12-07 13:04「刚把元认知那事儿理清楚了」（旧命题换词）；【真】12-07 13:34「对，是我刚才多嘴」（无新材料，纯回应） |
| `new_evidence` | 命题已表达；存在证据 E：非排除集、`E.created_at > 该命题上次表达时刻`、且 E 与该命题有图边或同命题锚 | **E 是否真的支持/反驳该命题**（现有图缺 `支持/反驳` 语义边时不能自证） | 【合】命题「后量子加密很急」已说；新到一条 NSA 材料且图边指向该命题；【合】用户给出与旧命题相反的新事实并落成事实边 | 【真】仅 CI 激活升高（元认知四连）；【真】basis 从 `[Self, 话语_x]` 换成 `[Self, 话语_y]`（组合变了，证据没变） |
| `material_change` | **必须**有 `belief_revision` 的结构证据：边带 `revises` / `superseded_by`，或节点带 `belief_revised_ts`；且新结论文本与旧结论关键锚不同 | 修订是否触及**结论方向**（措辞改写不算） | 【合】`detect_and_revise` 返回 `supersede`，旧边 `superseded_by` 指向新结论；【合】`versioned` 且新结论方向与旧相反 | 【真】生产图当前 **0 个** `belief_revised_ts` 节点、**0 条**修订边 → 任何"我认为她改想法了"都不能落此态；【真】「搞清楚」→「捋清楚了」（0.833，仅措辞） |
| `new_inference` | 命题文本未表达过，但 basis 证据**全部**早于上一次相关表达（无新节点、无 revision），且 CI 带 `epistemic=inference/hypothesis` 标记 | 推论是否**实质新**且是否成立；无标记时不许推断 | 【合】由三条旧材料第一次推出「这几件事都指向同一个模式」；【真（弱证据）】12-03 00:07「脑子里忽然蹦出个词——元认知」——材料旧、命题锚新，但是否为实质推论无法从图证明 → 实际应落 `uncertain` | 【真】12-07 13:04「刚把元认知那事儿理清楚了」是旧结论复述，不是推论；【合】把旧假设换句式重说并标 `epistemic=hypothesis` → `reactivation/rephrase` |
| `reactivation` | 命题已表达、证据全旧、无 revision、无新节点；**纯确定性**即可判定 | 无 | 【真】「元认知」11-30 21:17 → 12-02 20:03 → 12-03 00:07 → 12-07 13:04 四连；【真】12-07 13:34「对，是我刚才多嘴」回应旧话题 | 【合】同一命题随后出现新证据节点（应升 `new_evidence`）；【合】用户当下明确追问，锚是用户本轮输入 → Social 通道可放行，局部判据不算 reactivation |
| `rephrase` | 语义同命题、结论锚一致、证据无新。用 `comm_state.is_matched` **双向任一为真** + 同主题 + 无新证据；**不能用 0.85 单独判定**（见 §三-2） | 同义/换词边界；结论锚是否真的一致 | 【真】「刚把「元认知」这个词彻底搞清楚。」↔「…彻底捋清楚了」（双向 `_contain` 0.833/0.769，`is_matched` 双向 true）；【真】「搞清楚」↔「理清楚了」（0.818） | 【真】共享前 24 字但结论不同：「…生成这个问题需要马上修复」↔「…生成这个问题可以先放着」（`_contain` 0.812/0.839，`is_matched` **仍为 true**）→ 必须判 `uncertain` 而非 `rephrase`；【真】同主题不同命题「表达历史无法反馈」↔「节点激活太高导致反复发言」（0.045/0.071） |
| `uncertain` | 任何必需输入缺失或判据互相冲突：命题文本为空、节点被剪枝、无表达历史可比、0.85 与 `is_matched` 结论相反、revision 记录存在但结论方向不明 | 全部兜底 | 【真】12-07「刚把元认知那事儿理清楚了」：旧表达只有 `answer_head`，无 `proposition`/`prop_anchor`，历史比对不完整；【真】上条共享前缀案例：0.85 判非 dup 但 `is_matched` 判命中 | 【合】同一命题的精确文本命中且证据无新 → 应落 `rephrase`，不是 uncertain；【合】有明确 revision 边且结论方向清晰 → 应落 `material_change` |

## 2.3 判断分层与失败策略（修订）

| 层 | 能由现有图谱/代码确定 | 必须由语义推理（无可靠实现 → `uncertain`） |
|---|---|---|
| 身份与时间 | 节点存在/类型/`created_at`/`last_shared_ts`、`cg` 存在与时间、`delivery=channel_accepted`、文本 `_contain`/`anchors`/`is_matched`、`revises`/`superseded_by` 边存在 | E 是否支持/反驳 P；两个表述是否同一命题；修订是否改变结论方向；推论是否实质新 |
| 失败策略 | 查不到 → **不再 fail-open**，落 `uncertain` | 判不了 → `uncertain`；Cognitive/Activity 通道 fail-closed，Social 通道仍可凭「用户当下锚」独立成立 |

**不新增状态**：`uncertain` 是六态之一，不是第七态；不为「无法判定」再建 `unknown_evidence`、`maybe_new` 等派生状态。

---

# 三、问题 3 修订结论：命题身份匹配校准

## 3.1 现有实现（已证实）

- `comm_state.norm()`：只保留字母数字与中日韩文字（`comm_state.py:30-31`）。
- `bigrams()` / `_contain(a,b)`：a 的二元组在 b 中的覆盖比例（34-45）。
- `MATCH_CONTAINMENT=0.5`（`is_matched`，92-99）；`DUP_CONTAINMENT=0.85`（`classify`，21-23,107-124）。
- `anchors()`：拉丁串按分隔符拆词 + ≥4 字中文串；`_anchor_hit` 检查锚是否出现在归一文本里（48-99）。
- `_norm_topic_key(s) = comm_state.norm(s)[:24]`（`cc:3879-3886`）。**生产图中 `prop_anchor` / `topic_key` 字段计数均为 0** —— 第二轮 B.2 里写的 `prop_anchor` 是**待新增字段**，不是既有事实，本轮明确纠正这一表述。
- `cg` 写在**承载文本的节点**上，幂等追加（`comm_state.py:147-176`），生产 20 个节点有 `cg`。

## 3.2 两个关键校准结论

### (1) 24 字命题锚**不适合**作为命题身份

实测（用 `comm_state.norm` 现场计算）：
```
a = 当前FAS的表达历史无法有效反馈到认知候选生成这个问题需要马上修复
b = 当前FAS的表达历史无法有效反馈到认知候选生成这个问题可以先放着
norm(a)[:24] == norm(b)[:24] == 当前FAS的表达历史无法有效反馈到认知候选生成这
_contain(a,b)=0.812, _contain(b,a)=0.839, is_matched(a,b)=True
```
结论：前 24 字相同但**结论相反**，`is_matched` 仍命中。若把 24 字锚当身份 → **误合并**，会把「马上修复」和「先放着」当同一命题，恰好压制真正的新结论。第二轮 B.2 把 `prop_anchor` 定义为身份的一部分必须撤销：**它只能做检索索引，不能做相等判据**。

### (2) 0.85 containment **没有验证依据，且在真实样本上失败**

生产真实四条元认知主动表达（`data/chat_log.json` 1055/1069/1071/1076）：

| 对 | `_contain` 双向 | 0.85 判 dup | `is_matched` 双向 |
|---|---|---|---|
| 「彻底搞清楚。」↔「彻底捋清楚了」 | 0.833 / 0.769 | **否**（判 news） | **True / True** |
| 「搞清楚。」↔「那事儿理清楚了」 | 0.417 / 0.455 | 否 | False / False |

`comm_state.classify([(a,旧),(b,新)], {a: cg})` 实测返回 `(['b'], ['a'])` —— **真实的近义改写被判成 news**。注释（21-22 行）说 0.85 是为了保留「没细读→读了一页」的实质尾差，这个意图合理，但它**不是 rephrase 检测器**。

修订用法：
- 0.85 只作为**高置信重复**的充分条件（命中→可直接判 `rephrase`/`reactivation`），未命中**不能**推出「新命题」。
- `is_matched`（0.5 + 锚）作为候选同命题判据，但它对结论差异也命中 → 必须再做**结论锚冲突检查**；冲突 → `uncertain`，不得合并。
- 结论锚冲突检查复用现有 `comm_state.anchors()`：若两句各自独有锚同时存在且互不包含（如「马上修复」vs「可以先放着」），判冲突。

## 3.3 五类测试（含预期结果，全部用现有纯函数实测或明确标合成）

| # | 测试 | 输入 | 实测/预期 | 风险 |
|---|---|---|---|---|
| T1 | 同一命题近义改写 | 「刚把「元认知」这个词彻底搞清楚。」vs「…彻底捋清楚了」 | 0.833/0.769 <0.85；`is_matched` 双向 true → **`rephrase`**（不是 `brand_new`） | 若只用 0.85 → **漏匹配**（已实测发生） |
| T2 | 同主题不同命题 | 「表达历史无法有效反馈到认知候选生成」vs「元认知节点激活太高导致反复发言」 | 0.045/0.071；`is_matched` false → **两个命题**，同 `topic_key` 不合并 | 若用 topic_key 去重 → **误合并** |
| T3 | 共享前 24 字但结论不同 | 「…生成这个问题需要马上修复」vs「…生成这个问题可以先放着」 | 24 字锚相同；0.812/0.839 <0.85；`is_matched` true → **`uncertain`**（结论锚冲突） | 若用 24 字锚或 `is_matched` 单独判 → **误合并** |
| T4 | 旧命题被修正 | 「一次只说一件事」vs「后来发现一次可以说两件事」 | 0.333/0.182；无 `belief_revision` 记录 → **`uncertain`**；有 `revises` 边才升 `material_change` | 【合】真实生产无 revision 记录，当前无法正向验证 |
| T5 | 一个命题属于多个主题 | 「用户开始玩VPet了」（`Steam_*` 节点）同时被「Steam」与「游戏」话题引用 | 0.444/0.5；`cg` 在**命题节点**上，一条；`关于` 边可多条 → **同一命题，多主题引用** | 若把 cg 挂在 topic_key 上 → 一处 told 导致另一处被误封 |

## 3.4 是否复用现有节点关系与 belief_revision（结论）

**是，且不新增语义数据库**：
- 命题身份 = 内容节点 `id`（存储身份）+ 全文本 `_contain`/`anchors`/`is_matched`（语义判据）；`topic_key` 仅检索索引。
- 多主题 = 命题节点上的多条 `关于` 边；`cg` 只挂命题节点，天然支持一命题多主题。
- 命题修正 = 直接读 `belief_revision` 写的边属性（`revises` / `superseded_by` / `supersedes_evidence`）和节点 `belief_revised_ts`（`belief_revision.py:114-175`）。
- **但**：生产图当前这三类证据计数为 0，因此 `material_change` 在上线初期**只能输出 `uncertain`**，不能靠"感觉她改主意了"升级。这是已知限制，不是设计缺陷。

---

# 四、问题 4 修订结论：送达与恢复语义

## 4.1 现状（已证实）

| 问题 | 事实 | 证据 |
|---|---|---|
| action pending 是否持久化？ | **否**。`self.current`（在飞动作）与 `self._goal_queue` 都是内存字段（`action_system.py:212-215`），重启即失。只有 `CI.extra_attrs.delivery` 在图上持久化，但**没有任何启动扫描**消费它 | `action_system.py:212-215,232-241`；`cc:6445-6449` 每拍只扫 `pending_retry` |
| `action_history.jsonl` 能否证明实际执行成功？ | **只能证明 `embodiment.execute` 返回了 success**，且**没有 `action_id`、没有文本、没有结果 detail**。记录字段只有 `action/target/success/reason/duration_s/source/ts`（577 条实测） | `action_system.py:244-281,613-614` |
| 回调丢失能否查询最终执行结果？ | **没有查询 API**。`history(n)` 只能按条数取尾部（`action_system.py:263-281`），无 `get_by_action_id`。但 `logs/action.jsonl`（fas_log）**有** `action_id` + `success` + `cycle_id` + `session_id`，可作为事后取证源（10MB 轮转，有 backup） | `fas_log.py:144-162`；`logs/action.jsonl` 实测尾行 |
| 重启后如何区分三种状态？ | 现有系统**区分不了**「未执行 / 失败 / 成功但回执丢失」，因为 CI 侧三者都表现为 `delivery.status=pending` 或 `pending_retry`，且无启动对账 | `cc:5966-5982,6083-6119` |
| 是否存在安全重试条件？ | **仅一种**：`propose` 明确拒绝（忙/守卫，`started=False, queued=False`）时从未执行，重试安全——这是现有 `pending_retry` 分支。已提交但无回执的重试**不安全**，因为可能已经送达 | `action_system.py:285-346`；`cc:5944-5964` |
| `success=True` 的真实含义 | `embodiment._communicate` 中 `channel_hub.send_text("charon", text)` 返回 `ok`；**不是用户已读** | `minecraft/embodiment.py:591-602` |

## 4.2 修订后的状态转换表（只新增 `unknown`，不新增重试状态）

| 当前状态 | 触发 | 下一状态 | 依据 | 是否重发 |
|---|---|---|---|---|
| `pending`（CI 已写 action_id，已 propose） | `_settle` 成功回调 `note_delivery(success=True)` | `channel_accepted` | 行动层回执 = 通道接受 | 否 |
| `pending` | `_settle` 失败回调，`reason` 含 `not_connected/bridge` | `pending_retry`（现名保留） | propose 已被执行但通道失败；`embodiment` 对"用户"不兜底 | 一次安全重投（**同一文本，新 action_id**） |
| `pending` | `_settle` 失败回调，其他 reason | `say_failed` | 明确失败回执 | 否 |
| `pending` | 进程重启，启动扫描 | **`unknown`** | CI 仍 pending，无法区分未执行/失败/已送达丢回执 | **否** |
| `unknown` | 人工/后续核查询 `logs/action.jsonl` 的 `action_id` | 有 `action_settled success=true` → `channel_accepted`；`success=false` → `say_failed`；**无任何记录** → `no_receipt` | 日志是取证源，不是自动判决；10MB 轮转可能已滚走 → 判不了就留 `unknown` | 否 |
| `no_receipt` | 终态 | — | **不重发**：找不到回执 ≠ 没有送达 | 否 |
| `pending_retry` | 到期，`_retry_pending_delivery` | `pending`（新 action_id，`attempts=2`） | 仅限 propose 被拒路径 | 一次 |
| `pending_retry` | 再拒 or `attempts>=2` | `abandoned` | 防刷屏 | 否 |
| `channel_accepted` | 后续用户回复 | 由 `observe_response` 观察反馈 | 与现有注视机制一致 | — |

**关键修订**：第二轮 C 章的 `NO_RECEIPT → 不重发` 结论保留，但把「恢复扫描自动判」改为「`unknown` + 可由日志人工/后续核验」，因为 `action_system` **没有**按 action_id 查询的 API，不能假设它支持。

---

# 五、交付物汇总

## 5.1 四个问题的修订结论（一览）

| 问题 | 修订结论 |
|---|---|
| 1 G1 边界 | `record_expression` 五项副作用中只有 #1 属于纯表达事件记录；#2 激活点火、#3 注视指针、#4 buffer 视图在主动路径复用都会改变行为。G1 收缩为「结算后由窄函数写事件」，回复路径原样不动。B1/B2 两个 A/B 回放闸未过前不能声称行为不变 |
| 2 六态 | 0.85 只能当高置信重复的充分条件，不能推导"新"；激活/组合/新节点一律不算新证据；生产图 0 条 `belief_revision` 记录 → `material_change` 初期只能 `uncertain`；六态不扩第七态 |
| 3 命题身份 | 24 字锚仅检索索引，不能当身份（实测不同结论同锚）；0.85 在真实近义改写上失败（0.833<0.85）；同命题多主题靠「命题节点 cg 单条 + 关于边多条」，不新增库 |
| 4 送达恢复 | pending 不持久化；`action_history.jsonl` 无 action_id、不证明用户收到；无按 id 查询 API；新增 `unknown` 态 + 日志取证；仅 propose 被拒可安全重试；提交无回执**永不自动重发** |

## 5.2 修订后的 G1 最小实施范围

见 §1.3；一句话：`expression_feedback` 加**一个**窄函数、`record_expression` 做等价重构、`note_delivery` 锁外加**一次**调用、加三组测试；共 **2 个源码文件 + 测试**，不碰决策、不碰 buffer、不碰注视、不迁移旧数据。

## 5.3 修订后的六态判定定义

见 §2.2 表（含正例/反例与来源标注）与 §2.3 分层。

## 5.4 命题匹配测试表及预期结果

见 §3.3（T1–T5，含实测数值与误合并/漏匹配风险）。

## 5.5 送达与恢复状态转换表

见 §4.2。

## 5.6 仍然存在的未知项与实施阻塞点

| 类别 | 项 | 性质 |
|---|---|---|
| 阻塞 B1 | 新增零激活节点/边对扩散的绝对中立性 | 需独立副本 A/B 回放证明，未做 |
| 阻塞 B2 | `record_expression` 拆函数后的字段级等价 | 需 #1 失败注入测试，未做 |
| 阻塞 B3 | 事件写入半写与幂等 | 需确定性 id + 存在即返回，未实现 |
| 未知 U1 | 生产图 `belief_revision` 记录为 0 → `material_change` 无法正向验证 | 数据事实，无法靠设计解决 |
| 未知 U2 | `prop_anchor` / `topic_key` 字段当前为 0 → 第二轮 B 章示例字段需标注为待新增 | 数据事实，已纠正 |
| 未知 U3 | `logs/action.jsonl` 10MB 轮转，历史回执可能已滚走 | 取证能力上限，接受 |
| 未知 U4 | `channel_accepted` 不等于用户已读 | 语义边界，字段名已限定，不追求更强证明 |
| 延后 D1 | 旧 460 节点回填、CI/表达状态分离、活动 12h 早退、语义环落盘、v1 路径 | 第二轮已列，本轮不捆绑 |

## 5.7 是否建议进入 G1

**建议：有条件进入。** 条件是先完成 B1（18 场景 A/B 回放逐拍一致）与 B2（回复路径字段级等价 + 失败注入），两者都通过才动生产。

理由：
1. G1 的价值是独立的——先把"主动表达留痕"变成可查询事实，后续任何新颖性判定才有数据基础；不做 G1，G3 必然继续基于不可靠的 `last_shared_ts` 与空壳 hypothesis。
2. 本轮收缩后，G1 的写入点移到结算后、激活为 0、不碰注视与 buffer，行为面比第二轮方案显著变小，风险可控。
3. 但**不能无条件进入**：`record_expression` 的认知点火副作用和 buffer/shared-gaze 耦合是真实存在的，静态分析不能替代回放。若 B1/B2 任一不通过，应停在 G0，不得带着"应该没事"上线。

## 5.8 反模式与重复负担自检

| 检查项 | 本轮是否触犯 | 证据 |
|---|---|---|
| 引入新的重复状态 | 否 | 只新增 `unknown` 一个终态，用于区分「无回执」与「确认失败」；未为每种失败建新态；`channel_accepted` 是给既有 `delivered` 的语义改名，不并存两套 |
| 引入重复判断 | 否 | `uncertain` 是六态统一兜底；0.85/`is_matched` 的分工明确（充分条件 vs 候选判据 + 冲突检查），没有第二套"新不新"判断 |
| 额外维护负担 | 否（且减少） | G1 只加一个窄函数、一次调用；不做 460 节点回填、不做 `topic_aliases`、不做 `related_expression_ids` 图边化、不做 `RECOVERY_SCAN` 自动对账 |
| 用 topic_key 替代 last_shared_ts 形成新瓶颈 | 否 | 24 字锚明确降级为检索索引，身份靠全文本判据 |
| 用 last_change_ts 冒充认知变化 | 否 | §2.1 硬约束第 1 条 |
| 把所有判断塞进一个函数 | 否 | G1 不涉及决策函数；六态判定仍在 G2 才新增独立纯函数 |
| 把社交互动全当认知命题 | 否 | `reactivation` 在 Social 通道仍可由「用户当下锚」放行 |
| 把失败当成功 | 否 | `channel_accepted` / `say_failed` / `unknown` 分离；`no_receipt` 不重发 |
| 为复读让 Haru 过度沉默 | 否 | G1 完全不改表达行为 |
| 理论完整但需要大量人工规则 | 否 | 判不了就 `uncertain`，不叠加规则；日志取证是人工路径，不假设系统有查询 API |

---

**本轮完成修订，立即停止。未修改任何代码、配置、生产图谱或历史数据，未部署、未重启生产。等待 B1/B2 验证结果与用户批准后才决定是否进入 G1。**
