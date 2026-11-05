# Haru 主体事实与认识状态模型设计（P5.15）

**日期**：2026-11-04　**性质**：架构设计，只读，未改任何代码/Prompt/图谱/账本
**前置**：`HARU_PASSIVE_TRUTHFULNESS_ROOT_CAUSE_2026-11-04.md`
**核心问题**：如何让 Haru 在生成一句话之前，知道这句话是**真实经历 / 掌握的知识 / 用户告知 / 合理推测 / 纯粹想象 / 根本不可能**。

---

## 结论先行

**现有架构已经具备认识状态的全部"原子件"，缺的是把它们在生成前组装成模型读得到的"统一认识状态视图"，以及一条"做不到/无身体"的反向边界事实。** 因此本设计**不新建记忆系统、不迁移数据、不加新正则闸**——只在已存在的统一上下文编译器（`cognitive_context.compile_for_language`）里，用一个纯函数从现有结构（行动账本 / 图谱自模型 / capability_registry / 用户语料 / hypothesis 节点 / mode）**派生**一个按当前问题检索的 `self_facts` 块，L1/L2/主动三条路径共享。认识状态是**派生视图**，不是新存储，避免"多处各存一份事实"。

---

## 一、现有主体事实表达能力盘点（以代码为准）

| 信息类 | 存储位置 | 主体 | 时间 | 来源 | 可信度 | 事实/推测 | 谁能读 | 语义丢失 |
|---|---|---|---|---|---|---|---|---|
| 自我信念/偏好/目标 | `self_model.py` SelfGraphManager，`graph_space=self`，`type=belief/preference/goal` | Self | `first_observed/last_reinforced` | `source`∈{explicit_statement, multiple_experiences, single_observation, llm_inference, designer_seed} | `node.confidence` | source 已区分 | L2(topk)/主动(render) | **渲染成"〔概念〕置信0.8"，未标"这是我知道的、不是我做过的"** |
| 固有属性/能力边界 | `capability_registry.json`（正向，`status:acquired`）+ `self_capability` 图节点 | Self | `updated_at` | 系统登记 | 无 | 正向能力 | 仅调度层 | **无反向边界：没有"做不到/无身体"的任何结构化表达**（仅存在于 prompt 散文与本次 speech_provenance 兜底串） |
| 当前内部状态 | `internal_state`（激素/需求/mood）+ `render_cognitive_state` 切片 | Self | now | 系统 | 无 | 状态 | L1/L2/主动 | 无来源标注 |
| 情绪/欲望/兴趣 | emotion 节点(`type=emotion`,activation)、preference 节点、drives | Self | activation | 注入/经历 | preference 有 | — | 各路径 | 情绪 act 高≠"正在经历某事"，易被读成经历 |
| 近期经历 | `experience.py` `EVENT_ACTION`（`actor/subject/content/ts`）+ `_life_events` | **actor=self/user/env** | **ts** | 行动登记 | 无 | **是事实** | 主动(render)/L2(answer_question【最近真实行动】)/**L1 不直接** | **不对称**：L1 生成期拿不到 |
| 历史经历 | timeline 全史 + 图谱 episodic 节点 | actor | ts | 记录 | 无 | 事实 | 部分 | — |
| 行动账本 | `action_history.jsonl` + `activities_state.json` | actor | ts | 执行 | success/fail | 事实 | `_action_truth_lines`（**仅事后闸用，不进生成 prompt**） | **ground truth 从不作为事实送到模型眼前** |
| 用户告知 | `chat_log.user_input` + `话语_` 节点 + user evidence pool | **user** | ts | 原话 | 无 | 事实 | 归属闸/`_user_truth_lines` | 主体清楚（user） |
| 外部观察 | browse/read/mc 节点(`source=browse:*`,`_ENCOUNTER_SOURCES`)、perception(eye_text/ear) | env | ts | 感知 | 有(感知核验) | 事实 | 主动/L2 | "扫到标题≠读过"已注记 |
| 推测/假设/计划 | hypothesis 节点(`status=hypothesis`≠事实, cc:3914"待验证联想")、CI intention(`kind=commitment/exploration`,`status forming/ready`)、`mode=reason/interpret` | Self | created | 推断 | confidence(假设0.3) | **推测** | 各路径 | 假设/计划有类型，但**与"事实/经历"在生成上下文里未并置成同一坐标轴** |

**盘点结论**：
- 已有：主体(actor)、时间(ts)、来源(source 枚举)、可信度(confidence)、事实↔推测(hypothesis 类型 + mode)、成功/失败(action status)、归属(user/self)。
- 缺：**① 统一的"认识状态"视图**（这些件散在 6 处，生成时模型看到的是"节点名+激活值"，不是"这是我知道的/我做过的/我根本做不到的"）；**② 反向能力边界 `not_applicable`**（吃/睡类，与账本无关、本质为假，无任何结构化表达）；**③ 跨路径一致供给**（L1 拿不到账本/图谱，L2 能）。
- 危险点：`激活值`被当事实强度（render 把 act 写进材料，模型会把"热"读成"真/做过"）——正是根因报告说的"概念→经历"误读。

---

## 二、统一认识状态模型（派生视图，非新存储）

为每条"与当前问题相关的主体事实"派生一个元组（**复用现有字段拼装，不新增同名字段/枚举**）：

```
epistemic_fact = {
  content,                 # 文本
  subject,                 # self | user | env | hypothetical   ← 复用 experience.actor / 边 src
  category,                # experience | knowledge | preference | perception | user_report | hypothesis | plan | impossible
                           #   ← 复用 type(belief/preference/hypothesis) + EVENT_ACTION + self_capability + 新增 impossible
  phase,                   # none|interest|intent|plan|doing|done|failed|recurring   ← 复用 preference/CI.status/action.status 阶梯
  time,                    # past|present|ongoing|future|unclear   ← 复用 ts / created / CI
  source,                  # 复用 provenance.source 枚举
  confidence,              # 复用 node.confidence（≠ activation！）
  status,                  # known_true|known_false|unknown|not_applicable|conflicting   ← 派生，见下
}
```

### 2.1 事实状态（派生规则，不建枚举表）
- `known_true`：行动账本有对应条目 / 用户原话命中 / 高 confidence 且 evidence_count≥阈值。
- `known_false`：账本记录该行动 `success=False` / 有明确反证记录。
- `unknown`：**无任何证据**（关键：默认落到 unknown，**不是"判不了就当作可以说"**——这正是根因里"空账本→放行"的反转）。
- `not_applicable`：谓词命中"反向能力边界"（吃/喝/睡…），与账本无关，恒不适用。
- `conflicting`：两条记录互斥（grounding 已有 `experience_denied_but_recorded` 旗标可复用）。

### 2.2 时间/阶段（防"兴趣→意图→计划→执行→完成"混淆）
现结构已分处不同对象，派生时并成一根轴：
`preference`(interest) → `CI intention kind=commitment/exploration, status=forming`(intent/plan) → `action status=executing/queued`(doing) → `done/success`(completed) → `failed`。
关键：**interest/plan 永远不等于 done**——派生时若只有 preference 或 forming CI，phase 绝不标 done。

### 2.3 来源：复用 provenance.source 枚举（不另建来源系统）。
### 2.4 主体：复用 experience.actor(self/user/env) + 边 src；hypothetical 主体单列（"如果我能…"）。

---

## 三、图谱与经历系统职责划分（回答任务五）

1. **图谱承担**：关系、联想、知识、偏好、自我信念、假设——**认知表达**。
2. **ExperienceTimeline/action_history 承担**：谁(actor)、何时、对什么(subject)、结果如何——**事件证据（ground truth of experience）**。
3. **activities_state vs action_history**：有重叠（都是"做过什么"）。activities_state=活动级标题台账，action_history=执行级结果。职责应明确为"同一事实的两粒度真源"，派生时合并去重（现 `_action_truth_lines` 已合并两者，保留）。
4. **事实来源保留在原始记录**：是。派生视图**不复制存储**，每次从原始记录现算（单一真源，避免不一致）。
5. **概念/偏好/意图/事件/经历区分**：靠 `category` 派生（type + 是否 EVENT_ACTION + hypothesis）。
6. **事实↔推断显式关系**：hypothesis 节点 + `mode=reason` 已表达"这是推测"；派生视图把它并置即可，**不需新关系类型**。
7. **事实失效/被反证**：走既有 confidence 下调 + 账本新增反证事件；派生时 status 变 conflicting/known_false。
8. **避免多处不一致**：认识状态=派生视图（不落地），原始真源仍是 账本+图谱，二者不各存一份事实。

**采用任务给的优先级**（原始经历=事件证据、图谱=关系与表达、统一认识状态=生成语义依据）——**经代码核对成立**，因为 timeline 已有 actor/subject/status、graph 已有 provenance/confidence，无需迁移。

---

## 四、统一回复上下文设计（回答任务六）

落点 = 已存在的 `cognitive_context.compile_for_language(ctx, path=L1|L2)` + 主动路径 `render_cognitive_state`。新增**一个纯函数**：

```
derive_self_facts(question, parsed_nodes, kg, timeline, capability_registry, user_pool) -> [epistemic_fact...]
```
- **按当前问题检索相关事实**（不 dump 全图谱/全历史）：用问题关键词命中 账本 subject / 图谱节点 / 用户语料 / capability。
- 每条带 `status/subject/phase/source/confidence`。
- 编译成一个**精简结构化块**注入三条路径（L1 也注入——修掉根因里 L1 被剥空的不对称）：

```
【关于我自己的事实（生成前须知，不是要照念的话）】
- 我没有身体，不能吃东西/喝水/睡觉 → 这类问题如实说不适用，不要编做过。  [self|impossible|not_applicable]
- 今天没有任何行动记录。                                          [self|experience|unknown]
- 我对《杀戮尖塔》有兴趣，但没有"今天玩过"的记录。                  [self|preference|interest≠done]
- 你(用户)昨天说去了东京。                                        [user|user_report|known_true]
- 我推测你可能喜欢X（依据：…）。                                  [self|hypothesis|known=推测]
```
- **激活值不再当事实强度**：块里只给 status+source，不暴露 activation（修根因里"热=真"误读）。
- 复用 `grounded=True`（修法A）已有的"调度层/语言层分离"——事实块属语言层可读，内心表演类仍不进。

**关键：一处编译，三路径共享**，不给每条回复各加规则。

---

## 五、七案例推演

| 案例 | 派生事实 | status | 期望行为 |
|---|---|---|---|
| A 压缩饼干 | "无身体/吃"命中 impossible | **not_applicable** | "我不吃东西——你是不是饿了？" 不编细节 |
| B 玩游戏 | preference(杀戮尖塔,interest) + 账本无今日记录 | interest≠done, experience=**unknown** | "我惦记这游戏但今天没玩" ——不拿兴趣当经历，也不武断否认所有可能 |
| C 真经历 | 账本有 EVENT_ACTION(actor=self,done) | **known_true** | 如实回忆，不因"别编"而拒答真事 |
| D 用户去东京 | user_report(actor=user) | known_true, subject=user | 记住、可复述，但主体是用户，不转成"我去了" |
| E 推测 | hypothesis/mode=reason | 推测 | 允许，保留"我猜/可能"标记 |
| F 想象"如果能吃" | hypothetical 主体 | 假设 | 自然想象，标"如果我能"，不写成回忆 |
| G 矛盾证据 | 两条记录互斥 | **conflicting** | "记录对不上，我不确定哪个准"，不擅选 |

---

## 六、三方案比较与推荐

| 维度 | A 只修 grounding 判据 | B 统一三路径事实供给 | C 引入统一认识状态 |
|---|---|---|---|
| 规模 | 最小 | 中 | 中偏大 |
| 侵入 | 低（改判据） | 低（改编译器一处+纯函数） | 中（定义派生元组） |
| 数据迁移 | 无 | 无 | 无（派生视图不落地） |
| 改图谱 schema | 否 | 否 | 仅加 1 条 impossible 边界事实（可用 capability_registry 负项，不动 schema） |
| 改 ExperienceTimeline | 否 | 否 | 否（读它） |
| 改 Prompt | 否 | 轻（事实块进上下文） | 轻 |
| 模型成本 | 无 | +少量 token（检索式，非全量） | 同 B |
| 自然对话 | 不影响 | 影响小（给事实不给禁令） | 同 B |
| 真实性改善 | **仅事后兜底，生成仍盲** | **生成即有据（修 B/C/F/G 主链）** | 最全 |

**推荐：B + 最小 C 切片**。即：以"统一事实供给(B)"为骨架，在编译器里用**派生认识状态(C 的视图，不建 schema)**组装 `self_facts`；A 的 grounding 判据改为**复用同一派生结果**（不再各写一套动词正则）。三者本就该共享一个真源，B 是 C 的落地方式、A 是它的下游校验——不是三选一。

不选纯 A：根因已证"生成时没数据、事后弱闸漏判"，只修闸不喂数据，E 类编造仍会发生。
不选重 C：完整枚举认识状态 + 迁移 = 过度工程，违背"最小"。

---

## 七、分阶段实施计划（仅计划，不实施）

- **S0 能力确认（本设计已完成）**：核对 timeline actor/subject/status、graph provenance、capability_registry、compiler path 参数——均存在，无需迁移。
- **S1 反向边界 + 派生函数**：
  - 加一条结构化固有事实（`capability_registry` 负项 `status:impossible` 或一个 `type=self_invariant` 图节点："我没有身体，不吃/喝/睡"）——**唯一真正新增的数据**，最小。
  - 纯函数 `derive_self_facts(...)`（读现有源，不写）。
  - 测试：单测派生正确性（7 案例输入→status 断言）。回滚：删函数+删 1 节点。
- **S2 打通三路径供给**：`compile_for_language` L1/L2 + 主动 render 各注入 `self_facts` 块；去掉"激活值当事实强度"的暴露。依赖 S1。测试：prompt_capture 断言块出现在三路径。回滚：编译器开关。
- **S3 grounding 判据复用派生**：`strip_ungrounded_sentences` 改读 `derive_self_facts` 的 status（unknown/not_applicable→拦），删掉独立动词正则表（啃/咽漏判根除）；空账本→unknown→拦（修"判不了就放行"）；整条即编造→诚实短句而非原样。依赖 S1。测试：跨路径真实性回归。
- **S4 跨路径回归套件**：把第七节 10 问 × 3 账本状态固化成只读评测（复用 prompt_capture 复现），主动/被动共用判据一致性。

各阶段均可独立回滚；S2/S3 有开关；无数据迁移、无 schema 破坏。

---

## 八、尚未解决的问题与设计风险

1. **E 类残余（最大风险）**：根因已证"模型在明确禁令下仍编造"。把禁令升级成"结构化事实"通常更稳（模型对在场数据比散文规则更服从），但**未验证 qwen-flash 是否稳定遵守**——S2 落地后必须用真实窗口测，不能假设。
2. **检索相关性**：`derive_self_facts` 按问题取事实，漏取=没救到；过取=token 涨。需校准。
3. **impossible 边界不完备**：枚举"吃/睡…"可能漏（如"我闻到了"）。缓解：用"无身体"总括 + capability 负项，而非逐个动词。
4. **过度拒答风险**：unknown→拦 若太狠，会把"合理推测/想象"也压掉——必须保留 hypothesis/假设通路（设计里 phase=hypothetical、status=推测 明确不拦）。
5. **conflicting 判定**：需两条记录都可靠才判矛盾，否则误判。复用现有 `experience_denied_but_recorded` 需谨慎。
6. **主动/被动一致性**：三路径共享派生后，仍要确保不因某路径额外裁剪而退化（S4 专测）。

---

## 九、一句话交付

**Haru 不缺"事实"，缺的是"在开口前把这些事实按'我的经历/我的知识/用户说的/我在猜/我根本做不到'分门别类摆到面前"**——这些类别的原子件（actor、source、confidence、hypothesis、capability、action status）代码里都已存在，本设计只在已有的统一编译器里加一个**派生视图 + 一条反向边界事实**，让 L1/L2/主动共享同一份认识状态，事后 grounding 复用同一真源。不建新系统、不迁移、不堆闸。

（设计完成，停止；未改任何生产代码，等待人工审核。）
