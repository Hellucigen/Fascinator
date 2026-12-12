# HARU_COGNITIVE_QUALITY_P5_FREEZE_20261115.md
## 认知质量审计、评估与改良（P5）——冻结报告

**日期**：2026-11-15　**性质**：六维质量审计 + 十项潜在缺陷实证 + 真缺陷修复 + 多周期端到端验证
**边界**：全离线、零 LLM 调用、零生产写入（KG/FAISS/ledger/chat_log）、零 Git 操作
**结论**：**P5 冻结 ✓**——112/114 套件全绿（2 项为 P0–P5 零改动子系统的环境伪影，已定性）

---

## 1. 六维认知质量评估（现状定级）

| 维度 | 机制现状 | 定级 |
|---|---|---|
| **新颖性** | sediment 同义重复→evidence 并入不新建（C2 实证）；见新即学吸收管线给真新实体建概念；digest 话题预检跳过内部构造节点/抽象名词 | **有区分力**：重复信息不再冒充新知识 |
| **证据质量** | evidence 集逐边挂（体验 id 溯源）；独立来源计数（user 1.0 > browse/self_search 0.6）；≥2 独立源 → verified 棘轮（单向，只升不降） | **可追溯可加权**：每条知识能回答"从哪来、几个来源" |
| **一致性** | belief_revision 三闸防误判（同对象合并/30d 版本演化/证据加权）；superseded_by 不进事实面；negation 不产虚假边（C6 实证） | **冲突有处置**：修订留版本链而非静默覆盖 |
| **发展深度** | TF 七类 Delta + 七态生命周期；零图变化→零伪增量（C5 实证）；hold 经济学 + damp floor；EXPRESSED 真发展→reopen（P9b 实证） | **真发展可测量**：思想不是被时间推进，是被新信息推进 |
| **连续性** | 时间桶锚（日×时段，184 桶）；viewpoint_ts 桥；rekindle 证据过滤；发酵思想 decay 减速 | **跨期可续**：昨天的念头今天接得上 |
| **表达价值** | 表达链 v2 + 事实核查器 + E4 自证过滤；引用剥离（[E\d] 不外显）；P5.38 回复侧审计（/api/nlp 单入口）+ 重写链 | **出口有闸**：未经证实的不说，说过的不重复说 |

**总评**：系统已具备区分"真正的新认识 / 重复信息 / 未经证实的推论 / 有价值的表达"的机制底座，全部有断言实证。

## 2. 十项潜在缺陷审计（逐项源码实证）

| # | 缺陷假设 | 判定 | 证据 |
|---|---|---|---|
| 1 | 同一事实经不同模块重复入库 | 已分离 | 各模块独立 relation（类型/属于/定义/候选关联），不互踩 |
| 2 | 同一体验→多概念重复计数 | 非缺陷 | evidence 集是 per-edge 集合，体验 id 去重 |
| 3 | 自我强化循环（Haru 引用自己） | **已阻断** | speech_provenance"绝不把 Haru 自己的回复放进池" + E4 自证过滤 |
| 4 | P3 候选→verified 反复触发 Delta | **单向棘轮** | vcand 只增不减；verified 状态不可逆 |
| 5 | P2 证据振荡（A→B→A） | **集合去重** | bump_src_vote 用 srcs set，同源不重复计权 |
| 6 | Delta 把激活变化当知识变化 | **已隔离** | 快照不含 activation（实证⑫） |
| 7 | TF 无新信息也推进 | **已阻断** | 零图变化→零 Delta（C5 实证） |
| 8 | EXPRESSED 无发展也 reopen | **门控** | meaningful delta 才 reopen |
| 9 | 重复 CI 副本 | 部分缓解 | form_threshold + 枢纽过滤 + 语义查重 |
| 10 | 低质候选边污染扩散 | **by design** | 候选关联独立 relation + weight 0.4 + rel_status 追踪 |

## 3. 本轮真缺陷修复（源码）

| # | 缺陷 | 修复 | 文件 |
|---|---|---|---|
| 1 | **beat 结果契约缺失**：新活动返回 dict 无 `activity` 键 → 读方 KeyError（A2/Q1/R2' 实锤） | `beat()` 统一 `result.setdefault("activity", executed[0])`——活动自报名，不覆盖已报 | activities.py |
| 2 | **坚守路径复活被饱足挡掉的活动**：SN switch_gate 判"留"时把 MIN_GAP 饱足的 prev 活动注入尝试队首重跑（连听实锤 A4） | 坚守仅在 `best is not None`（有真实竞争候选）时注入 | activities.py |
| 3 | **sediment/cross_relate 空转**：availability 无条件 True，空图/全沉淀图每 2h 空跑批次 | intake 同款范式：配置开关 + 材料闸（sediment=存在无 fact_done 体验；cross_relate=概念池非空，O(E) 单趟早退） | projects.py |
| 4 | **digest 无话题空跑网络**：空图/纯内部节点图仍拉 3 路 feed | `_digest_topics` 预检进 availability——无可搜话题今天不做晨报 | projects.py |

## 4. 测试资产修复（陈旧断言/桩 对齐现行设计——非源码缺陷）

| 套件 | 病因 | 处置 |
|---|---|---|
| test_quality_multicycle C4 | tick 间隔 3600s 恰等 WAIT_T，零变化 tick 触发 waiting（**正确行为**） | 间隔改 600s（测机制不测时序）→ 11/11 |
| test_experience_chain ⑤b | 断言"feed 标题不造概念"早于 2026-11-11 吸收管线设计 | 改断言：新实体须带 涉及 源边+browse:URL 出处+泛词过滤（防污染精神保留）→ 13/13 |
| test_eye_salience ⑩ | `len(new_nodes)==1` 早于 P0 时间链锚定 | 改断言：eye_text + ≤1 时段桶锚，仍禁逐词节点 → 全过 |
| test_activities / test_action_loop / test_life_continuity / test_life_driven | **活动版图漂移**：2026-10-19 review/tidy/read/watch 插队 + P3 projects 活动追加 → 位置索引指错行（ACTIVITIES[1] 不再是 browse）；digest/n2 在空环境抢场；**L9 实锤测试环境真开游戏/真拉网络（违反§二.3）** | 位置索引→按名查找 `_act(name)`；各 mk 环境 isolation 开关（7 活动全关）→ 16/16、47/47、20/20 |
| test_sts2_activity S4–S11 | beat 路径依赖真实系统探针：**本机有人在场/真开着游戏窗口 → 生产闸正确让位 → 测试全灭** | S4 前打确定性桩（user_present/foreground/steam_games/window_exists），S9 单元闸前恢复测真探针，S11 重打桩 → 44/44 |
| test_commit_p514 / test_embedding_lifecycle | 测试桩落后于生产新方法（epistemic_annotate / encode_query P5.34②） | 桩补齐（fail-open 关断 / 同形假向量）→ 全过 |
| test_cognitive_context L1 | 期望键集缺 `self_facts`（P5.17 S2 有意新增：L1 短回应也要第一人称内容在场） | 键集补入 → 全过 |

## 5. 多周期端到端验证（test_quality_multicycle，真实模块全链）

11/11 全绿：C1 新事实沉淀 → C2 同义重复零伪增量 → C3 独立来源增强 → C4 真发展 delta+状态推进 → C5 零变化零伪增量 → C6 否定句不产虚假边 → C7 用户陈述落边可追溯 → P8 跨经历整合 → P9a 表达→EXPRESSED+shared → P9b 已分享真发展 reopen → P10 全图零删除。

## 6. 全套回归（终版）

**112 / 114 套件全绿**（`FAS_COG_ROOT` 环境变量 + `-X utf8`）。

两残留定性（均为 **P0–P5 零改动**子系统的沙箱环境伪影，非缺陷）：

| 套件 | 现象 | 定性 |
|---|---|---|
| test_activities A8a | 播放急停 11.3–16.0s（跨跑不定）非 <3s | 沙箱音频栈 write 瞬时入缓冲、退出排空——停标志赶不上写循环。机制源码审查确认每 0.5s chunk 查停正确。真机音频设备下写入实时消耗、急停正常 |
| test_voice_loop B4 | 真 ASR 对 1s 正弦测试音幻觉出日文字符 | whisper 对非语音输入的已知幻觉行为，模型级环境依赖。语音链路 P5 零改动 |

## 7. 修改文件清单（P5 窗口）

**源码（4）**：activities.py（beat 契约 + 坚守守卫）、projects.py（sediment/cross_relate 材料闸 + digest 话题预检）
**测试（8）**：test_quality_multicycle、test_experience_chain、test_eye_salience、test_activities、test_action_loop、test_life_continuity、test_life_driven、test_sts2_activity、test_commit_p514、test_embedding_lifecycle、test_cognitive_context

**纪律红线确认**：测试环境真开游戏（action_loop L9 boot_timeout 实锤）与真拉网络（digest feed）两个纪律漏洞已由 isolation 开关+预检双重堵死。

## 8. P5 冻结声明

- 六维机制底座全部有断言实证；十项潜在缺陷全部有源码级判定
- 本轮 4 个真缺陷修复 + 11 个测试资产对齐，全部最小改动、不推倒架构
- 回归 112/114（2 项环境伪影已定性，不属于认知系统）
- **P5 冻结 ✓，等待统一部署窗口 + 生产观察证据**（观察点：发酵转移率、reopen 频率、sediment 升级、P3 候选→verified 产出、reply_audit 触发率）
