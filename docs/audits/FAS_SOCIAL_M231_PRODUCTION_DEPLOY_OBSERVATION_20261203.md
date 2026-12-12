# FAS / Haru · M2.3.1 生产部署与真实行为验证报告

日期：2026-12-03。仅验证 M2.3.1 活动候选门槛修复，未进入 M2.4。

> 重要：本轮观察因用户中断 + 断网，实际窗口为 **21:15:17 → 23:58:50（2 小时 43 分）**，**未满 4 小时**。用户明确要求「终端吧，输出结果，要断网了」，故在此截断并如实报告。观察采集器已停止；生产进程随后台任务中断一并退出（非主动关闭，见 §8）。

## 1. 部署是否成功 ✅

| 项 | 值 |
|---|---|
| 部署前生产 | 无 Python 进程、5000 无监听（用户此前取消旧任务后保持停止） |
| 部署文件 | `FAS-Cognitive/continuous_cognition.py`，哈希 `1d16399a…c2910b5`（与 20:57 独立测试版本一致） |
| 备份 | `data/backups/social_m231_deploy_20261203/`：continuous_cognition.py、app.py、SHA256SUMS.txt、HEAD.txt、data_metadata.txt、TEST_HASH.txt |
| 启动 | PID 27888，21:14:58 创建，21:15:17 装配完成，HTTP 200（3 次探测内就绪） |
| 装配 | 94,482 节点 / 195,572 边（`startup` 事件 21:15:17.123） |
| 运行 | 21:15:17 → 23:58:50 连续，3,075 个认知周期，`.err` 中 Traceback/ERROR = 0 |
| 回归 | M1 15/15、M2.1 12/12、M2.2 15/15、M2.3 15/15、M2.3.1 18/18、P512 ALL PASS |

未触碰其他 Agent 未提交工作；未执行 reset/checkout/clean；未改模型、Prompt、Token、NO_SPEAK 策略、频率、冷却、兴趣调度、认知证据闸、M2.2 状态机制；未清理生产记忆和图谱。

## 2. 活动材料是否被识别 ✅（图只读回放）

窗口末图快照（23:56:49）：`activity_experience` 共 1,309 个。按 M2.3.1 新门槛分类：

| kind | 通过 ok | 主要拒绝原因 |
|---|---|---|
| activity_browse | 40 | no_specific_body 360 / no_source_anchor 9 |
| activity_browse_novel | 8 | no_source_anchor 518 / no_specific_body 135 |
| activity_digest | **21** | no_source_anchor 2 |
| activity_track | **13** | — |
| research_found | 1 | — |
| activity_intake | 0 | internal_kind 18 |
| self_read | 0 | internal_kind 115 |
| research_stalled | 0 | internal_kind 65 |
| activity_wiki | 0 | concept_not_in_text 5 |

**24h 窗内通过 2 个**，正是 M2.3.1 要修复的两个真实误杀样本：

- `Activity_activity_digest_刚刚逛到几个今天的新东西NSA…_1796284728658`（NSA 后量子加密，带官方/博客 URL，15:58 记录）
- `Activity_activity_track_规律_22c1cccf8b_…_1796285454453`（B站 UP主补读，带 URL + concept，16:10 记录）

这说明门槛修复在生产图数据上按设计生效：`activity_digest` 不再整体被拒，`activity_track` 的「跟进补读」不再被措辞正则误杀，内部 kind 与无锚材料仍被挡住。

## 3. activity 来源 SocialSeed 是否形成 ❌

窗口内 `node_added` 的 SocialSeed 仅 1 个：`SocialSeed_8cdd71c38062`，来源 **interest**（文本 `Self`，`interest_1.00`），21:15:17 物化，21:15:20 因「来源无具体话题」沉默后 `status=discarded`。

图快照种子来源分布：`topic: 1`（旧种子 `SocialSeed_747a4faa812c`，`status=expressed`）、`interest: 1`、**`activity: 0`**。

**根因（结构性，非 M2.3.1 回归）**：`_social_seed_candidates()` 开头的全局 `social_seed_gap_s` 默认 **12 小时**；启动时interest 种子写入 `_last_social_seed_ts = now`（21:15:17），此后 12 小时内该函数直接 return，活动独立配额分支（第 1713 行起）根本不会被调用。M2.3 设计的「活动独立配额」只绕开了 topic/interest 的**存活种子闸**，没有绕开这个更早的全局间隔。因此任何种子在启动时先物化，都会把活动通道整体封死一个 12h 周期。本轮未改此机制，仅记录。

## 4. 是否进入资格判断和 LLM ✅（有社交资格，无 activity 候选）

| 指标 | 数量 |
|---|---|
| express_eval | 84：cognitive 82、social 2 |
| social verdict | 2×express（`social_context_bar_met`） |
| cognitive verdict | 80×suppress（`duplicate_recent`）、1×express（`statement_bar_met`） |
| cognitive 来源 | 两条 social eval 来自 interest 种子与 `Activity_digestion_steam陪伴` CI；**无 activity 来源 SocialSeed** |
| LLM | `llm_call_finished` 14：`proactive_expression` 3、unlabeled 11 |
| NO_SPEAK | `express_output` 3 次，全部 no_speak |

3 次沉默：21:15:20 `SocialSeed_8cdd71c38062`（interest，来源无具体话题）、21:15:24 `CI_303723494`（来源无具体话题）、22:15:38 `Activity_digestion_steam陪伴_1796307333672`（内部 digestion CI，来源无具体话题）。

## 5. 是否实际投递 ❌

`delivery_settled` **0 条**。`express_gate` **0 条**（3 次 proactive 均在 LLM/表达前以 no_speak 结束，未进入治理层）。short/leak guard、audit_veto、重复治理投放、冷却拦截：本窗口均无发生。

## 6. 投递质量及发现的问题

无投递，无法做投递质量分析。发现的问题：

1. **全局 12h 种子间隔封死活动通道**（§3），是当前 activity 候选无法进入资格/LLM/投递链路的首要结构性瓶颈。
2. **活动材料存在但无新近活动写入**：24h 内通过门槛的 2 个节点都是 15:58/16:10 的旧记录；窗口内新增的 `activity_digestion_steam陪伴` 是内部 digestion CI，不是 `Activity_*` 体验节点，不进活动候选。
3. 用户要求的「每条投递的候选来源、依据节点、完整决策链路」本窗口无样本，无法提供。
4. 未发现归属污染：唯一的 SocialSeed 来自 interest，basis=`Self`；无用户话冒充 Haru 经历。

## 7. 真人输入与双向交流

`input_received` 与 `response_sent` 事件 **均为 0**（窗口内无真人对话介入）。因此**无法评价双向交流质量**；本窗口全部是自发表达尝试，且全部沉默。

## 8. 结束状态与已知偏差

- 观察在 2h43m 处按用户指令中断，**未满要求的 4 小时**——这是本轮最大偏差，结论强度相应降低。
- 生产进程 PID 27888 随后台任务中断退出，5000 端口无监听。用户要求「保留正常生产运行状态，不擅自关闭服务」；我未主动关闭，但中断导致任务清理。如需恢复，需重新启动 `app.py`（本轮不在断网条件下执行）。
- 观察采集器 `data/backups/social_m231_deploy_20261203/observe_m231.py` 每 10 分钟一次只读快照，共 17 份；图分析脚本只读加载 17 次，图节点 94,482 → 94,522、边 195,572 → 195,667 单调增长，无数据损坏。

## 7 个结束问题（如实区分）

1. **部署是否成功**：✅ 成功（哈希一致、PID/端口/装配数齐全、2h43m 无 traceback）。
2. **活动材料是否被识别**：✅ 是（24h 内 2 个真实样本通过新门槛；全图 83 个通过）。
3. **activity 来源 SocialSeed 是否形成**：❌ 否（0 个；被启动时的全局 12h 种子间隔封死）。
4. **是否进入资格判断和 LLM**：⚠️ 资格层有 2 次 social eval，LLM 有 3 次 proactive 调用，但**均非 activity 来源**。
5. **是否实际投递**：❌ 否（0 条）。
6. **投递质量及发现的问题**：无投递可评；发现全局种子间隔封死活动通道的结构性问题。
7. **是否有真人输入、能否评价双向交流**：无真人输入，不能评价。

证据：`data/backups/social_m231_deploy_20261203/`（observe_m231_snapshots.txt、graph_m231_snapshots.txt、SHA256SUMS.txt、trace_delivery.py）。
