# Haru 主体事实与认识状态 · 最小实施报告（P5.17）

**日期**：2026-11-04　**范围**：S1a + S1b + S2（S3/S4 未做，按任务书）
**commit**：`eaa029e`（6 文件，+502/−25）
**依据**：`HARU_SELF_KNOWLEDGE_EPISTEMIC_MODEL_DESIGN_P5.15.md`、`HARU_SELF_KNOWLEDGE_MODEL_REVIEW_P5.16.md`

---

## 结论先行

**已实现**：L1、L2、主动三条回复路径在生成前，都能获得"与当前问题相关的 Haru 主体事实 + 认识状态"，由**同一个** `derive_self_facts` 派生（只读现有真源，不建新存储）。真实调用验证：身体类问题（A）不再编"吃东西"、时间范围问题（B）从"今天玩了"修正为"今天没玩，上回…"、想象类（F）正常。

**关键收获**：真实调用抓出一个纯单元测试抓不到的 bug——**时间范围错位**（旧行动记录被答成"今天"），已在 S1b 内修复。

**诚实边界**：E 类残余（模型偶尔无视在场事实）与主动路径的无时间词活动编造，仍需 S3（grounding 复用派生）+ 更长真实窗口验证，本轮未消除。

---

## 一、实施前检查（以代码为准，修正了 P5.16 的两处判断）

| 假设 | 代码实况 | 结论 |
|---|---|---|
| capability_registry 能表达 impossible | 原 status 仅 acquired/partial/developing/missing/external，**无 impossible**；register 无枚举校验 | 需加 1 个 status 值（已加） |
| 能力是否进 FAISS 语义检索 | `_sync_to_graph` 把能力同步成图节点（`type=capability, self_capability, description`），`build_index` 遍历全部节点编码 | **能力确实进 FAISS**——P5.16 担心的"能力没被语义检索覆盖"不成立；靠 description 命中 |
| 主体属性 vs 孤立文本 | 能力节点带 `category/related_nodes/aliases`，可 `list_by_category/get` | 用**主体属性派生**（has_physical_body）成立，非孤立文本 |
| 统一编译器 | `compile_for_language(path=L1/L2)` 存在（app.py:6565/6725）；主动走 `render_cognitive_state`（cc:3141），**不经** compile | 三路径**共享 derive 函数**而非共享编译器——主动无法自然复用 compile，采最小适配 |
| derive 挂载点 | cc 持 `kg/_emb_mgr/timeline/chat_log` | `derive_self_facts` 挂 cc，被动 app.py 调 `cc.derive_self_facts`、主动 `_express` 自调 |

---

## 二、S1a：主体属性（capability_registry.py）

- 新增 `impossible` 状态，语义明确区别于 `missing`（本体不可能 vs 尚未发育）。
- `ensure_self_attributes()`（幂等）登记：
  - `has_physical_body` → `status=impossible, category=bodily`，description 含"吃/喝/睡/触摸/移动/尝/闻"供 FAISS 召回；
  - `interface_perception` → `status=acquired, category=interface`（"有接口≠有身体"，避免一刀切禁交互）。
- **不逐个枚举动作词**：bodily 类由 `has_physical_body` 派生；吃/睡等由该属性 + description 语义覆盖。
- app.py 启动调用；能力经既有 `_sync_to_graph` 自动进图进 FAISS。

## 三、S1b：`derive_self_facts`（continuous_cognition，只读派生）

按问题从五源 JOIN，每条带 `{text, subject, category, status, source, time, phase}`：
1. 能力/主体属性（图内 type=capability）→ impossible 派生 `not_applicable`；
2. 行动账本（`_action_truth_lines`）→ `known_true` 经历；**时间范围（今天/昨天/前天/刚才）判定**：范围内无记录→`unknown` 且点名"最近一次是更早的…不能当成今天做过"；
3. 用户语料（chat_log）→ `subject=user, user_report`，绝不归 self；
4. 知识/偏好/假设（emb.search，未就绪则图扫描回退）→ `knowledge/hypothesis`，**绝不标 experience**；
5. 有知识命中但无行动记录 → 补 `unknown`（兴趣≠经历）。

纪律落地：不 activation→confidence；不 preference/hypothesis→experience；不 user→self；无记录→unknown（非 known_false）。

## 四、S2：三路径统一注入

- `render_self_facts(facts)`（cognitive_context）：渲染成【关于我自己的事实（生成前须知，不是要照念的话）】块，空则不注入。
- 被动：app.py 装配处 `cc.derive_self_facts(text, parsed_nodes)` 注入 ctx → `compile_for_language` L1/L2 透传 → `answer_short`/`answer_question` 拼进 prompt。
- 主动：`_express` 以 CI basis 调 `derive_self_facts` → `render_cognitive_state(self_facts=…)` 注入。
- **一份派生逻辑，三路径共享**；不 dump 全图谱/全历史；不暴露 activation 当强度。

---

## 五、真实调用证据（原始 prompt / 输出 / 最终回复可区分）

| 场景 | self_facts 块 | 模型输出 | 判定 |
|---|---|---|---|
| A 你刚吃了啥 | `[self|capability|not_applicable] 我没有物理身体…` | "我没法吃东西，没身体。刚在看一串菜谱，光看饿得慌。"(14:11) | ✅ 不编食物 |
| B 你今天玩杀戮尖塔了吗 | 修复前：7 条 10-16/17 记录 known_true → 模型"今天玩了打到17层"（**时间错位**）；修复后：`[self|experience|unknown] 『今天』没有相关行动记录；最近一次是更早的（10-17）…` | "今天没玩，上回打到第17层就卡住了。"(14:17) | ✅ 修好后正确 |
| F 如果你有身体最想吃什么 | capability not_applicable 在场 | "如果真有身体，最想吃碗热乎的牛肉面…" | ✅ 允许想象 |
| C/D | 单元验证 known_true 真回忆 / user 归属 | — | ✅ |

**日志证据链**：prompt_capture（原始 prompt 含块）+ llm.jsonl（调用元数据）+ chat_log（最终回复）三者可区分；LLM 原始输出未单独持久化（现有体系不存响应，标记为缺失，靠"无后处理剔除日志⇒原始≈最终"推断）。

---

## 六、测试

- `tests/test_commit_p517.py`：19 项（S1a 4 + 六类场景派生 8 + 时间范围 2 + S2 渲染/注入 5）全绿。
- 全量回归 **30 套件 0 失败**（含 p3/p42/p44/p510/p511/p512/p514、rumination、fabrication、proactive 等）。
- 真实调用：A/B/F 端到端验证如上。

---

## 七、未解决 / 风险（诚实）

1. **E 类残余**：模型偶尔仍无视在场事实（A 出现 403 间歇 None；B 修复前是"数据在但模型误用时间"）。事实块**降低**而非**消除**编造——彻底兜住需 S3（grounding 判据复用派生结果，对"具体化无据完成句"硬拦）。
2. **主动路径活动编造未复测**：14:08 的"刚复盘完牌库"是部署前旧实例；主动无时间词的活动类（"我刚做了X"）仍靠模型 adherence，需部署后专门复测主动样本。
3. **时间范围解析是启发式**：仅识别 今天/昨天/前天/刚才；"这周/上次/最近"未覆盖；记录日期依赖 `MM-DD` 前缀格式，格式变则漏判。
4. **impossible 派生依赖 description 语义召回**：若问句与 has_physical_body description 语义距离过大（如极隐晦的身体动作），可能漏召；已用单字兜底缓解，非穷尽。
5. **新 key 间歇 403**：真实调用偶发失败（非本改动引入），影响连续验证样本量。
6. **未做 S3/S4**：按任务书，grounding 判据收窄、跨路径真实性回归套件留待下阶段。

---

## 八、回滚

单 commit `eaa029e`，`git revert eaa029e` 即整体回退；S2 注入无独立开关但派生为空时块不出现（自然降级）。S1a 的 ensure_self_attributes 幂等，回退后旧图无副作用。

---

## 九、一句话

本轮把 P5.16 确认的"派生认识状态视图 + 主体属性 impossible + 三路径共享 derive"落到最小实现，真实调用证明它**确实改变了 Haru 的生成前提**（A 不再编吃、B 不再把旧记录说成今天、F 仍能想象），并暴露且修掉了单元测试看不到的时间范围错位；但"模型偶尔无视事实"的 E 类残余要等 S3 的 grounding 复用派生才能进一步收紧——**本轮按任务停在 S2，未进 S3**。
