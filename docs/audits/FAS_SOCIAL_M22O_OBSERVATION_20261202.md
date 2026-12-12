# FAS / Haru · M2.2-O 生产社交行为观察报告

> 纯观察阶段：不修改生产代码、不重启、不改参数、不伪造对话或投递。
> 观察窗口：2026-12-02 20:29:28 → 2026-12-03 00:32:52（约 4 小时 03 分，连续无中断）。
> 核心问题：M2.2 已能生成社交候选并通过资格闸，为什么最终大多没有形成自然主动表达？

---

## 一、生产进程和版本确认

| 项 | 实测值 | 依据 |
|---|---|---|
| 生产 PID | **33144**（全程未变） | `tasklist` + `Get-CimInstance` |
| 启动时间 | 2026-12-02 20:29:28 | `CreationDate` |
| 命令行 | `E:\Miniforge.envs\Fascinator\python.exe -X utf8 app.py` | Win32_Process |
| 5000 端口 | `127.0.0.1:5000 LISTENING`（PID 33144） | `netstat -ano` |
| HTTP | 全程 `200` | `curl` 探测 |
| git HEAD | `29244f6`（+工作区 M2.2 未提交改动） | `git rev-parse` |
| M2.2 代码加载 | 5 个特征串全在：`_topic_response_state`×3、`_topic_has_new_info`×2、`social_seed_response_state`×1、`haru_asked_awaiting_reply`×3、`state_sub`×5 | 只读 grep 生产文件 |
| 其他 Agent 工作 | 约 45 个未提交文件（action_*/diffusion_engine/embedding_manager 等），**未触碰、未覆盖、未清理** | `git status --short` |

**运行前检查**：日志无敏感信息泄漏（prompt_capture 中"手机号"命中 22 次经核实均为 Unix 毫秒时间戳 `1796101437563` 类误报，非真实号码）；日志规模合理（最大 `fas_all.jsonl` 6.4 MB），观察脚本只读 grep，无生产负担。

**日志轮转处理**：`runtime.log` 于 21:05 触发轮转（`runtime.log.1` 达 10 MB），基于它的累计 `grep -c` 计数失真。本报告全部改用累积型 JSONL（`fas_all.jsonl`/`cognition.jsonl`/`llm.jsonl`/`prompt_capture.jsonl`）统计，并用独立脚本 `observe_m22o.sh` 每 10 分钟采分层快照（`observe_m22o_snapshots.txt`）。

---

## 二～三、观察起止与连续性

- **起止**：20:29:28（部署完成）→ 00:32:52（末条事件），约 4 小时 03 分。
- **连续性**：**连续无中断**。PID 33144 全程存活，内存稳定在 1.14→1.67 GB 区间，HTTP 200 全程可用。无进程重启、无 traceback。
- **观察条件**：满足"≥4 小时"。但**未覆盖真实用户交互周期**——全程 `input_received=0`、`response_sent=0`，即没有任何真实用户输入（see §11）。这是本次观察最大的客观局限。

---

## 四～五、分层统计（全程累计）

### 总览

| 层 | 指标 | 数量 |
|---|---|---|
| 候选 | `express_eval` 总评估 | **117** |
| 通道 | cognitive / social | 47 / 70 |
| 判定 | express / suppress / defer | 32 / 62 / 23 |
| 资格闸原因 | `social_context_bar_met` | **8** |
| 资格闸原因 | `statement_bar_met`（认知） | 23 |
| 资格闸原因 | `inquiry_bar_met`（认知） | 1 |
| 资格闸原因 | `duplicate_recent`（压制） | **62** |
| 资格闸原因 | `eligibility_no_evidence`（认知 defer） | 18 |
| 资格闸原因 | `below_bar`（defer） | 5 |
| LLM | `proactive_expression` 调用 | **29** |
| LLM 决策 | `no_speak` / 非 NO_SPEAK | 26 / 3 |
| 治理 | `express_gate`：veto / pass | 1 veto / 2 pass |
| **投递** | `delivery_settled` | **2** |
| 真实输入 | `input_received` / `response_sent` | **0 / 0** |

### 按候选来源分层（用户要求的分来源统计）

> 说明：日志**没有直接的"候选来源"字段**。以下按可观测代理量归类：SocialSeed 节点（`social_seed_source`）、社交通道评估（`expression_lane=social`）、认知通道（`expression_lane=cognitive`）、活动节点（`Activity_*` 的 `express_output`）。精确分来源的候选数不可完全观测（§11）。

| 来源 | 候选/评估数 | 资格通过 | LLM 调用 | NO_SPEAK | 治理拦截 | 真实投递 |
|---|---|---|---|---|---|---|
| 旧话题 SocialSeed（topic） | 1 个种子（`SocialSeed_747a4faa812c`，B/open）| 1 | 1 | 1 | 0 | 0 |
| 社交通道 CI（含话题延续/兴趣/活动混合，无细分字段） | 70 次 social 评估 | 8（`social_context_bar_met`）| 8 | 7 | 0 | **1** |
| 纯兴趣 Interest | **0 个种子 / 0 次独立候选** | 0 | 0 | 0 | 0 | 0 |
| 认知发现（cognitive statements） | 47 次 cognitive 评估 | 24（23 statement + 1 inquiry）| 20 | 17 | 1 veto | **2** |
| 近期活动（Activity_*） | ≥1（`Activity_digestion_...` 22:11 express_output）| 0 | 1 | 1 | 0 | 0 |
| 即时交互（input_received） | **0**（无真实输入） | — | — | — | — | — |

**归纳**：2 条真实投递中，1 条来自社交通道（22:02）、1 条来自认知通道（00:07）；**社交通道 8 次过闸、8 次进 LLM、7 次 NO_SPEAK + 1 次投递**。

---

## 六、代表性样本的完整数据链

### 样本 A：SocialSeed 社交种子（过闸 → NO_SPEAK）

| 时间 | 事件 | 数据 |
|---|---|---|
| 20:30:02 | `node_added` | `SocialSeed_747a4faa812c`，source=topic，text=`你最近又看到什么消息吗`，response_state=B/state_sub=open，why=`age_33h+open_open` |
| 20:30:03 | `express_eval` | lane=social，verdict=express，reason=`social_context_bar_met`，score=0.785 |
| 20:30:04 | prompt | 社交段 L47"最近聊到的：你最近又看到什么消息吗；我已经不玩杀戮尖塔了…"，L48"一直惦记的…"，归属标注正确（"对方早先说过、不是你的经历"） |
| 20:30:14 | `llm_call_finished` | purpose=proactive_expression，resp_chars=8（=NO_SPEAK），4546 tokens |
| 20:30:14 | `express_output` | `no_speak` |

**链条结论**：候选真实、有 M2.2 状态标注、通过资格闸、prompt 归属正确；LLM 主动选择 NO_SPEAK。

### 样本 B：认知候选被治理拦截（过闸 → LLM → veto）

| 时间 | 事件 | 数据 |
|---|---|---|
| 21:03:22 | `express_eval` | `CI_216601766`，lane=cognitive，statement_bar_met，score=0.858 |
| 21:03:25 | `llm_call_finished` | resp_chars=16（**非 NO_SPEAK**，输出了内容） |
| 21:03:27 | `express_gate` | `audit_ran` verdict=veto，kinds=factual，n_claims=1 |
| 21:03:27 | `express_gate` | `audit_veto` |
| 21:03:31–46 | `express_eval` ×3 | 同一 CI 再次 express，随后 below_bar defer |

**链条结论**：治理机制真实拦截了一次事实性表达，符合边界（不降低认知证据要求）。

### 样本 C：社交通道 CI 过闸但无新空间（过闸 → NO_SPEAK）

| 时间 | 事件 | 数据 |
|---|---|---|
| 21:43:36 | `express_eval` | `CI_219016165`，social_context_bar_met，score=0.958 |
| 21:43:37 | prompt | L47"最近聊到的：你最近又看到什么消息吗"（与 20:30 逐字相同） |
| 21:43:38 | `express_output` | no_speak |
| 图边 | `CI_219016165 -> ActionIntent_Suggest_1796095686/1796097868/...` | 连向**旧建议节点**与重复立场假设，无 12-01 之后的新材料 |

**链条结论**：候选有资格但内容=翻旧账，无新交流锚点 → NO_SPEAK 可解释为"候选缺少交流价值"。

### 样本 D：真实投递（22:02:03，源自社交候选过闸）

| 时间 | 事件 | 数据 |
|---|---|---|
| 22:01:56 | `node_added` | `CI_220116599`，连向 `目标:延续话题`、`用户`、`ActionIntent_Suggest_*` |
| 22:01:56 | `express_eval` | social_context_bar_met，score=0.958 |
| 22:01:59 | `llm_call_finished` | resp_chars=18（非 NO_SPEAK） |
| 22:02:00 | `express_gate` | `audit_ran` verdict=**pass** |
| 22:02:02 | `action_proposed` | 动作候选 communicate |
| 22:02:03 | `delivery_settled` | **delivered: 你之前说在克拉玛依上学，感觉挺无聊的** |
| 22:02:03 | `action_settled` | communicate 成功 |

**质量评价**：归属正确（"你之前说"），无瞎编；但内容是**对 12-01 旧话题的复述式提起**，无新问题、无新信息、无具体切入点——属于**低交流价值的真实投递**，接近机械重述旧信息。

### 样本 E：第二条真实投递（00:07:15，认知通道）

| 时间 | 事件 | 数据 |
|---|---|---|
| 00:07:09 | `express_eval` | `CI_227628674`，lane=cognitive，statement_bar_met |
| 00:07:12 | `llm_call_finished` | resp_chars=29（非 NO_SPEAK） |
| 00:07:13 | `express_gate` | `audit_ran` verdict=pass |
| 00:07:15 | `delivery_settled` | **delivered: 刚在整理白天记下的东西，脑子里忽然蹦出个词——"元认知"。** |
| 00:09:21 | `express_eval` | `CI_227639009`（社交）social_context_bar_met → 00:09:23 no_speak |

**质量评价**：认知通道投递，来自当天的 `intake`/整理经历活动，有真实近期活动支撑；但"元认知"在 20:03 已主动说过一次，属**半重复**（换了场景措辞）。社交通道同期仍 NO_SPEAK。

---

## 七、已回应话题的重复情况

- **M2.2 去重生效**：真实 prompt 中"我在克拉玛依上学"从部署前的 4 次降到部署后的对话原文 2 次（L29"用户说"+L30"我回答过"，真实历史应保留）；社交语境段两处重复注入已消除。
- **旧话题仍被持续注入社交段**：`你最近又看到什么消息吗`、`我已经不玩杀戮尖塔了`、`Self/用户关系/杀戮尖塔` 在多次 prompt 社交段反复出现（11 条捕获中社交段仅 2 条带内容且高度重合）。M2.2 解决了"同一话题的四次重复"，但没解决"同一批旧话题跨轮次反复占据社交段"。
- **22:02 的投递正是对这个旧话题的重述**——说明"已回应(C 状态)"的压制主要作用在 SocialSeed 物化层（旧克拉玛依种子 discarded），但认知/社交 CI 仍能从同一话题的材料里生成低价值表达。
- **duplicate_recent 大量触发**：62 次，其中 22 次集中在同一个 `CI_214602752`（每 2 分钟评估一次、score 0.958、恒定被压制）——一个"僵而不死"的候选反复进入评估又被挡，是治理层重复劳动，不是重复投递。

---

## 八、兴趣独立候选的实际情况

**结论：0 个兴趣种子，兴趣候选从未独立物化。**

- 图中满足条件的兴趣节点充足：96 个 interest 节点，其中 **46 个** `level≥0.4` 且有真实邻接边（如 `游戏`1.00、`杀戮尖塔`1.00、`特斯拉`0.75 等）。
- 但部署后全程只创建 1 个 SocialSeed（`source=topic`）；图中 2 个种子全是 topic，0 个 interest。
- **根因（只读代码定位）**：`_social_seed_candidates()` 中话题 pick 优先于兴趣——`for d in topic_details: if score≥0.4: pick=topic; break`，只有 `pick is None` 才进入兴趣分支。只要存在高分旧话题，兴趣永远拿不到物化机会。**话题对兴趣形成了结构性节流压制**。
- 这与 M2.1 的设计意图（"兴趣独立候选"）不符，但 M2.2-O 是观察阶段，未修改。

---

## 九、NO_SPEAK 的可证实原因分布

全程 29 次 proactive LLM 调用：26 次 `resp_chars=8`（NO_SPEAK），3 次非 NO_SPEAK（16→veto、18→投递、29→投递）。

**严格的归因纪律**：日志 `llm.jsonl` 只记录 `resp_chars`/`finish_reason` 等元数据，**不记录 NO_SPEAK 的内部原因字段或响应正文**；不能从最终文本反推模型推理。以下仅按可观测证据分类：

| 可证实原因 | 证据 | 覆盖的 NO_SPEAK |
|---|---|---|
| 候选本身缺少交流价值 | 社交段 prompt 反复是同一批旧话题；两次过闸的"最近聊到的"逐字相同；新 CI 连向旧 `ActionIntent_Suggest_*`，无新输入 | 7 次 social 过闸后的 NO_SPEAK（**有较强证据**） |
| 候选重复或已回应过 | `duplicate_recent` 62 次（评审前即被挡，未进 LLM）；`_topic_response_state` 已把旧话题判 C | 这是**资格闸层**拦截，不属于 LLM NO_SPEAK |
| 表达决策选择沉默 | 无内部原因字段，只能确认"LLM 返回 NO_SPEAK"这一决策事实 | 其余 cognitive NO_SPEAK（**原因不可确定**） |
| 治理机制拦截 | 1 次 `audit_veto`（21:03 factual） | 不属于 NO_SPEAK（该次 resp_chars=16，输出了内容） |
| 候选有价值但缺切入点 | 无法从现有字段证明或证伪 | **原因不可确定** |

**关键区分**：62 次 `duplicate_recent` 是**资格闸层**的拦截（根本没进 LLM），不能算作 LLM NO_SPEAK；LLM 层的 26 次 NO_SPEAK 中，7 次社交通道的有"候选缺新空间"证据，其余多数**原因不可观测**。

---

## 十、真实主动投递的数量和质量

| # | 时间 | 通道 | 内容 | 质量 |
|---|---|---|---|---|
| 1 | 22:02:03 | 社交（social_context_bar_met → audit pass） | "你之前说在克拉玛依上学，感觉挺无聊的" | **低**：旧话题复述，无新问题/新信息；归属正确、无瞎编 |
| 2 | 00:07:15 | 认知（statement_bar_met → audit pass） | "刚在整理白天记下的东西，脑子里忽然蹦出个词——'元认知'。" | **中低**：有当天活动支撑，但"元认知"20:03 已说过，属半重复 |

- **数量**：4 小时内 2 条真实投递（约 2 小时/条）。
- **质量**：均为**复述/半重复型**，没有一条提供具体的新交流价值（新事实、新问题、新切入点）。第 1 条是社交通道的唯一投递，恰恰是 M2.2 想解决的"旧话题重述"类型——机制允许了它。
- **无机械复读**：没有同一句话连续重复；无瞎编（审计 pass，归属正确）。

---

## 十一、当前无法观测的关键字段

1. **LLM NO_SPEAK 的内部原因**：无字段，不能归因到"觉得无价值/无切入点/时机不对"。
2. **候选精确来源**：无 `candidate_source` 字段，旧话题/兴趣/活动在 social CI 层混在一起，只能靠图边和 prompt 文本间接推断。
3. **兴趣候选为何未物化**：只能从代码逻辑（话题优先）+ 结果（0 种子）推断，无运行时日志直接记录"兴趣被跳过"。
4. **真实用户交互周期**：全程 `input_received=0`，无法观察"用户继续交流后旧话题重新激活"——**该观察问题本次无数据**。
5. **delivery 的实际可见性**：`delivery_settled` 证明系统认为已投递，但无用户侧回执确认。

---

## 十二～十三、重点观察问题的直接回答

| 问题 | 回答 |
|---|---|
| 1. 已回应话题仍被错误重复选中？ | **部分**：SocialSeed 层已压制（旧克拉玛依种子 discarded），但社交段反复注入同一批旧话题，22:02 投递即旧话题重述 |
| 2. 用户继续交流后旧话题重激活？ | **无数据**（全程 0 用户输入） |
| 3. 纯兴趣候选独立产生？ | **否**（0 兴趣种子） |
| 4. 兴趣被话题节流压制？ | **是**（话题 pick 优先，结构性压制） |
| 5. 有资格候选为何 NO_SPEAK？ | 社交 7 次 NO_SPEAK 中有"无新空间"证据；其余原因不可观测 |
| 6. 不同来源沉默模式差异？ | 社交通道 8 次过闸中 7 次 NO_SPEAK、1 次投递（87.5% 沉默）；认知通道 24 次过闸中 1 次投递、1 次 veto、其余沉默——**两者沉默率都高，社交过闸绝对数少** |
| 7. 有真实主动投递？ | **有，2 条**（22:02 社交、00:07 认知） |
| 8. 投递质量？ | 低/中低，均为复述或半重复，无具体新交流价值 |

---

## 十四、是否进入 M2.3 与唯一首要问题

**建议进入 M2.3。**

**唯一首要问题：社交通道缺少"新交流空间"的实质内容供给。**

证据链闭合：46 个合格兴趣节点 + 充足旧话题 → 但社交段反复是同一批旧话 → 8 次过闸 7 次 NO_SPEAK、唯一投递还是旧话题复述。M2.2 解决了"状态识别"和"重复注入"，但**没有解决"拿什么新东西去交流"**——候选池里翻来覆去是旧话题和旧 `ActionIntent_Suggest_*`，没有把当天真实发生的活动（digestion/browse 记录里有）转化为有具体交流价值的社交切入点。

不建议同时处理兴趣节流（问题 4）——它是次要问题，且优先级低于"社交候选内容质量"。

---

## 最终结论（四个明确回答）

- **M2.2 是否稳定运行？** ✅ **是**。PID 33144 全程存活、HTTP 200、无异常，M2.2 代码真实加载并在真实数据上工作（状态标注入图、去重生效、旧种子 discarded）。

- **真实社交候选是否持续产生？** ⚠️ **部分**。社交通道持续评估（70 次）并 8 次通过资格闸，但增量主要是 `duplicate_recent`（62 次）的重复候选；**纯兴趣候选 0 个**；真正有新空间的候选很少。

- **Haru 是否已经有真实主动社交行为证据？** ⚠️ **有，但弱**。4 小时内 2 条真实投递，其中 1 条来自社交通道（22:02）——但内容是旧话题复述、低交流价值。这是"真实投递"的证据，不是"自然高质量社交"的证据。

- **当前最主要的瓶颈究竟在哪里？** **候选内容层**：社交候选反复取自同一批旧话题和旧建议节点，缺少把真实近期活动转化为"有具体交流价值的新切入点"的机制。资格闸和 LLM 都在正常工作——不是闸门太严，也不是模型被冤枉，是**送进 LLM 的材料没有新东西可说**。

> 本报告是观察结果，不是开发成果。所有数字来自真实生产日志，观察脚本与快照保存在 `data/backups/social_m22_20261202/`。
