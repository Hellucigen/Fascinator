# FAS / Haru · Social Expression M2.3：近期真实活动与自然社交切入点

> **本轮范围（用户确认）**：先做审计 + 实现 + 独立副本测试；**部署待定，本轮不部署、不观察 4 小时**。
> 生产进程已于 2026-12-03 00:52:13 外部停止（非我方操作），本轮**未重启**，保持停止状态。
> 核心问题：Haru 能否从近期真实活动/认知过程中找到值得自然分享的具体内容，而非反复回捞旧话题？

---

## 一、活动材料的现有来源与真实含义（审计结论）

审计基于生产代码 + 落盘数据（`runtime_graph.json`/`activities_state.json`/`chat_log.json`），全程只读。

| 类别 | 产生点 | 真实字段 | 含义 |
|---|---|---|---|
| A 类体验节点 `Activity_<kind>_<subj>_<毫秒戳>` | `activities.py:1757-1803 _note_experience()` | `type=activity_experience`、`kind`、`text`（具体标题/摘要）、`concept`、`urls`、`source=activities`、`trust=observed`；**时间只在 id 尾 13 位毫秒戳**（1306/1321 个节点无 born_ts/created） | 真实观察：读/逛/看到的东西，有具体内容和来源锚 |
| B 类 digestion CI `Activity_digestion_<hash>` | `digestion.py:156-195/280-298` | `type=communication_intention`、`digestion_type`、`source_act`、`increment_note`、`epistemic=inference` | 内部处理推断（如"知识缺口问题"），非现实经历 |
| activities_state.json 活动行 | `_activity_state_lines()`（cc:3461-3500）读 browse/intake 等 6h 窗 | 文本模板"`- %m-%d %H:%M 我做 %s：%s`" | "我刚才看了 X"的落盘凭据；**是内部活动事实行，非社交候选** |

**六个前置问题的答案**：

1. **有哪些真实近期活动？** 生产停于 00:52，当前 15:xx，最近记录 digestion 00:51、intake 00:30、research 00:45、browse 最新 15h 前。`_activity_state_lines()` 因 6h 窗当前返回 `[]`；图中 1321 个体验节点近 6h 为 0。**材料因生产停止而枯竭，非机制缺失**。
2. **内部处理 vs 值得交流**：digest/intake/sediment/图谱脉冲/节点增长=内部处理，不应外说；browse 深读标题+摘要（如"AI 撬动量子计算"）=有真实来源的具体内容。
3. **活动节点能否提供新切入点？** A 类能（有 text/urls/concept/source=activities/trust=observed）；B 类 digestion CI 的 note 多为空泛标签，多数不能。
4. **为什么没进社交候选？** **结构性断点**：`_social_context()` 算出 `activities` 只喂 prompt；`_social_seed_candidates()` 只读 topic_details/interests，从不读 `sc["activities"]`（cc:1415-1508 全段无 activities）。A 类 type=activity_experience 不进候选池；B 类 digestion CI 走 `_active_cis()` 但 reply_goal=information_seeking 不满足 `_social_lane()`。
5. **来源不混淆**：现有字段够用——`source=activities`+`trust=observed`（观察）、`source_act`+`epistemic=inference`（内部推断）、`source=user_report`（用户）；prompt 已有"用户说的/我做的"归属纪律 + `leak_scan` 模块名表（`_LEAK_MODULES` cc:71-80）。
6. **跨通道重复？** **共享**。 `_is_duplicate_recent()`（cc:2751）、`_stamp_shared()`（写 basis 节点）：`_spoken_ledger()`（cc:4047）均无 lane 参数；社交通道仅豁免命题级 `no_new_proposition`，`duplicate_recent` 照压。M2.2-O 的「元认知」两次投递是 basis 不同导致。

---

## 二～三、本阶段修改的代码与逻辑

**只改 `FAS-Cognitive/continuous_cognition.py`**（备份 `data/backups/social_m23_20261203/continuous_cognition.py.bak`，改动约 250 行，含注释）。**未改模型/Token/NO_SPEAK/频率/冷却/兴趣系统/图谱结构/认知证据闸**。

### 1. 新增 `_activity_seed_candidates()`——交流价值判定为核心
只认 A 类体验节点，且逐条满足：
- `type=activity_experience` + `trust=observed`（真实观察，排除内部 CI）；
- `kind` 不在内部名单（`activity_digest`/`activity_intake`/`activity_review`/`self_read`/`research_stalled`/`research_abandoned`）——普通脉冲/重复整理不成候选；
- `text` ≥16 字且含"刚刚/读到/看到/注意到"等具体措辞；有 `urls` 或 `concept` 来源锚（无锚的空泛内部腔不成候选）；
- 时间从 id 尾毫秒戳解析（`Activity_<kind>_<subj>_<13位>`）——**这是让真实节点可用的关键修复**：最初只读 born_ts 导致真实数据 30 天窗 0 候选；
- 近表达去重（见 §5）。
物化为 `SocialSeed_*`，`social_seed_source="activity"`，`basis` 指向真实体验节点，`social_seed_why=activity_<kind>`，附 `social_seed_basis_id`/`social_seed_urls`。**质量排序**：有 urls 的深读优先于仅标题。

### 2. 活动独立配额，不挤占兴趣
`_social_seed_candidates()` 里 topic/interest 存活种子与 activity **分开计数**：topic/interest 种子存活只挡自己路径；topic/interest 无 pick 时才走活动，用独立 `social_activity_seed_gap_s`（默认 6h）节流。活动来源和兴趣来源有明确区分（`social_seed_source` 字段），不强合并。

### 3. prompt 活动溯源标注
`build_proactive_user` 社交段为活动来源单独标注："你先前读到的一个材料里提到的（是处理材料时想到的，不是你亲身经历、也不是对方说的）：X"——如实体现内部处理性质，不伪造现实体验。

### 4. 旧话题降权（最小）
M2.2 已做同 prompt 跨段去重；本轮把 C（已回应无新空间）/D（结束/叫停）话题在"最近聊到的"段**排序后置而非删除**——保留 M1/M2.2 语义与判定材料，同时让前几位优先展示有交流空间的话题。不永久封禁、不包装旧事实为新发现。

### 5. 跨通道重复表达（复用现有，不建新系统）
活动种子去重只取 **Haru 自己说出口的**（`chat_log.system_response` + 图中 expressed CI 的 `expressed_text`），**不混入用户话**——用户提过的旧话题恰是活动的"新切入点"，不能被误判成已表达。判据：规范化整句/锚相等 + 公共连续 6 字子串（防"AI撬动量子计算"换词绕过，即「元认知」两次投递的教训）。**未改认知通道证据闸，未把社交状态套用到认知候选**。

---

## 四～六、活动候选质量判断与溯源

| 维度 | 做法 |
|---|---|
| 真实来源 | 只取图中真实 `Activity_*` 体验节点；basis=该节点 id；urls 保留 |
| 具体内容 | text ≥16 字 + 具体措辞 + urls/concept 锚，排除"完成一次 digestion"式内部腔 |
| 交流切入点 | 有 urls 深读优先；与新近 Haru 表达做子串去重 |
| 不重复 | 6 字公共子串判据（跨位置），新进展（无重合）放行 |
| 归属 | prompt 明示"处理材料时想到，非现实经历、非对方说的" |

`duplicate_recent` 僵化候选（M2.2-O 中 22 次同一 CI）本轮**未动**——审计显示它是治理层重复劳动（资格闸挡住、未进 LLM），不影响候选质量，按"只修复能明确证明影响质量的部分"边界保留。

---

## 七、独立副本测试结果

`tests/test_social_m23_20261203.py`：**15/15 ALL PASS**（真 `ContinuousCognition` + 真 `KnowledgeGraph` + 生产方法本体，合成节点/chat_log，不加载生产图、不写生产记忆）。

| # | 场景 | 结果 |
|---|---|---|
| 1 | 具体新活动→形成种子 | PASS |
| 2 | 内部 digest 脉冲不成候选 | PASS |
| 3 | 无来源锚的空泛整理不成候选 | PASS |
| 4 | prompt 归属正确 | PASS |
| 5 | 内部 self_read 被拒 | PASS |
| 6 | 活动与旧话题真实关联可切入 | PASS |
| 7 | 无切入点保持沉默 | PASS |
| 8 | 换词内容被去重 | PASS |
| 9 | 新进展解除去重 | PASS |
| 10 | 跨通道 spoken 去重 | PASS |
| 11 | M2.2 话题状态不退化 | PASS |
| 12 | 兴趣候选不受损 | PASS |
| 13 | 认知证据闸不变 | PASS |
| 14 | user_input/system_response 归属正确 | PASS |
| 15 | typing 挂起与治理不受影响 | PASS |

**全量回归**：M1（15/15）、M2.1（12/12）、M2.2（15/15）、P512 全过。过程中 M1 场景3 曾因 C/D 话题被删除而退化，改"排序后置"后恢复。

**真实数据只读验证**（独立图加载 1321 个生产体验节点，不写生产）：24h 窗 0 个种子（生产停止 14h，符合预期）；30d 窗 1 个 `activity_track` 种子（text="游戏"，anchor 偏泛化——说明机制在真实数据上工作，但质量门槛仍可优化）。

---

## 八～九、生产部署与观察（**本轮未执行**）

按你的选择"先做实现+测试，部署待定"：

- **未部署、未重启生产**。生产 PID 33144 已于 2026-12-03 00:52:13 外部停止，当前无 python 进程、无 5000 监听；保持该状态。
- **未做 4 小时观察**。无 PID/版本/启动时间可报告（沿用上一阶段 HEAD `29244f6` + 工作区未提交改动）。
- 工作区未提交文件 346 个（其他 agent 大量改动），部署时需逐一确认、备份实际修改文件、不覆盖无关工作。

因此：**"活动候选形成 → 资格通过 → 进入 LLM → LLM 表达 → 治理 → 投递"的生产分层数据本轮全部为空（未观测）**。独立副本测试 ≠ 生产行为。

---

## 十、最终交付报告与四个回答

1. **活动材料来源与含义**：见 §1（A 类真实观察 / B 类内部推断 / state 活动行）。
2. **之前无法转化原因**：结构性断点——`activities` 只喂 prompt 不进候选层（§1.4）。
3. **本轮修改**：`continuous_cognition.py` 新增活动交流价值判定 + 独立配额 + prompt 溯源 + C/D 排序后置 + Haru-only 去重（§2）。
4. **质量判断/溯源/跨通道/旧话题**：见 §4-5；跨通道复用现有 ledger，旧话题排序后置不删除。
5. **测试**：15/15 PASS + 全量回归 PASS（§7）。
6. **生产数据**：未部署未观察（§8），如实为空。
7. **未解决问题**：① 30d 窗真实种子仅 1 个且 anchor 泛化（"游戏"），交流价值仍偏低；② 生产停止导致材料枯竭，需恢复运行才有近期活动；③ 兴趣候选 0 个（M2.2-O 遗留，本阶段按边界未重做）；④ `duplicate_recent` 僵化候选未动（不影响候选质量）。

### 四个最终回答

- **近期真实活动是否能独立形成社交候选？** ✅ **机制上能**（独立副本 15 场景 + 真实数据 30d 窗 1 个种子证实），但**生产未验证**。
- **这些候选是否比单纯回捞旧话题更有交流价值？** ⚠️ **设计上追求更高**（真实来源锚 + 具体内容 + 新切入点判据），但真实数据样本太少（1 个且 anchor 泛化），**尚无充分证据断定更优**。
- **是否出现真实、自然、有具体内容的主动社交？** ❌ **本轮无**——未部署、未观察，无生产投递数据。
- **当前是否值得进入下一阶段？** ⚠️ **暂不**。建议先恢复生产运行并部署 M2.3，观察 4 小时真实活动候选与投递质量；在拿到真实样本前，不进入新阶段。

> 本轮是"实现 + 独立测试"交付，不是生产成果。审计脚本/测试/备份保存在 `data/backups/social_m23_20261203/` 与 `tests/test_social_m23_20261203.py`。
