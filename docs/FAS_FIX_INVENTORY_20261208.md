# FAS / Haru · 修复总清单（截至 2026-12-08）

> 口径：只统计本次对话链（2026-11-23 → 12-08）提出并处理的修复；更早的历史报告见 `docs/audits/`。
> 状态标记：**已部署**=上过生产；**已实现未部署**=仅工作区/独立副本；**设计待批**=只出文档；**未修**=已定位未动。
> 边界回顾：全程未清理/重建生产图谱、未改模型/Token/频率/冷却/认知证据闸；无生产证据的结论标"未知"。

---

## 一、游戏自治 / sts2（11-23）

| # | 问题 | 修复 | 状态 |
|---|---|---|---|
| 1 | "下午好"丢失 | 定位为 SnowLuma POST 撞 FAS 启动缝隙、无重试队列；建议等 life loop started 再发 / 加 POST 重试 | 诊断，未改 |
| 2 | "打开不玩" | 纠正误判：实际用 8080 的 ModTransport，非 15526；mod v0.16.2 与游戏 v0.113.1 不兼容 → 升 v0.19.5 | 已部署 |
| 3 | health 探活死端点 | `ModTransport.health()` 优先 `/state` 判活，`/health` 短超时兜底 | 已部署 |
| 4 | HP 来源不一致误判真人 | `activities.py` 两处局面签名加 `player.current_hp → run.current_hp` 兼容 | 已部署 |
| 5 | 让渡过敏（自己不动被判真人） | 抽 `should_yield` 纯函数：换屏+多步没动+外部证实真人操作三条件齐备才让渡；注入 `_user_touch()` | 已部署 |
| 6 | 商店不买 | 接 `kb.decide_shop()` + `_advance_shop()`（评分购买、拒绝拉黑重选） | 已部署 |
| 7 | 按构筑选牌 | `deck_profile()` + `synergy_features()`，奖励/卡包/商店共用 | 已部署 |
| 8 | 不懂角色机制 | `CHARACTER_PROFILES` 五角色 + 选角/选牌/商店接入；补 FOOL 箭矢/旋律双资源策略 | 已部署 |
| 9 | 主菜单空帧弃权 | `should_wait_menu()` 12 步宽限等存档加载 | 已部署 |
| 10 | 选角转场弃权 | `should_wait_transition()` 8 步宽限；换屏清零计数 | 已部署 |
| 11 | 商店开合死锁 | 面板关着且 proceed 在 avail → 优先 proceed 离店；`shop_stuck` 20 步兜底 | 已部署 |
| 12 | 自伤所有权 | `_advanced` 盖戳/让位要求 `user_present(pa)` | 已部署 |
| 13 | `/api/nlp` 全 500 | 删 `process_nlp` 内残留 `import fas_log`（UnboundLocalError） | 已部署 |
| 14 | 战败不关游戏 | `_sts2_should_close_after_run` + `_sts2_close_after_run`；结算屏自动关进程 | 已部署 |
| 15 | 15min 硬冷却致干等 | sts2 豁免全局 900s，改 `sts2_min_gap_s=120` | 已部署 |
| 16 | 400 步撞上限 | max_steps 400→2000；`budget/stuck` 离场不写 last_ts、不进冷却 | 已部署 |
| 17 | 不懂技能/能力牌 | `card_type` 进图（attack/skill/power 三节点）；能力牌早期回合拿延迟收益支持 | 已部署 |
| 18 | 不会喝药水 | `potion_features()` + COMBAT 用药专属决策 + `use_potion` 动作 | 已部署 |
| 19 | 因果反转（玩得多=更喜欢） | 偏好边降弱锚≤0.12；念头水位主引擎；删胜利加偏好边的 RPE；当日餍足 `1/(1+0.28×plays)` | 已部署 |
| 20 | 弃权后不关游戏 | `unknown/stuck` 且她自己开的局也关 | 已部署 |

---

## 二、数据卫生 / 假素材（11-23）

| # | 问题 | 修复 | 状态 |
|---|---|---|---|
| 21 | 342 条 planner 假动作记录污染生产台账 | 备份 `.bak_20261123_purge` 后删除；`test_goal_planner.py` 加 `tempfile` + `data_dir=` 隔离；模块级 `sys.exit` 加 main 守卫 | 已部署 |
| 22 | 基于假素材的 5 个图谱节点 | 走 `DELETE /api/nodes/<id>`（内存图权威）+ 备份 `runtime_graph.json.bak_20261123_fakepurge`；节点 11476→11473 | 已部署 |

---

## 三、表达材料侧 / 沉默与复读（11-24 → 11-27）

| # | 问题 | 修复 | 状态 |
|---|---|---|---|
| 23 | 思考泄露（动机原文逐字发气泡） | `_GOAL_NAT` 抽象化 + `motive_leak_hit`/`strip_motive_block` 出口硬闸（命中→去块重试→仍命中弃权） | 已部署 |
| 24 | 防泄露把 NO_SPEAK 翻倍致全天沉默 | 动机块改正向单句，删条件句和额外 NO_SPEAK；prompt 中 NO_SPEAK 只许 1 处 | 已部署 |
| 25 | n2 空转抢麦致不上网 | `_n2_appeal` 确认真有新词才给 0.5；`_browse_seed` topk 分支补 `recent_seeds` 4h 排除；`read_beat` 写 `read.last_ts` | 已部署 |
| 26 | 旧战绩占满事实段/证据表 | `_life_events` 过滤 24h 前 ACTION（话题模式保留全史）；经历窗 40min→2h | 已部署 |
| 27 | 场景被 4.5h 前"中午好"带偏 | `scene_for_ci` 给"用户说："加 5min 在线窗，超时让"偶遇小事"上位 | 已部署 |
| 28 | 旧情景记忆不能重访 | `_revisit_reason` 第四通道（真旧事+兴趣锚+12h+周2次），接 `_cg_allows`/去重豁免；fail-closed | 已部署 |
| 29 | 重访通道每拍崩溃 | `e.get("src")` → 属性/dict 双兼容（真实图边是 `Edge` 对象） | 已部署 |
| 30 | 追问答非所问 | `_life_events` 话题检索预留 2 格给内部经历，旧战绩最多占 2 格 | 已部署 |
| 31 | 点了网页留不下正文 | browse 搜索分支存正文前 110 字摘要；`activity_browse` 行截断 60→220；`citation_ledger` act 200→240；两级材料守卫 | 已部署 |
| 32 | 归纳念头无 episodic 见证被资格闸恒挡 | `ferment_abstractions()` 要求现存 episodic witness，`话语_*`/悬空不算；`_decay_intentions()` 丢弃无见证 CI | 已部署 |
| 33 | 情景属性未节点化 | `_note_experience()` 补 `活动类型:`/`标题:` 属性节点；站点 boilerplate 不算正文摘要 | 已部署 |
| 34 | 同一话题复读（steam陪伴） | `_load_digestion_state`/`_save_digestion_state` 读写真实 state，堵住每 10min 造新 CI | 已部署 |

---

## 四、记忆 / 时间 / 结构（11-23 → 12-01）

| # | 问题 | 修复 | 状态 |
|---|---|---|---|
| 35 | 生日祝福缺失 + 意图家族死代码 | 时间节点认知可见性精确豁免；`birthday_blessing.py` 幂等节点+beat；`intent_shaping.shape_ci()` 修活四创建点；`blessing_occasions` 泛化 | 已部署 |
| 36 | 她不知道用户生日（5 层链） | 配置 12-20→12-10；日期写进节点；`derive_self_facts` ⓪ 段；`self_fact` 节类型；`citation_ledger` user_fact；审计 E3 并入主体事实 | 已部署 |
| 37 | `poll()` 返回 deque 致契约破裂 | `out, self._queue = self._queue, deque(maxlen=200); return list(out)` | 已部署 |
| 38 | prompt 节点表+边表违背原始设计理念 | `_render_focus_subgraph()` 连通分簇 + 可溯源边；`epistemic_annotate` 新增 `subgraph` 节类型 | 已部署 |
| 39 | `test_commit_p512.py` 桩缺失 | 绑定生产本体到 `_mk_cc_host`，`_queue` 改有界 deque；生产零改动 | 已部署 |

---

## 五、社交表达 M1 → M2.3.1（12-02 → 12-03）

| # | 问题 | 修复 | 状态 |
|---|---|---|---|
| 40 | M1 只有"新认知成果"才能说话 | 三动机体系；`_social_lane`/`_social_context`；社交语境替代认知证据闸；`_recent_spoken` 归属修复；`_audit_user_truth_rescue` | 已部署 |
| 41 | M2 社交通道几乎不触发（6h 窗太窄） | M2.1 `_topic_candidates()` 72h 生命周期 + `_social_seed_candidates()` 兴趣独立候选；复合打分 | 已部署 |
| 42 | M2.2 旧话题反复物化、prompt 四次重复 | `_topic_response_state()` A/B/C/D 四态；`_topic_has_new_info()`；候选汇总阶段跨段去重 | 已部署 |
| 43 | M2.3 真实活动进不了社交候选 | `_activity_seed_candidates()`；A 类体验节点；跨通道去重只取 Haru 自己说的；活动独立配额 | 已部署 |
| 44 | M2.3.1 活动门槛误杀 | `_activity_material_anchor()` 结构判定替代固定措辞正则；`activity_digest` 移出排除名单；`source≠activities` 拒入 | 已部署 |

---

## 六、表达生命周期（12-07 审计与设计）

| # | 内容 | 状态 |
|---|---|---|
| 45 | 架构级审计：确认无统一可追溯生命周期，根因是"材料被分享过"≠"话题说过了" | 已交付 |
| 46 | 第二轮设计：G0–G5 分期，权威事件/三层身份/六态/状态机/职责边界 | 设计待批 |
| 47 | 第三轮修订：G1 收缩到结算后写事件；24 字锚降级为索引；0.85 仅充分条件；`unknown` 送达态 | 设计待批 |

**第三轮实测校准（必须带入后续实现）**：
- 24 字锚实测不同结论同锚（`_contain` 0.812、`is_matched` 仍 true）→ 不可作身份。
- 真实近义改写「搞清楚」↔「捋清楚了」0.833/0.769 < 0.85，`classify` 实判 `news` → 0.85 不能推导"新"。
- 生产图 `belief_revised_ts` 节点 0、修订边 0、`prop_anchor`/`topic_key` 0 → `material_change` 初期只能 `uncertain`。

---

## 七、未完成 / 待办（按风险分层）

| 层级 | 事项 | 阻塞/前提 |
|---|---|---|
| **A. 纯只读/独立副本，不碰生产** | G1 验证闸 B1：新增零激活节点/边对扩散中立性（18 场景 A/B 逐拍比对）；B2：`record_expression` 字段级等价 + 失败注入 | 需在独立副本先实现 G1 窄函数；不动生产 |
| **B. 代码改动，需部署决策** | 全局 12h `social_seed_gap_s` 早退封死活动通道（交接文档 §4.2，M2.4 前置） | 用户批准；当前 activity 来源 SocialSeed 恒为 0 |
| **B. 代码改动** | 去重 24 字截断语义（换词绕过） | 用户批准；注意与上表 24 字锚结论一致 |
| **B. 11-30 四个"等指令"候选** | ①认识论标注只标真争议节 ②音色种子去"安静/不说话"exemplars ③`_recent_spoken` 用户话单列 ④提高 browse 抓取成功率 | 用户指令；属材料/解释层，不动闸 |
| **C. 需重启生产/长期观察** | M2.3.1 完整 4h 观察（只跑 2h43m）、恢复生产运行、真人输入双向交流验证 | 用户此前明确"不部署、不重启、不启动长期观察"，须重新授权 |
| **D. 设计待批** | G1（有条件进入）→ G2 影子判定 → G3 切决策 → G4 状态分离 → G5 延后项 | 先过 B1/B2 + 用户批准 |

> 注：任务列表 119 项全部 completed；以上"未完成"指项目层面的遗留，不是会话任务状态。
