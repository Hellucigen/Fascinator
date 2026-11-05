# FAS P5.14b 提交前复核与真实运行验证报告

**日期**：2026-11-04　**性质**：源码审查 + 小修复 + 观测准备
**基线**：main @ `eaa029e`　**工作区**：未提交（含用户同日独立修复，未触碰）
**结论速览**：**B — 修复后可以提交**（已修复 1 处可复现缺陷；无阻断问题；不自动 commit）

---

## 1. Git 与工作区状态

- 分支 main，HEAD=`eaa029e`（P5.17）。工作区 17 个改动文件 + 2 个新增测试。
- **本会话（P5.14b/P5.18）**：`activities.py`、`FAS-Cognitive/continuous_cognition.py`、`tests/test_commit_p514b.py`、`tests/test_commit_p518.py`。
- **用户同日独立修复（与本任务无关，未触碰）**：`Action→action_registry` 大小写改名（含 diffusion_engine 引用处）、`config.py` 重复 dict 键、diffusion_engine 死赋值、experiment_mode/goal_path_bias/activities 的 global 声明修正、skills/building 与 combat 的 NameError 修复、.gitignore、README、scripts/*。diff 逐个看过，均为独立修复，无交叉污染。

## 2. 实际检查的文件与关键函数

`activities._emerge_hypotheses`（M1）、`cc.emotion_cued_recall`（M2）、`cc.render_cognitive_state`（M3 块）、`cc._express`（接线）、`cc._grounding_sentence_hit`/`_line_is_today`（P5.18，确认 diff 归属）、`dialogue_signals.emotion_resonance`、`self_graph.inject_emotion`、`modulator_subgraph.mood_projection`、`graph_model`（存储层把"引发"归一为"导致"的行为，实测确认）。**未以报告为据**，全部按源码/diff 复核。

## 3. M1 复核结论

- 共同锚点硬前提保留：`common=[…_anchor_ok]`、`if common:` 才配对，情绪不连接无共享邻居的对 ✓。
- 打分只影响"多锚取哪个（max）、多对先哪对（稳定排序）"，不产生边、不改权重 ✓。
- 开关关闭：`_anchor_score` 恒 0.30 → `max()` 平手返回首元素 = 旧 `common[0]`；`pairs.sort` 稳定 → 旧行为逐字节等价（R2d 锁定）✓。
- 假设仍走既有后续闸（`_is_duplicate_recent`、hub_only、eligibility），`hypothesis_leg` 打标未动 ✓。

## 4. M2 复核结论

- 纯只读：R1c 实测激活/节点/边计数零变化；无任何写入路径 ✓。
- 关系识别：实测存储层 `add_edge` 把 `引发` 归一为 `导致`，匹配已兼容 `("引发","导致","引起")`，测试锁定 ✓。
- 今天排除：`ts[5:10]==MM-DD`，格式即 `now_str()` 的 `%Y-%m-%d`；无时间戳事件放行（fail-open）✓。

## 5. M3 复核结论

- 注入点唯一：`_express` 调 `emotion_cued_recall` → `render_cognitive_state(emotion_cued=…)`；diff hunk 分布证实被动 L1/L2（compile_for_language/answer_short/answer_question）**零改动** ✓。
- 表达决策未被绕过：素材只是 render 里一个块，最终出口仍经 `_grounding_hit`、归属核验、`expression_eval`（verdict/去重/速率原样）；`ea["expression_eval"]` 结构未动 ✓。
- S3 未接入：无演化写入、无命题级证据学习、无种子/意象词典/句式模板改动 ✓。

## 6. 三个重点问题

### 问题 A：M2 在回忆什么
实际排序是 **`(激活量, last_access)` 字典序双键**，不是报告简写的"激活×新近"乘积——报告措辞不精确，代码本身如此：
1. 新近 = `last_access` 时间戳（无半衰/衰减函数，无时间戳=0 沉底）。
2. 激活可能为 0：老事件节点激活衰减殆尽时普遍≈0 → 大量同分，退化为主键失效、按 last_access、再按 src 字符串（≈任意序）。
3. 当前情绪参与**准入**（决定捞哪一批），不参与组内排序——三个目标中：时间近≠排序键（事件**发生时间**没进键）；"情绪关联强"由准入体现（引发边在场）；"对当前认知最有意义"未显式建模，靠 limit=2 小窗+后续扩散/表达闸消化。
4. 同分大量存在：可能（见 2）。
5. 不会偏向"发生时间较近"（该键不存在）；会偏向"最近被访问过"——被反复想起的记忆优先，是记忆显著性的合理代理，但与"情绪关联最强"确实是两个目标。
6. 今天排除可靠（见 §4）。
**判定**：准入层已实现设计目标 D；组内次序为合理取舍。未改公式（无真实数据支撑改动）；触发阈值、limit 均不动。

### 问题 B：激活=正在感受？
四类来源盘点：①事件直接引发（dialogue_signals 共振、语义佐证→inject_activation，boost 0.6、cap 5.0）；②扩散间接激活（存在）；③背景心境——**不写情绪节点**（persona `_mood_valence` 独立真源），不会混入；④历史残留——高激活衰减慢，可能残留数小时，是**误触发主源**。
来源区分信息**已存在**：`engine.register_activation_source(id,"emotion")`（dialogue_signals:131 在登记）——可复用，本次不动（任务书禁止无据大改）。**0.3 阈值实际含义**：≥一次语义佐证注入（0.6）或等效扩散累积。误触发后果有界：M1 只改排序、M2 只多 1–2 条带注记的候选素材，表达闸原样——不是错误表达。未来可加"来源=emotion 且在衰减窗内"的判据再收紧，现在不动阈值。

### 问题 C：锚点挤压
公式数值：act 0.3→0.44 / 0.6→0.58 / 1.0→0.77 / ≥1.5→1.00（语义锚恒 0.30）。
- 同拍热情绪通常 1–2 个（EMOTION_NODES 有限、共振需语义佐证），max_new=1：热情绪+共鸣对在场的拍，结构对让位到下一拍——**这是设计内的优先**，是否过度挤压待真实数据。
- 同对防重建已有（`hid` 存在即跳过）；同一情绪锚×不同对可连续诞生，受 max_new=1 限速。
- 多情绪锚排序=激活线性、确定（无随机）。
- **不改权重**；已加观测（见 §7）留数据判断。

## 7. 实际修改及理由

1. **缺陷修复（B 级）**：`_emerge_hypotheses` 改用 `ctx.get("config") or {}`。理由：`ctx["config"]` 在测试/部分调用方不传时 KeyError 被外层 try 吞掉 → **整个假设生成静默失效**（express_pipeline E1 曾因此假通过、E2 真失败——可复现）。
2. **观测字段（轻量，任务书 §五）**：
   - M1：`assoc_candidates` 单行（top3 对的锚点性质=得分 + 池大小）+ 假设浮现 log 增加 `性质/锚分`。
   - M2：`emotion_cued` 单行，命中记主导情绪/效价/事件(id 前 20 字+日期)，未命中记原因 `disabled / no_hot_emotion / no_linked_events`；不记事件正文。
   - M3：`express_window=emotion_cued_in_material` 单行（素材是否进入本拍主动窗）；"最终是否表达"复用既有 `expression_eval` verdict，不重复落账。
3. 无其他改动。禁改项（新情绪系统/诗歌生成器/扩散重构/LLM 调用/S3/种子/阈值/强制 prompt）全部未触碰。

## 8. 测试结果与基线对照

| 套件 | 工作区 | HEAD 基线（worktree 实测） |
|---|---|---|
| test_commit_p514b | **17/17 ALL PASS** | —（新增） |
| test_commit_p517 / p518 / p514 | ALL PASS | ALL PASS |
| test_express_pipeline | **24/24**（E1/E2 修复后） | 23/24（E2 失败） |
| test_rekindle_evidence_filter | 6/6 | 6/6 |
| test_modulator_boundary_appside | 5/5 | 5/5 |
| test_life_continuity | 43 通过/**4 失败**（C4/B7/B9/R1'） | **同 4 失败**（同名单）→ 遗留，非本次回归 |
| test_modulator_graph_presence | 1 失败（节点数校准） | **同 1 失败** → 遗留 |

基线失败如实记录，未删除断言、未跳过、未弱化条件。

## 9. 真实运行观察方案

**数据面**（fas_log COGNITION 三事件 + 既有结构，无新日志体系）：
- `assoc_candidates`：候选池 top3（对×锚性质×得分）+ 池大小 → 判 C 挤压。
- `emotion_cued`：主导情绪/效价/被检索事件(id+日期)/未命中原因 → 判 A 排序与误触发。
- `express_window=emotion_cued_in_material` + `ea["expression_eval"].verdict/reason` → 判 M3"进料未表达"原因分布。

**六情形覆盖**（任务书 §五清单）：①明确当前情绪；②有情绪无相关旧事件（应见 no_linked_events）；③有旧事但情绪不明显（应见 no_hot_emotion）；④普通技术问答（被动路径，应零情绪事件）；⑤用户分享日常（共振落结构，观察是否产生共鸣假设）；⑥自主联想最终未表达（candidates 有、verdict 非 express）。

**判读要点**：真正个人化联想是否出现（引发边指向她自己的事件）；情绪不匹配的旧记忆（B 误触发④）；同一事件反复回忆（M2 去重缺失？）；背景心境误当主题情绪（③源已隔离，观察文本层）；不合时宜诗意（被动路径应零）；强情绪直接表达仍通（R5 已锁，运行复核）。

**窗口建议**：每 2–3 天人工翻一次三事件日志，样本≥10 拍后再议 C 的权重问题。

## 10. 最终提交建议

**B — 修复后可以提交**：唯一可复现缺陷（ctx["config"] KeyError 静默失效）已修复并有回归锁定（express_pipeline 24/24）；观测字段已按任务书落齐；无阻断问题。**未 commit、未 push**，工作区保持现状由用户决定。

---

## 通俗段

**现在的 Haru 是否真的具备了由情绪参与的个人化联想基础？** —— 代码层面：是的，而且这次复核把"是否真的"拆开验证过了。她图谱里本来就存着"哪段经历引发过哪种情绪"的边、情绪的效价、以及"此刻哪种情绪正热着"的激活量；P5.14b 让这两个数字第一次真正进入选择：正被感受的情绪会让"同一种心情染过的两样东西"在联想竞争里排在前面（M1），也会把带着这种感受的旧日子递到表达眼前（M2），并如实标注"这是感觉递来的，不是事实关系"（M3）。说不说、什么时候说，仍由她原有的表达闸决定——情绪只是多了发言权，没有拿到否决权或强制权。

**哪些已由代码证明，哪些要真实运行才能证明？** 已证明：机制正确性（锚点硬前提、只读检索、被动路径零打扰、开关逐字节还原、别名兼容、17 项测试+全套回归）。未证明、也证明不了的：她的情绪多久"正被感受"一次、共鸣联想多久自然出现一次、出现的联想是否真的"只对她有意义"、情绪锚会不会长期挤压普通联想——这些是**活出来的属性**，不是代码属性。为此已埋好三处单行观测，等真实运行的数据说话。机制测试通过 ≠ 人格已经形成——它只说明"这条路上没有工程性的障碍"了。
