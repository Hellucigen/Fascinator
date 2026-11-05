# HARU_NATURAL_EMERGENCE_OBSERVATION.md
## Project Inner Weather · 阶段五：长期自然运行观察方案

**日期**：2026-11-04　**原则**：零新增日志系统；全部复用 P5.14b 已埋的三处单行观测 + 既有结构化字段；人工抽审为主，不做自动指标。

---

## 一、数据面（全部已存在，无需开发）

| 观测点 | 位置 | 内容 | 服务于 |
|---|---|---|---|
| `assoc_candidates` | fas_log COGNITION（activities._emerge_hypotheses） | top3 候选对「a×b:锚性质=锚分」+ 池大小 | Q1/Q7 |
| `假设浮现` | activities logger | 假设 id + 锚点 + anchor_kind + 锚分 | Q1/Q4 |
| `emotion_cued` | fas_log COGNITION（cc.emotion_cued_recall） | 主导情绪/效价/被捞事件(id 前 20 字+日期) 或未命中原因（disabled/no_hot_emotion/no_linked_events） | Q2/Q6 |
| `express_window=emotion_cued_in_material` | fas_log COGNITION（cc._express） | 素材是否进入本拍主动窗 | Q3/Q5/Q8/Q9 |
| `ea["expression_eval"]`（CI 节点属性） | cc 表达评估 | verdict/reason（express/defer/suppress + 原因） | Q9/Q5 |
| `ea["expressed_text"]` + chat_log | cc/_express | 最终说了什么 | 人工抽审原料 |
| `hebb_w0`/边权、`event_timestamp`、情绪节点激活 | 图谱本体 | 长期漂移 | Q3/Q10 |

**日志位置**：`logs/`（data/ 不入 git 隐私约束不变）。检索示例：`grep -a "assoc_candidates\|emotion_cued\|express_window" logs/runtime.log | tail -50`。

## 二、十问 → 观测判据

| # | 问题 | 判据（用什么数、看什么模式） |
|---|---|---|
| Q1 | 情绪是否真正影响联想选择 | `assoc_candidates` 中锚性质=emotion 的对是否出现；其锚分是否高于同拍语义对；emotion 对被选中比例 |
| Q2 | 被唤起记忆是否与当前情绪相关 | `emotion_cued` 的事件是否都挂着该情绪的引发边（结构性保证）；抽审：内容上是否"被同一种心情染过" |
| Q3 | 联想是否呈现个人经历痕迹 | 假设 pair 里的概念是否来自她的真实事件（事件时间戳非空）；对比：pair 全是种子/常识概念→退化为通用联想 |
| Q4 | 跨领域自发联系 | pair 两端 graph_space 不同（episodic×semantic / semantic×cognitive）的比例 |
| Q5 | 重复回忆/重复表达 | 同一事件 id 在 `emotion_cued` 出现的间隔分布；`expression_eval.reason=duplicate_recent/no_new_proposition` 的命中率（防护在工作≠坏事，但占比过高=素材单调信号） |
| Q6 | 情绪残留误触发 | `no_hot_emotion` 缺席 + 深夜/长对话后 `emotion_cued` 的主导情绪是否与**当时话题**脱节（人工判） |
| Q7 | 情绪锚挤压普通联想 | 有 `assoc_candidates` 的拍里：emotion 锚入选率 vs 语义锚入选率随时间的走向 |
| Q8 | 不必要的诗意 | `express_window` 触发但最终 expressed_text 被人工判为"硬升华/不合时宜"的比例；被动路径应恒为 0（无 emotion_cued 注入） |
| Q9 | 能否自然沉默 | `expression_eval` 中 defer/suppress 占比；特别是 reason=below_bar/duplicate_recent 的合理沉默 |
| Q10 | 长期认识改变 | 月度对比：偏好/信念节点 confidence 漂移；self_model 演化日志（preference_confidence_changed/belief_reinforced）——注意：当前生产无负向调用者（见 Roadmap P0），预期只升不降，此观测兼作修复后的对照基线 |

## 三、样本需求与抽审方法

- **频率**：每 2–3 天人工翻一次三事件日志（10 分钟内）；每两周做一次 10 样本表达抽审（与 P5.14 既定的双周表达人工评审合并，不另开流程）。
- **最小样本量**：Q1/Q7 需要 ≥30 个含 `assoc_candidates` 的拍（按当前表达频率估 1–2 周）；Q6/Q8 是低频事件，按事件累积不按日历。
- **抽审动作**：从 chat_log 取主动行 → 反查该 CI 的 expression_eval 与 emotion_cued 日志 → 判三件事：素材来源是否真实经历、注记是否被遵守（没把类比说成事实）、不表达时理由是否合理。
- **红线**：不为观察向 Haru 注入虚构经历、不改真实账本；机制验证一律用隔离图谱（本阶段四脚本模式）。

## 四、六情形对照（任务书 §五观察方式清单）

| 情形 | 预期日志特征 |
|---|---|
| 1 有明确当前情绪 | emotion_cued 命中 + 主导情绪与最近话语共振记录一致 |
| 2 有情绪无相关旧事件 | emotion_cuded reason=no_linked_events（正常，不降级为编造） |
| 3 有旧事但情绪不明显 | emotion_cued reason=no_hot_emotion |
| 4 普通技术问答 | 被动路径零 emotion_cued/零诗意块；answer 正常 |
| 5 用户分享日常 | 结构命中（引发边建立）→ 若语义佐证成立则 activated → 后续拍可能出现在 assoc_candidates |
| 6 自主联想未表达 | assoc_candidates 有 → 表达 verdict=defer/below_bar → 想法留在账上 |

## 五、判读纪律

1. **机制测试通过 ≠ 人格已形成**——本方案观测的是"活出来的属性"（频率、内容、贴合度），不是代码属性。
2. 低频是特性：情绪要"正被感受"（激活≥0.3）通道才开；首月可能只见个位数共鸣事件——宁少不假，勿为凑样本降阈值。
3. 所有负例（no_hot_emotion/no_linked_events/defer）与正例同等重要：它们证明"有想法不表达"与"无关情绪不强行联想"的边界在真实运行中成立。
4. 若出现系统性异常（挤压、误触发、重复回忆），按 Roadmap 的 P0/P1 处理，不在观察期临时改参数。
