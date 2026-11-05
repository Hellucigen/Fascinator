# HARU_NEXT_STAGE_IMPLEMENTATION_REVIEW.md
## 下一阶段实施前复核与表达漏斗取证（全部以当前真实代码/日志为准）

**日期**：2026-11-05　**性质**：只读复核（未改任何生产代码）
**方法**：逐函数读源码 + 全仓 grep 调用点 + 生产日志（logs/cognition.jsonl 2026-11-04~05）统计取证
**与旧报告的差异**：发现 **3 处旧结论错误/漂移**，全部在本文件更正（§4），实施前必读。

---

## 1. P0-1 复核：负向学习与错误认识纠正

### 1.1 adjust_preference_confidence 真实状态
- 实现 `self_model.py:236-263`：`confidence = max(0.1, min(0.95, conf+delta))`；delta≠0 写演化日志 + SELF 事件 `preference_confidence_changed`。**支持负 delta，机制完备。**
- 调用点（全仓 grep）：**仅定义 + tests/inner_weather_stress_test.py（隔离测试）**。生产零调用——确认旧结论。

### 1.2 reflection_engine 审批链（实施反例的真实入口）
- `reflection_engine.py:126-136`：LLM 反思输出 → `_parse_candidates`（截 5 条）→ `updater.process_reflection_candidates(...)`。
- `self_model.py:836-910 process_reflection_candidates`：候选 → `evaluate_importance` → passed → **approved（importance≥0.75）与 pending 两者都立即 `upsert_belief/preference` 写图**；deferred 不写。
- **⚠️ 发现注释-实现漂移**：`reflection_engine.py:9` 声称"pending 状态的候选不影响 Self Model 实际取值"，但实现里 pending 同样 upsert。旧注释对应的是更早版本。**任何反例机制设计不得沿用"pending 不落图"的假设。**
- 另一条人工审批路 `app.py:10310-10330`：approve API → upsert（source 硬编码 `llm_inference`）→ `approved_count+1/pending_count-1`。**此路也只强化**。
- 候选 type 现仅两种：`belief_update` / `preference_update`——**没有反例/降级类目**。

### 1.3 preference / belief / experience 语义边界（现状）
| 概念 | 存储 | 写入通道 | 边界纪律 |
|---|---|---|---|
| preference | self 空间节点 `偏好: X` | process_turn（显式模式命中）+ 反思审批 | `PREFERENCE_RELATIONS`（喜欢/讨厌…）**只接受 FAS 第一人称主语**（self_model.py:986-1008 P0-7 修复：用户偏好留在语义图"用户"节点，不复制成自我偏好） |
| belief | self 空间节点 `信念: X` | 同上 + 反思 llm_inference | provenance 五字段强校验 |
| experience | episodic 事件节点 + experience.py 因果假设（MIN_SUPPORT=3/HYP_CONF 0.60/KG_SUPPORT=5） | 抽取漏斗 | 假设≠事实（status 隔离），反例累积→假设降级链**在 experience 内存在**（self_model 无对应物） |

**结论**：反例机制应只接 **preference**（表达性、低语义风险、有钳制地板），**不碰 belief**（belief revision 是另一量级问题，任务书明确禁止混同）。experience 已有自己的降级链可作参照语义。

### 1.4 单次 vs 多次反例 & 重复计入风险
- 单次区分的现有机制：`evaluate_importance`（self_model.py:632-636）对 `single_observation` 且 `repeat<min_observations(2)` 打 0.5 折；**但反思候选的 context.repeat_count 硬编码 =1**（:856）——反思路径从不享受多观察升级。
- 重复计入：`_reinforce_with_dedup`（:950-971）按 `evidence_refs` 字符串去重（同引用不重复 +0.05，账本 60 封顶）。**风险实锤**：refs 是 LLM 自由文本——同一事件换个措辞即成"新证据"。反例接入必须先规定 **refs 规范 = 事件节点 id 或 `MM-DD HH:MM` 时间戳**（可机验），否则负向通道会把一次不快放大成三次。

### 1.5 最小负向学习补丁方案（设计，未实施）
```
数据流：
  反思 LLM 输出候选 → 新增 type: "preference_counter_evidence"
    {target, evidence: [事件节点id或时间戳, ...], confidence}
  → process_reflection_candidates 新分支（唯一改动点 self_model.py:836+）：
      ① refs 规范校验（能锚到图内事件节点/账本行才有效；锚不上→deferred）
      ② 独立事件计数：按锚定 id 去重 → independent_neg = 去重后数量
      ③ 保守门：independent_neg>=2 才生成下调候选；单次反例 → 只在
         节点 extra_attrs 记 neg_evidence 账（不调 delta）——"记仇但不记口"
      ④ 生成候选 → status 恒 pending → 走既有 app.py:10310 人工审批
      ⑤ 审批通过 → mgr.adjust_preference_confidence(target, -0.05)
         （每节点负向冷却 ≥1 天，复用 last_reinforced 时间戳判定）
零新模块、零新存储；复用审批 API/演化日志/钳制/地板。
回滚：候选 type 分支删除即整体回退。
```

## 2. P0-2 复核：来源粒度与认识状态

### 2.1 字段与枚举全集（当前代码）
- `VALID_SOURCES`（self_model.py:44-50）= `{explicit_statement, multiple_experiences, single_observation, llm_inference, designer_seed}`。**`chat_inference` 不存在**——上一轮路线图 P0-2 建议误用此名，**本文件更正**（§4-C）。
- REQUIRED_PROVENANCE = `confidence, source, evidence_count, first_observed, last_reinforced`（缺一 raise）。
- 节点级附加：`evidence_refs`（≤80 字/条、账本 60 封顶）、`taught_by_user`（布尔）。
- 边级：`n_observations`、`observation_sources`（最近 8 条窗口）——`observe()`（graph_model.py:405-419）证据累积原语，weight 只升不降。

### 2.2 taught_by_user 的真实语义
- **唯一生产写入** `app.py:3494`：`w_scale >= 1` 即打 True——是**缩放系数的副产品**，与"用户是否有意教导"无关。
- **消费点**：仅 `graph_expansion.py:103` 注释声明"不影响类别"——**无任何逻辑消费**。当前它是没有语义的装饰性标记。

### 2.3 四种获得方式的现状映射
| 方式 | 现状 | 通道 |
|---|---|---|
| 用户明确教导 | **无专属标记** | 与闲聊同路（curiosity_auto + taught_by_user=True） |
| 用户随口表达 | EXPLICIT_STATEMENT_PATTERNS（self_model.py:50-56 正则"我喜欢/我相信…"）命中 → source=explicit_statement（仅自我模型候选判定用） | process_turn |
| 系统观察 | experience.py 路径 single/multiple_experiences | 抽取漏斗 |
| 系统推断 | llm_inference（反思候选） | 反思审批 |
| 主管线 | `_auto_consolidate` 全部 `curiosity_auto`（app.py:5931；注释明示"人工审核门槛已屏蔽：agent 代管对话模式"） | 一刀切 |

### 2.4 最小修改方案（修正版，避免字段膨胀）
不新增 source 枚举值。两处小改：
1. **teaching_intent 字段化**：`app.py:5931` 调用前，若用户文本命中 EXPLICIT_STATEMENT_PATTERNS 且含教学语境（"告诉你/记住/这是/其实"等模式表），沉淀节点记 `extra_attrs["teaching_intent"]=True`——**替代**盲目 `taught_by_user=True`。taught_by_user 字段保留但只对 teaching_intent 节点置位（向后兼容旧图）。
2. 随口沉淀不再标记 taught_by_user（去掉 w_scale 联动）。
消费风险：grep 确认 taught_by_user 无逻辑消费 → 改动零破坏。验收：新节点抽查 + 老图不变。回滚：恢复 `w_scale>=1` 一行。

## 3. P1-1 复核：情绪线索回忆排序（**建议撤回**）

- 引发边（事件→情绪）`relation_category="causal_relation"`（self_graph.py:303）。
- **`_hebbian` 类别白名单默认 `[semantic_relation, emotional_relation]`**（diffusion_engine.py:290-291 附近，config.hebbian.categories）——**causal 边不在白名单，永不被 Hebbian 强化**。
- `inject_emotion` 创建引发边后无 `observe()` 调用（幂等守卫直接跳过已存在边）。
- **结论：引发边权重恒为创建常数 0.7，没有"情绪关联强度"的演化语义。** 旧路线图 P1-1"排序加边权维度"的依据不成立，**撤回**。
- 现排序 `(激活, last_access)` 中唯一有演化语义的是激活（扩散余温=被想起频率）——维持现状合理。
- 若未来需要真实"情绪关联强度"：给引发边开 observe 通道（每次共振命中对既有边 observe）→ 独立命中次数成为强度——**这是机制改动，属 P2 设计**，不是 P1 参数活。P1-1 原槽位由下述替代填充：**M2 排序键加"边级 n_observations"**（若先做了 observe 通道）或维持现状（默认）。

## 4. 表达漏斗取证（真实日志，2026-11-04 21:33 ~ 11-05 00:13）

### 4.1 关键更正：旧叙事"10/4118=99.76% 思绪被压制"**错误**
4118（今 4383）是**评估次数**，不是念头数。取证：

| 指标 | 真实值 |
|---|---|
| express_eval 总次数 | 4,383 |
| **独立 CI（念头）数** | **11** |
| 每 CI 评估次数 | 13 ~ 639（均值 ≈400）——同一念头存活数百拍每拍重评 |
| verdict 分布 | suppress/duplicate_recent 3001；defer/eligibility_no_evidence 715；defer/hub_only_basis 625；defer/below_bar 31；**express 11** |
| 放行 CI 明细 | 9 个 CI 全部 communication/statement_bar_met；最多 1 CI 放行 2 次 |
| **suppress→express 转化率** | **7/7（100%）**——曾被压的念头全部最终放行 |
| defer→express | 3/5；**defer 后永久 suppress = 0** |
| 高分被压（score≥bar 未放行） | 3,658 条：duplicate_recent 2,944（同材料防重发=正确行为）+ eligibility 714（无证据 defer=正确行为） |
| 抑制项 | stance_silence 3,758（≤0.1 弱项）+ cooldown_floor 88 |
| evidence 分布 | episodic 3,029 / none 1,340 / episodic+concept_hot 14 |

### 4.2 逐问回答
1. 独立念头：**11 个/日**。
2. 状态分布（runtime_graph.json）：expressed 13 / discarded 22（持久图累计）。
3. defer（1,371）与重复评估（3,001 duplicate）分开统计如上；冷却 floor 仅 88 次。
4. **暂缓后重现比例**：曾 defer 的 5 个 CI 中 3 个后来放行（60%）；曾 suppress 的 7 个 100% 放行。
5. 最终放弃 vs 暂缓：discarded 的 8 个触发口（衰减/stale_defer/grounding_miss≥3/残句≥3/回声/NO_SPEAK/幻觉/反刍≥2）——放弃是真放弃（终态）；暂缓的念头活着。
6. **"值得表达但长期出不去"的念头：0 个**（无冤狱）。
7. 规则评估：duplicate_recent（同材料别发两遍）与 hub_only（纯枢纽不出声）**确实避免了重复打扰**；**没有发现过度抑制自然表达的规则**——真正的结构问题在别处：
   - **瓶颈在形成侧**：11 念头/日（form 门槛+证据项），不是表达闸太严。
   - **非沟通类零放行**：9 个放行 CI 全是 communication；exploration/reflection/假设类从未过 bar——"思考成话"的结构缺口（能力地图 5.9）在数据上确认。
   - 效率疑点（非缺陷）：每 CI 均值 400 拍重评——但全部数字闸在 pre-LLM（duplicate/hub/eligibility 共 4,341 次零 LLM 成本），LLM 只被 ~42 次评估触发。漏斗省 LLM 的设计有效。

### 4.3 取证结论
表达漏斗**没有冤狱，也基本没有浪费**。若要"更自然的表达"，正确杠杆不是放宽闸（闸在干正确的事），而是：①提高念头形成质量与多样性（形成侧）；②为非沟通类设计合适的表达路径（bar/资格证据项按 kind 分型）——均属后续任务书范围，本轮不动。

## 5. 与旧报告的差异清单（以本文件为准）
- **A**：`process_reflection_candidates` 的 pending 实际会写图（旧注释与旧路线图假设"pending 不落图"均不成立）。
- **B**：引发边权重无演化语义（hebbian 白名单不含 causal）——P1-1 原方案撤回。
- **C**：`chat_inference` 非合法 source（旧路线图 P0-2 误用）；且 taught_by_user 是 w_scale 副产品、无消费——方案改为 teaching_intent 字段。
- **D**："99.76% 思绪被压"叙事更正为"11 念头/日、100% 有出路、瓶颈在形成侧"。
