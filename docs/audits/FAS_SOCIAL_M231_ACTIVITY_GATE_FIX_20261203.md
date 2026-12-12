# FAS / Haru · Social Expression M2.3.1：活动候选门槛定向修复报告

> 本轮范围：**审计 → 最小实现 → 独立副本测试**。不部署、不重启生产、不长期观察、不启动 M2.4。
> 生产状态：上一轮部署的后台任务已由用户取消，当前无 `python app.py` 进程、5000 无监听；本轮未重启。

---

## 一、真实证据复核（只读生产图，未写数据）

| 样本 | 真实字段 | 是外部材料还是内部处理 | M2.3 原判定 |
|---|---|---|---|
| `Activity_activity_digest_刚刚逛到几个今天的新东西NSAa_1796284728658` | `type=activity_experience`、`kind=activity_digest`、`trust=observed`、`source=activities`；text 含「NSA advises immediate transition to post-qua」「What to Make of the NSA Advisory」等标题+摘要；`urls` 3 条（nsa.gov / filippo.io / wireguard 邮件列表）与文本主题一致；`concept=""` | **真实外部浏览材料**。`projects.py` 把外部 feed 的标题/摘要和 links 写成 `activity_digest`，并非内部消化记录 | `internal_kind` 误杀 |
| `Activity_activity_track_规律_22c1cccf8b_1796285454453` | `kind=activity_track`、`trust=observed`、`source=activities`；text「跟进补读：「规律_22c1cccf8b」UP主初冬の暮雨，播放132978、点赞8414、评论1140条」；`concept=规律_22c1cccf8b` 与引号主题一致；`urls` 为对应 bilibili 视频 | **真实外部补读材料** | `no_specific_wording` 误杀（「跟进补读」不在固定正则里） |
| `Activity_activity_intake_整理了这阵子的经历…`（4 个） | `kind=activity_intake`、`source=activities`、`trust=observed`；text 为「认出 N 个…新学 M 个…」计数模板；无 urls、无可用 concept | **纯内部处理结果** | `internal_kind` 正确拒绝 |
| `Activity_activity_digest_假设：用户与害怕…` 等 | `kind=activity_digest`、有标题与来源计数，`urls` 常为空但 `concept` 命中主题 | 真实查询到的词条材料；交流价值偏低，但不是内部腔 | 原规则整体拒绝（过宽） |
| `activity_browse` / `activity_browse_novel` | 多数有「看到「标题」——上面说：…」结构，`concept` 常为高激活语义节点；部分只有标题或「没留下正文摘要」 | 混合：具体标题+摘要为真材料；空摘要/纯统计为低价值 | 原规则靠固定词+锚过滤，语义不精确 |
| `self_read` / `research_stalled` / `research_found` | `self_read`=读本地文档；`research_stalled`=「换几种查法都没弄明白」；`research_found`=真实词条查询 | 前两类内部，后者外部但价值有限 | 原规则部分靠 kind、部分靠正则 |

**字段缺口（据实报告）**：图中没有 `material_type` / `source_kind` 之类显式字段区分「外部材料」与「内部处理」；`activity_digest` 同时承载两者。本轮不猜语义，改用**确定性文本结构**判定，并在报告中列明残余风险。

---

## 二、两个问题的代码根因

1. **`activity_digest` 整体排除**：`continuous_cognition.py:1405-1408` 的 `_ACTIVITY_INTERNAL_KINDS` 把 `activity_digest` 放进内部名单，任何该 kind 节点在内容检查前直接 `continue`。但生产里的 `activity_digest` 由 `projects.py:306` 从外部 feed 写入真实标题、摘要和 urls（见 §1）。
2. **`no_specific_wording` 固定措辞正则**：`_ACTIVITY_NOTE_RE = 刚刚|看到|逛到|读(?:了|到)|发现|…`，`text` 必须命中它才进入判定。`activity_track` 的真实文本以「跟进补读：」开头，没有这些词，即使有明确主题、UP主、播放数据和视频 URL 也被拒。另有 `len(text)<16` 与「有 urls 或 concept 即通过」的粗糙锚点判据。

附带边界缺口：原代码未检查 `source` 字段，`user_report` 来源若伪装成 `Activity_*` 也可能进入活动通道。

---

## 三、最小实现

只改 `FAS-Cognitive/continuous_cognition.py`（备份 `data/backups/social_m23_1_20261203/continuous_cognition.py.bak`，改动 105 行增删）：

| 位置 | 改动 |
|---|---|
| `_ACTIVITY_INTERNAL_KINDS` | 移出 `activity_digest`；保留 `activity_intake`、`activity_review`、`self_read`、`research_stalled`、`research_abandoned` |
| 新增 `_activity_material_anchor(text, urls, concept)` | 确定性结构判定：①材料对象＝引号内标题/主题，或 concept 确实出现在文本中，或短引导冒号后的正文首段，或足够长的自由叙述；②去掉 URL、来源计数尾巴和已知空模板后，仍有 ≥12 个中/英/数信息字符；③锚点必须是 http(s) URL 或与文本一致的 concept |
| `_activity_seed_candidates()` 过滤段 | 删掉 `_ACTIVITY_NOTE_RE` 肯定式正则；改用上面的结构判定；新增 `source` 非空且非 `activities` 即拒；anchor 改由该函数给出，不再退化为 `text[:24]` |
| 其余 | 活动独立配额、topic/interest 调度、M2.2 状态、Haru-only 去重、NO_SPEAK/LLM、认知证据闸、频率/冷却/治理均**未动** |

新增测试：`tests/test_social_m231_20261203.py`（18 场景）。未新增配置、未改模型/Token、未改 prompt 文案。

---

## 四、真实样本回放结果（离线套用新规则，不写生产）

对图中 1,309 个 `activity_experience` 节点回放（未叠加时间窗/去重，只看新门槛）：

| 结果 | 数量 | 说明 |
|---|---:|---|
| `ok` | 83 | 21×`activity_digest`、13×`activity_track`、40×`activity_browse`、8×`activity_browse_novel`、1×`research_found` |
| `no_specific_body` | 494 | 多为空摘要/模板腔浏览记录 |
| `no_source_anchor` | 529 | 无 urls 且无 concept（多为 browse_novel 统计片段） |
| `internal_kind` | 198 | intake / self_read / research_stalled |
| `concept_not_in_text` | 5 | activity_wiki 的 concept 与实际正文不符 |

**24h 窗内现在通过的两个样本，正是 M2.3 被误杀的**：

- NSA `activity_digest` → anchor `NSA advises immediate transition to post`（15:58）
- `activity_track` 规律/UP主 → anchor `规律_22c1cccf8b`（16:10）

**仍然拒绝**：`activity_intake` 计数模板、纯内部 digest「完成一次 digestion」、空摘要 browse、只有 URL 无内容、只有标题无内容、纯图谱脉冲、`self_read`、无有效锚的统计片段。

---

## 五、误放行风险评估

| 风险 | 判断 |
|---|---|
| 通用 concept 放行 | 存在。个别 `concept=游戏` 只在「让我想起游戏」这类引导语里出现，却与材料主题弱相关；仍会被 LLM/NO_SPEAK 与去重继续筛，但候选层确有误放行可能 |
| 低交流价值词条查询 | 存在。如「刚刚把在意的三件事各查了一遍：「假设：用户与害怕」→ 百度百科」能通过材料门槛；通过≠会表达，价值交下一层裁决 |
| URL 与正文的语义对应 | 未做硬校验，只要求 http(s) 存在；concept 要求字面出现在文本中。图中无显式 `material_type`，无法再做更严格且不猜语义的区分 |
| Haru-only 去重 | 未改。既有限制：`_norm_topic_key` 截 24 字，长文本尾部的换词可能绕过去重（场景 12 按既有语义设定，未扩大修改范围） |
| 归属污染 | 新增 `source != activities` 拒入；`self_read` 等内部 kind 保持拒绝；不把推断 CI 当体验节点 |

**结论**：门槛只从「kind + 固定措辞」放宽到「可核验的材料结构」，没有降低到「有活动记录就算候选」；误放行风险集中在低价值但真实的材料，不会伪造经历。

---

## 六、测试结果

| 套件 | 结果 |
|---|---|
| `tests/test_social_m231_20261203.py`（18 场景） | **18/18 ALL PASS** |
| M1 `test_social_expression_20261202.py` | 15/15 ALL PASS |
| M2.1 `test_social_m21_20261202.py` | 12/12 ALL PASS |
| M2.2 `test_social_m22_20261202.py` | 15/15 ALL PASS |
| M2.3 `test_social_m23_20261203.py` | 15/15 ALL PASS |
| P512 `test_commit_p512.py` | ALL PASS |

18 场景覆盖：真实 browse、具体 digest、纯内部 digest、track 具体材料、仅 URL、仅标题、intake 模板、图谱脉冲、self_read、用户报告来源、旧话题新切入、换词去重、新进展、活动独立配额、M2.2 状态、认知证据闸、prompt 归属、typing 挂起与治理。测试使用独立 `KnowledgeGraph` + 合成 chat_log，未加载生产图、未写生产记忆。

---

## 七、生产不变性

- **未部署、未重启、未观察**。测试期间无 `python app.py` 进程、5000 无监听。
- 生产数据 `runtime_graph.json` / `activities_state.json` 的 20:54 时间戳来自上一轮后台进程被用户取消前的正常落盘，不是本轮写入；本轮所有读取均为只读。
- 代码文件从 M2.3 哈希 `f2bf2eff…ad7bc` 变为 M2.3.1 哈希 `1d16399a…c2910b5`，**仅在工作区，未部署**。
- 其他 Agent 的未提交工作未触碰、未覆盖。

---

## 八、结论与停止点

两个误杀根因已按最小范围修复：真实 `activity_digest` 与外部 `activity_track` 现在能进入交流价值判定，纯内部记录继续拒绝。真实数据回放显示 24h 内两个此前被误杀的具体样本通过门槛；全图 83 个节点通过，主要是 browse/digest/track 中带具体标题与摘要的材料。

**本轮到此停止**：不部署、不启动 M2.4。若后续部署，需要在真实链路观察 activity 来源种子能否过闸并产生自然表达；在此之前，M2.3.1 只有独立测试证据，没有生产行为证据。
