# FAS_COLLABORATIVE_WORK_M51_DELIVERY_20261121.md
## Collaborator Model Validation（R-协作 M5.1）

**日期**：2026-11-21　**前置**：M5.0
**新增**：`tests/test_collab_m51_accuracy.py`（E1）/ `test_collab_m51_update.py`（E2）/ `test_collab_m51_utility.py`（E3）/ `test_collab_m51_real_ab.py`（真实 A/B 闸门默认关）
**修改**：`collab_model.py`（profile_guidance 行为通道 + rebuild 显式字段 + observed_tokens）、`taskloop_host.py`（画像→指导通道）、`app.py`（终态显式字段写回）
**模式**：Mock/离线 + 真实历史数据核对（21 会话只读）。**零真实 Token**（M5.1 未授权）。

---

## 1. M5.0 实现审计（§一）

| 审计项 | 结论 |
|---|---|
| 统计口径 | sample_n=去重任务数（processed_tasks）；evidence_count=证据节点数 |
| 任务样本去重 | task_id 键去重 ✓ |
| **独立核验证据的实际来源** | **如实记录局限**：`independent_verified` 在终态集成中实际=TaskLoop 台账核验（观测级）；真正的宿主独立跑测试只存在于 M4.1/M4.2 实验脚本。能力画像的"强证据"当前上限=台账观测级 |
| confidence 计算 | `_confidence(sample, indep)` 分档派生；全局与分类分立 ✓ |
| 身份缺失/冲突 | unknown 桶 ✓；conflicting_categories ✓ |
| **画像是否改变行为** | **审计实锤：M5.0 画像只附加描述（collaborator_ref），不改变指导/验证策略** → M5.1 修复（见 §5） |

## 2. E1 画像准确性（§二）

**方法**：事实表独立手写（不经 collab_model 接口）+ 真实会话持久化数据（58 会话中 21 个有消耗样本）只读核对。

**Part A（合成台账 10 项核对）：13/13 正确**（修正 1 处事实表手算错误后）：
- attempts=去重任务数 ✓；verified_success 只含独立核验 ✓；unresolved≠failed ✓；budget_stopped 单独计 ✓；claimed/verified 分立 ✓；guidance 两级分立 ✓；截停不入 completed_tokens ✓；单一身份实体 ✓；多节点不重复计数（10 节点→7 任务）✓；类别不合并（testing 5/environment 2）✓

**Part B（真实历史 21 会话）**：
- B1 样本数守恒 ✓；B2 observed_max=真实最大消耗 ✓；B3 全部 unresolved（无独立核验不冒充成功）✓

**E1 发现并修复的 3 个真实缺陷**：
1. rebuild 从 verdict 推导 `agent_claimed` 不可靠（历史节点无显式字段，7 任务推导 3 对 4 错）→ **终态集成写回显式字段**（agent_claimed/ledger_verified/independent_verified/guidance_present/claimed/verified）+ rebuild 缺失维度保守跳过计数（不用猜测值充数）
2. guidance 信号根本不在经验节点上（rebuild 全 0）→ 同上写回
3. **unresolved 任务的 token 消耗被 resource 统计丢弃**（真实历史 21 会话几乎全 unresolved → 资源画像差点为空）→ 新增 `observed_tokens`（全体观测消耗，不分 outcome）+ observed_avg/max

## 3. E2 连续更新（§三）

**22/22，全场景前后快照**（SNAPSHOTS 已存盘）：
- **A 连续成功**：attempts 0→4、verified 0→4 单调；分类置信度 None→very_low→low→medium（4 样本未到 high——派生纪律）；历史证据保留
- **B 成功后失败**：verified=4 保留、failed=1 增加、conflicting 标注、一次失败不清零
- **C 失败后成功**：认识可修正（2 独立成功）、历史失败保留、无永久负面标签（成功率 >50%）
- **D 声明+核验失败**：claim_evidence_gap=1、Capability 按 failed、verified 未提升
- **E 证据不足**：verified_success=0、维持 claims_unverified、confidence 不提升
- **F 身份变化**：换 Key 不拆分（同 endpoint 单实体 attempts=2）；不同 Model 隔离（2 实体）
- **G 连续重建 ×3**：画像一致（sample 恒 3）、实体不重复、历史关系保持（协作边 3 条——词表外谓词压平"关联"+relation_raw 审计属性，KG 既有设计）

## 4. E3 Control/Treatment（§四）与 propose_goal 行为差异（§五）

**§五 五种画像 × 同一任务**（P1-P6）：
- 无实体 → 无检索无指导 ✓；**高置信（4/5 独立核验成功）→ 检索成功且无额外指导**（不制造噪音）✓；低置信 → **追加验证要求指导** ✓；冲突（真实失败并存）→ 更严验证指导 ✓；零样本 → "无协作者历史证据"验证要求 ✓
- **结论：画像确实改变指导内容（P6：≥2 种不同 guidance）——不只是输出文本**。作用通道=profile_guidance（M5.1 新增：低置信/无历史/真实失败冲突 → 独立核验验证要求追加进 brief；高置信不追加）
- 未改变项（如实）：任务理解文本、预算（不自动改——纪律保持）

**C/T 框架**：同任务两模式配对（除画像通道外条件一致），实验记录落盘（7 条含组别/collaborator_id/category/画像/brief/guidance），可重复。**真实 A/B**：脚本就绪（test_collab_m51_real_ab.py）+ 闸门默认关——**M5.1 无 Token 授权，停止在消耗前**。

## 5. 统计偏差分析（§六）

| 问题 | 状态 |
|---|---|
| 类别掩盖 | capability 按类别独立统计 ✓（无总体掩盖） |
| 任务难度差异 | **未控制**——C/T 真实实验需同任务配对（框架已设计） |
| 样本不独立 | 重复同类任务计独立样本——真实 A/B 需多任务变体 |
| **预算截停右删失** | **存在**——budget_stopped 的 token 是截停值（≤cap），已完成 vs 截停样本分开存（completed_tokens vs observed_tokens），右删失已在统计中隔离，但未做生存分析 |
| unresolved 偏差 | 成功率分母含 unresolved（success_rate 低估真实能力上限）——如实保留，不洗成"成功率"单一口径 |
| 低样本 confidence 乐观 | _confidence 分档保守（1 样本=very_low）✓ |
| 新旧画像证据采集差异 | 旧经验无显式字段 → claimed 维度缺失（保守跳过）——已区分 |

## 6. 测试结果（§八）

**E1 13/13 + E2 22/22 + E3 10/10 + 全量回归 395/395**（19 文件：M5.0 28、M4.4 22、M4.3 18、M4.2 22、M1-M3.4 全部、taskloop_loop 52）。跳过：m41_real_run/m42_real_run/m43_real_stop/m51_real_ab（真实闸门，按设计 SKIP）。**真实 Token 消耗：0**。

## 7. 已获证据支持的结论

1. 画像统计忠实反映独立事实表（E1 13/13）与真实历史消耗（B1-B3）
2. 模型随新证据合理修正且不静默覆盖历史（E2 A-C/F/G）
3. 认识论纪律在画像层成立：unresolved≠failed、budget≠能力失败、自述≠核验（E2 D/E）
4. **画像通过 profile_guidance 通道实际改变指导内容**（E3 P3/P4/P5 vs P2/P1——非仅措辞）
5. 高置信画像不制造噪音（E3 P2/C3）

## 8. 仍无法证明的结论

1. **画像改善真实协作结果**——需要真实 A/B 配对试验（Token 未授权）；当前只有"画像改变指导内容"的机制证明，没有"改变后结果更好"的结果证明
2. **画像的长期预测效度**——历史 sample=21 全 unresolved（无核验），无法校准 capability 与真实成功率的对应
3. **统计显著性**——一切小样本差异不作显著性声明
4. guidance 追加对 Agent 行为的实际影响（采纳率变化）——需真实实验

## 9. 下一阶段建议

1. 申请一次受控真实 A/B（每组 3 次、同款隔离任务、M4.4 默认预算）→ 填充 E3 结果证明
2. 生产 KG 授权后运行 rebuild_collaborator_model → 真实历史身份归属
3. capability 类别扩展（当前 6 类词面规则）随真实任务积累调整
4. budget_stopped 右删失的显式建模（若预算中断样本增多）
