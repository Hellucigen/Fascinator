# FAS_LEARNING_COMPLETENESS_AUDIT_20261119.md
## FAS 学习机制完整性审计（只读）

**日期**：2026-11-19　**性质**：只读审计（源码级+生产日志），零修改零启动零 LLM
**方法**：L1-L6 六阶段源码追踪 + 生产日志证据（11-17/18 运行数据）+ 既有测试核对

---

## 1. 执行摘要

FAS 已具备**六阶段学习闭环的主体骨架**：经验获取（多源入图+出处链）→ 解释（knowledge_intake/browse_memory 实体对齐+事实边+冲突标注）→ 学习写回（Hebbian/RPE/conf/反例记账四种对称机制）→ 整合修正（TF 状态机/别名归一/保守取低/反例审批）→ 检索迁移（FAISS+reasoning 推理块+扩散）→ 反馈评估（RPE 对照+_evo 生命周期+人工审批）。

**最大断点**：L5 的"**具体经历→抽象认识**"环节——抽象概念只能通过 knowledge_intake 逐个建立，**没有从多条具体经历中归纳出抽象概念/规律的机制**（如"连续三晚熬夜→归纳出作息问题"）。这使她的学习停留在"逐事记录"而非"规律积累"。

**第二大断点**：发酵器的发酵增量（delta）只喂兴趣（note_interest signal），**不生成观点念头**——经验消化产出的"link/question"念头是转述型，尚未形成"基于多次经历的观点发展链"。

## 2. 学习机制清单及职责（源码实证）

| 机制 | 文件/函数 | 反馈来源 | 写入目标 | 触发 |
|---|---|---|---|---|
| Hebbian response_edges | cognitive_field 共激活 | 激活共现 | 学习边 weight | 每拍共激活 |
| RPE/reward | reward.py `evaluate`+`_sts2_settle` | 游戏胜负/任务结果 | 喜欢/回避边 ±微调 | 结算 |
| epistemic conf | knowledge_intake `_norm_conf` | 多源证据 | 节点 confidence（冲突保守取低） | 夜间治理 |
| 反例记账 | self_model `register_counter_evidence`（:267） | 偏好反例事件 | neg_evidence 账本（封顶 24）+**达标生成 pending 下调候选（人工审批）** | 反思候选 |
| viewpoint_ts | continuous_cognition（2218 近窗豁免） | 观点发展 | CI 戳 | 材料更新后新结论 |
| TF 状态机 | thought_fermentation | 邻域快照 delta | ferm 状态/hold 续命/兴趣接线 | 每拍轮转 |
| expression_feedback | expression_feedback.py | 用户回应共激活 | **只派生 social 标签，不回写权重**（纯观察） | 表达事件 |
| digestion/consolidate | digestion.py/browse_memory.py | 阅读正文 | 消化 CI+实体对齐+事实边+consolidated 标记 | beat/深读 |

## 3. 六阶段闭环分析

### L1 经历获取（IMPLEMENTED+PRODUCTION）
多源（对话/browse/digest/Steam/eye/screen）全部带**出处链**（source_act/urls/created/provenance）；可信度区分：活动价值三档+source 字段+confidence 出生证。**已知问题**：换皮重复（别名防护已堵）、eye_text 流水 1803/日（噪音）。

### L2 解释（IMPLEMENTED+PRODUCTION）
browse_memory.consolidate（实体对齐 fuzzy→事实边→证据集，枢纽端点拒绝，矛盾共存标注 ：272）；knowledge_intake.govern_one（置信统一+保守取低 ：267+出生证+强制挂钩）。**区分事实/假设/推论**：digestion CI 的 epistemic=inference + 审计推论纪律 ✓。**共同出现≠因果**：link 判定仅"同段经历连接"，无因果断言机制 ✓（保守正确）。

### L3 学习写回（IMPLEMENTED+PRODUCTION）
四种机制目标边**互不重叠**（Hebbian=学习边、RPE=偏好边、conf=信念置信、反例= neg_evidence 账本）。**对称性**：RPE 正负对称（victory +1.0 / defeat -(0.4+0.3×进度)）；反例需 ≥2 独立锚定事件才生成下调候选（**防单次反例过度强化** ✓）。**证据保留**：neg_evidence 账本带 ref/时间、epistemic 溯源链 ✓。

### L4 整合与修正（IMPLEMENTED，修正粒度分级）
| 情形 | 处理 | 证据 |
|---|---|---|
| 无新证据 | duplicate_recent/P1 压制，TF hold 续命 | ✓ |
| 证据不足 | conf 保守取低（min(cur,old)），不升 | ✓ |
| 明确反例 | browse_memory **矛盾共存+标冲突**；belief 反证 ≥2 独立→pending 下调（**人工审批才 adjust**） | ✓ |
| 旧知识被推翻 | knowledge_intake 保守取低；**降权≠删除/修正文本**——❌ **没有"结论文本被改写"的机制**（见专项） |

### L5 检索与迁移（IMPLEMENTED+PRODUCTION）
spreading activation 学习边照常参与（diffuse 引擎）；reasoning.py 推理块生产接入（app:6817/6986）；TF 兴趣接线→curiosity→新念头。**断点**：具体→抽象归纳机制缺失（§7 专项）。

### L6 反馈与评估（部分实现）
RPE=预测与实际对照（有）；_evo/TF delta=图谱变化追踪（有）；**重复犯错识别**=duplicate_recent+echo（有）；**学习前后能力变化评估**=❌ 无（"图谱变了"≠"能力提升"，无对照评估）。

## 4. 重点专项审计

### 反例学习与知识修正
**真实实现**（self_model:267-322）：锚定真实事件引用→幂等→≥2 独立反例→**pending 下调候选→人工审批才 adjust −0.05**——这是全仓最严谨的修正机制（突变禁止、账本封顶、belief 系统隔离）。**缺口**： belief 文本本身的修正（"X 是 Y"被证伪后改写结论）无机制——只有置信降与权重降。**降权≠修正**的差距在此。

### 抽象形成与跨情境迁移
- **具体→抽象**：❌ 缺。多经历共现只产生 Hebbian 权重，不产生"规律"节点。
- **抽象→新情境**：✅ 部分——reasoning 分类闭包（A是B,B是C⇒A是C）已生产接入；抽象概念的属性经扩散可达新情境。**但依赖抽象概念先存在**。

### 学习效果评估
❌ 无"学习前后能力对照"。现有=RPE 单事件对照+TF delta 认知增量+审计账——可回答"学了吗"，不可回答"学得更好了吗"。

## 5. 机制协同与风险

- **无重复调整同一权重**：四机制目标边分离 ✓
- **正负对称** ✓（RPE/反例记账均有负向路径）
- **证据不足过度强化**：Hebbian 无证据门（纯共现）——但幅度小且有衰减 ✓
- **知识污染风险**：换皮重复（别名已堵）、自引语洗白（已堵）、发酵伪增量（快照判伪已堵）——**当前生产已封三条主污染链** ✓
- **断点**：发酵 delta→观点念头、经历→抽象、belief 文本修正——三处连接缺失

## 6. 最终判断

| 问题 | 答案 |
|---|---|
| 最完整的学习能力 | **证据加权的事实学习**：材料→实体对齐→事实边→出处链→置信分级→检索（L1-L3 闭环） |
| 最大闭环断点 | **具体经历→抽象规律**（L5 归纳缺失）与**发酵增量→观点念头**（消化产出转述型） |
| 最值得补齐的三个能力 | ①归纳抽象（多经历共现→"规律/倾向"概念节点，带证据计数）②修正文本化（被证伪结论的改写候选+审批）③学习效果对照（重复犯错计数→同一错误第二次未拦=评估信号） |
| 不值得投入 | 强化学习级 RL、知识图谱本体推理机、自动 prompt 进化——超出陪伴系统收益比 |
| 继续开发 vs 观察 | **建议先观察**：发酵器/别名/推理链刚部署未跑满一天，先收一轮自然数据再决定归纳抽象的实施形态（离线可验证：共现计数≥3 的概念对存量已可统计） |

**审计完成。零修改零启动零调用。**
