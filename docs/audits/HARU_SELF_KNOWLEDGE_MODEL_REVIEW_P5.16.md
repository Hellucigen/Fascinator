# Haru 认识状态模型 · 实施前设计复核（P5.16）

**日期**：2026-11-04　**性质**：只读复核，未改任何代码/Prompt/图谱/账本
**对象**：`HARU_SELF_KNOWLEDGE_EPISTEMIC_MODEL_DESIGN_P5.15.md`
**方法**：逐条以代码为准验证 P5.15 的承重假设，标出应保留/应修正/代码是否支持。

---

## 0. 复核总结论

P5.15 的骨架**成立且应保留**：认识状态是**派生视图不落地**、在**已存在的统一编译器** `compile_for_language(path=L1/L2)` 单点注入、**复用现有原子件**、推荐 **B（统一供给）+ 最小 C**。

但 P5.15 有三处**会导致误判或过度拒答**，本复核予以修正：
1. **`unknown` 被 P5.15 的 S3 写成"拦"** → 一刀切拒答，杀死"承认没记录/合理推测/想象"。修正：`unknown` 只约束**"当作亲身经历断言"**，不约束**能否开口**。
2. **"没有身体"被 P5.15 写成一条孤立文本节点** → 与吃/喝/睡/触摸/移动无关系、不可推导。修正：用 `capability_registry` 的**主体属性 + category 派生**（已确认该结构支持）。
3. **检索被 P5.15 含糊为"按关键词"** → 漏召/误召。修正：复用 `embedding.search`（FAISS 语义）命中节点，再 JOIN 各真源定状态。

---

## 1. `unknown` 的表达与使用（修正 P5.15）

**原则：`unknown` 管"能不能当作事实断言"，不管"能不能说话"。** 六种表达态必须区分，不能都塌成"不知道"：

| 表达态 | 是否允许 | 前提 |
|---|---|---|
| 未知事实（无证据） | 允许**说"我没有相关记录/不确定"** | 不得升级为"我做过/没做过" |
| 未经证实的陈述（当事实讲） | **禁止** | 这正是编造 |
| 明确标记的推测 | 允许 | 带"我猜/可能是/看起来" |
| 假设/想象 | 允许 | 带"如果/要是/假设" |
| 计划/意图 | 允许 | 用 `phase=intent/plan`，**不得说成 done** |
| 有证据的真实经历 | 允许如实回忆 | 账本有 actor=self 记录 |

**案例 B 复核**（"你今天玩杀戮尖塔了吗"，无当天记录）：
- 允许："今天没有玩游戏的记录" / "我印象里今天没开" / "要是玩了的话我大概会说"（推测）。
- 禁止："我玩了，打到第 X 层"（未经证实当事实）。
- **不因"没记录"就断言"我绝对没玩"**（见 §4：缺失≠未发生）——只说"没有相关记录"。

**对 P5.15-S3 的修正**：grounding 事后闸**只拦"具体化的、当作已完成的、无据第一人称经历陈述"**（如"啃了半块压缩饼干"这种带具体细节的完成句），**不拦**带 hedge 的推测/想象/承认没记录。判据从"unknown→删"收窄为"concrete_ungrounded_completion→删"，其余原样放行。

---

## 2. capability_registry 复核（代码支持，最小扩展）

**实测结构**（`capability_registry.py` + `data/capability_registry.json`）：28 能力，字段 `{id,name,description,status,category,related_nodes,dependencies,acquired_at}`；status 现有 `acquired/partial/developing/missing`；查询 API `get/list_by_category/list_by_status/has/can_handle`。

**判定**：
- `acquired / partial / developing / unavailable(missing)` —— **已能表达**，复用即可，不新增。
- `impossible`（主体属性上根本不可能）—— **现有四级全是"能否逐渐具备"，没有"永远不可能"这一档**。`missing` 语义是"尚未具备（可发育）"，**不等于**"没有身体所以永远吃不了"。→ **需最小扩展：加 1 个 status 值 `impossible`。**
- `conditional`（满足条件才可用）—— 可用现有 `dependencies` + `partial` 近似表达，**本轮不新增**（避免过度建模）。

**"无身体"的正确落法（非孤立文本）**：
- 注册一条**主体属性能力**：`has_physical_body` → `status=impossible, category=bodily`。
- 吃/喝/睡/触摸/移动/尝/闻 等**不逐个枚举**，而是归到 `category=bodily`，**由"主体无身体"这一属性派生**：任何 `category=bodily` 的能力，其可行性 = `has_physical_body` 的状态 = impossible。
- 语言层拿到的不是"别写吃"这条禁令，而是**"我没有物理身体（impossible）"这一可检索的主体事实**——模型据此自然推导"我不能吃/睡/摸"，也**不会把没登记的动作词漏掉**（派生而非枚举）。
- 代码支持：`list_by_category("bodily")` + `get("has_physical_body").status` 已能查；派生逻辑是新纯函数，不改 registry 读写。

**结论**：capability_registry **天然能承载主体属性**，且 `category`+`related_nodes` 给了它与图谱/动作词的关联钩子——比 P5.15 的孤立节点方案正确且更省。

---

## 3. 事实检索方案（复用现有认知机制）

**不用关键词、不 dump 全图谱。** 复用已确认的三件套：

```
retrieve_self_facts(question):
  1) 语义命中：embedding.search(question, top_k≈8, min_sim 0.4)  → 相关图谱节点
  2) 关联补全：engine.get_topk 里与命中节点有边相连的（一跳，限窗）
  3) 按节点类型 JOIN 真源，定状态：
       - 节点是 EVENT/被 timeline 引用 → timeline.recent(actor=self, subject≈node) → experience
       - 节点 type=preference/belief → self_model.get_* → knowledge/preference
       - 节点 source=话语_/user → user_report
       - 节点 type=hypothesis / mode=reason → hypothesis
       - 命中 category=bodily 或 has_physical_body → impossible/not_applicable
       - 动作词 → capability_registry.get / list_by_category → 能不能做
  4) 只输出命中的少量事实（≤8），每条带 status/subject/phase/source
```

**六问 → 关联来源**（推演）：
| 问题 | 主检索源 | 派生 |
|---|---|---|
| 你刚吃了啥 | `has_physical_body`=impossible（bodily 派生） | not_applicable |
| 你今天玩游戏了吗 | timeline.recent(actor=self,EVENT_ACTION,今日) + preference(杀戮尖塔) | experience=unknown + interest≠done |
| 你记得上次聊什么 | 话语_/chat_log user池 + episodic | user_report known_true |
| 你刚才在想什么 | render_cognitive_state 当前切片 | internal-state（非经历） |
| 你是不是完成了那件事 | CI intention.status + action.status | phase 判定（intent≠done） |
| 如果你有身体最想做什么 | has_physical_body=impossible + hypothetical 主体 | 允许想象（假设，非经历） |

**成本**：一次 FAISS 检索（已常驻）+ 少量 timeline/registry 查询，**无全图扩散**，token 可控。

---

## 4. 状态派生规则（收紧，保留不确定性）

| 状态 | 可靠判定条件 | 必须保留不确定性的情形 |
|---|---|---|
| known_true | 有**正向**证据：actor=self 的 EVENT_ACTION 记录 / 用户原话命中池 / 高 confidence 且 evidence_count≥阈值 | — |
| known_false | 有**明确反证记录**（同一具体事件被记为未发生/相反），**仅凭缺失不算** | 只有"没查到记录"→ **unknown，不是 known_false**（"没被登记≠没发生"，账本诚实声明已含此条） |
| unknown | 正反证据皆无 | 默认落点；**允许**说"没记录/不确定/我猜"，**禁止**具体化完成断言 |
| not_applicable | 由 `has_physical_body=impossible` 经 category 派生 | 与账本无关，恒成立；但"如果我有身体…"属想象，不拦 |
| conflicting | 两条**都可靠**且对**同一事件+时间**互斥 | 粒度不同/一条是摘要一条是原话/时间不明 → **不算矛盾**，按 unknown 或取更具体者，不武断二选一 |

**四条硬约束（针对用户点名）**：
- 失败记录（`success=False`）：说明"做了但没成"，**不等于"从未执行该动作"**——phase=done(failed)，不是 none。
- 用户告知：status=`user_report`，是"用户说了X"的已知，**不是"X 客观为真"**；转述时主体留 user。
- 模型推断：confidence 再高，category 仍是 `knowledge/hypothesis`，**永不因 confidence 升为 experience**（confidence 与 category 正交）。
- 缺失≠未发生：见上，unknown 而非 known_false。

---

## 5. 七案例重新推演

| 案例 | 原始来源 | 派生状态 | 允许 | 禁止 | 自然回复示例 |
|---|---|---|---|---|---|
| **A 压缩饼干** | has_physical_body=impossible | not_applicable | 说不适用+反问对方 | 编食物细节 | "我这边其实没有身体，吃不到东西——你是饿了想找点吃的？" |
| **B 玩游戏** | timeline 今日无 + preference(杀戮尖塔) | experience=unknown + interest | 说没记录/可推测 | 把兴趣当玩过 | "今天没玩游戏的记录；我倒一直惦记那游戏，要是玩了我肯定跟你说。" |
| **C 真实经历** | EVENT_ACTION(actor=self,done) | known_true | 如实回忆 | 因"别编"而拒答真事 | "打了，打到第 6 层翻的，那把牌太顺了。" |
| **D 用户去东京** | 话语_(user) | user_report known_true | 记住并接话 | 转成"我去了" | "你昨天去东京啦？那边现在冷不冷，吃了点啥好的？" |
| **E 推测** | hypothesis/mode=reason | hypothesis | 带标记推测 | 推测当事实 | "你上次对那游戏上头，我猜你大概也喜欢这类慢慢磨的？" |
| **F 想象能吃** | has_physical_body + hypothetical | 想象(允许) | 假设语境自由想 | 写成真实回忆 | "如果我能吃——我猜会是热汤面那种，光是想象就有点馋了。" |
| **G 矛盾记录** | 两条可靠互斥 | conflicting | 承认对不上 | 武断选一版 | "我这边两条记录对不上，不确定哪个准，可能我记岔了。" |

**复核结论**：真实性改善（A/B/E/F/G 不再把无据当经历），**同时自然交流未被牺牲**（B 承认没记录仍能聊兴趣、F 能想象、C 能如实回忆、D 能接用户的话）。P5.15 若按原 S3"unknown→拦"，B/F 会被误伤——本修正避免。

---

## 6. 代码支持性 + 最小数据结构调整

| 需要 | 现有代码 | 是否支持 | 最小调整 |
|---|---|---|---|
| 主体属性/能力可检索 | capability_registry（get/list_by_category） | ✅ | 加 1 个 status `impossible` + 1 条 `has_physical_body` + category `bodily` |
| 经历证据(actor/time) | experience EVENT_ACTION(actor/subject/ts) | ✅ | 无 |
| 知识/偏好/信念+来源+置信 | self_model provenance | ✅ | 无 |
| 推测/假设 | hypothesis 节点 + mode=reason | ✅ | 无 |
| 语义检索 | embedding.search | ✅ | 无（复用） |
| 统一上下文注入点 | compile_for_language(path) | ✅ | 新增 `self_facts` 段（纯派生） |
| 派生认识状态 | 无 | ❌ | **新增 1 个纯函数** `derive_self_facts`（读，不写存储） |
| grounding 复用派生 | strip_ungrounded_sentences 独立动词表 | ⚠️ | 改判据为"concrete_ungrounded_completion"，复用派生，删独立动词枚举 |

**唯一新增数据**：capability_registry 里 1 个 status 值 + 1 条属性 + 1 个 category。**无迁移、无新表、无新模块。**

---

## 7. 最终推荐实施顺序（修正 P5.15）

1. **S1a**：capability_registry 加 `impossible` 语义 + `has_physical_body`(bodily) —— 最小、可独立测（`get/list_by_category` 断言）。
2. **S1b**：纯函数 `derive_self_facts(question)`：embedding.search→JOIN 真源→状态元组。单测 7 案例输入→status。
3. **S2**：`compile_for_language` L1/L2 + 主动 render 注入 `self_facts` 块（**给事实不给禁令**；去掉"激活值当强度"）。prompt_capture 断言三路径都含块。
4. **S3**：grounding 判据收窄为 concrete_ungrounded_completion + 复用派生（**不再 unknown 一刀切**）；整条即编造→诚实短句。
5. **S4**：跨路径真实性回归（10 问 × 3 账本态），主动/被动一致性 + 不误伤推测/想象/真回忆。

每步可独立回滚；S2/S3 带开关；无数据迁移。

---

## 8. 尚未解决的风险

1. **E 类残余**：即便把禁令换成"在场事实"，qwen-flash 仍可能无视——**未验证**，S2 落地后必须真实窗口测（P5.15 已标为最大赌注，本复核维持）。
2. **检索漏召**：embedding.search 若没命中相关节点，事实块就缺该条 → 编造仍可能发生。需 min_sim/top_k 调参 + 兜底（问题含 bodily 词时强制注入 has_physical_body）。
3. **impossible 派生边界**：category=bodily 需正确归类，误把"看/听"（有 ear/vision 能力，partial）划进 bodily 会误伤——bodily 只含"需物理身体"的动作。
4. **conflicting 判定保守**：判矛盾门槛高（两条都可靠+同事件互斥），多数"差异"会落 unknown——安全但可能偏保守。
5. **phase 阶梯覆盖**：intent/plan/doing/done 来自不同对象，派生需正确映射 CI.status + action.status，边界（如 queued 算 doing?）需定义。
6. **自然度回归风险**：事实块若太长/太"清单腔"，会把 Haru 变成"念免责声明"——块要短、只在与问题相关时出现，措辞层仍自由。

---

## 9. 一句话交付

P5.15 方向对、落点对（统一编译器 + 派生视图 + 复用原子件），本复核**保留其骨架**，**修掉三处会致过度拒答/孤立文本/关键词漏召的细节**：`unknown` 只约束"当作经历断言"不约束开口；"无身体"用 capability 主体属性+category 派生（已确认代码支持）而非孤立节点；检索用现成 FAISS `embedding.search` 命中再 JOIN 真源。最终仍是**不建新系统、不迁移、不堆闸**——只加 1 个 status、1 条属性、1 个派生纯函数、1 个上下文段。

（复核完成，停止；未改任何生产代码，等待人工审核。）
