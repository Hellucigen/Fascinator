# HARU_P527_RESEARCH_NOTES.md
## 相关研究资料与现有架构的联系

**日期**：2026-11-07　性质：机制解释材料（每条对应到 HARU 的具体函数/缺口，不为引用堆砌）

---

## 1. Systems Consolidation 与 Replay（记忆巩固与重放）

**机制**：海马依赖的情景记忆在离线期（休息/睡眠）被反复重放，海马-新皮层对话逐步把情景
内容沉淀为语义化、去情景化的稳定知识（Squire & Alvarez 1995 标准模型；O'Neill et al. 2010
sharp-wave ripple replay 综述）。重放的关键特征：**选择性**（高显著/高 reward/未完成的事件
优先重放）与**压缩**（时间上加速、按事件骨架而非细节）。

**对应架构**：HARU 有"写入"（experience_timeline/图谱落账）与"衰减"（decay_per_pulse），
**没有重放拍**。`_emerge_hypotheses` 的产物本质是离线重组的第一次尝试，但生成后随扩散
衰减死亡（audit §一）——相当于只有"海马编码"、没有"皮层重放"。假设节点激活 0.002-0.13
vs basis_pool 门槛 0.15 的实测数字，就是这个缺失的直接读数。

**启示**：一个低频"巩固拍"（对未分享的假设/高激活未处理旧忆做 mark_active 重放）在文献
上对应 consolidation replay，不需要新认知理论，只需要把已有产物重新送回已有扩散场。

## 2. Spreading Activation（扩散激活与联想记忆）

**机制**：Collins & Loftus (1975) 经典模型：概念激活沿语义网络边衰减扩散；提取概率由激活
水平决定。Anderson ACT-R 的 retina 模型（Anderson & Pirolli 1984）给出扩散的正式化：
源激活 × 边强度 × 衰减因子，相邻概念因共现获得关联增益。

**对应架构**：HARU 的 graph diffusion engine 就是该模型的实现（get_topk、衰减、mark_active、
侧抑制）。**实现质量高于多数 hobby 项目**——问题不在扩散本身，而在**扩散的"源"单一**：
只有外部输入节点与活动回写会 mark_active（grep 实证），内部产物（假设/反思/兴趣）从不
成为扩散源。Collins-Loftus 框架里，内部线索（另一个概念的激活）与外部线索同权；HARU
只实现了外部线索点火。

## 3. Default Mode Network 与 Mind-Wandering（默认网络与自发思维）

**机制**：DMN（ medial prefrontal/posterior cingulate/hippocampus）在无外部任务时活跃，
负责自传体记忆提取、未来想象、关联整合（Buckner et al. 2008 年度综述：DMN = "self-relevant
episodic simulation" 网络）。Mind-wandering 的产生模型（Smallwood & Schooler 2015）：当前
关注事项（current concerns）+ 记忆线索 → 自发联想入意识；其内容多与**未完成目标**
（Zeigarnik 效应）和自我相关记忆有关。

**对应架构**：HARU 已有 DMNetwork 节点与调制链（retrieval.topk_scale 随 DMN 拓宽检索面，
cc:566-573——这是"DMN 高→看更宽"的正确实现）。但 Smallwood 模型里的**自发联想内容
源**（current concerns ↔ 记忆线索的桥）在 HARU 里对应"假设/兴趣节点被重新点亮"——
正是缺失环节。**HARU 有 DMN 的"广度"、没有 DMN 的"内容"**。

## 4. Prospective Memory 与 Zeigarnik 效应（前瞻记忆与未完成意图）

**机制**：前瞻记忆 = 对未来意图的保持与自触发提取。实现分自发过程（ BAM——多通道
激活在适当线索出现时自动涌入，McDaniel & Einstein 2007）与监视过程。Zeigarnik 效应：
未完成任务比已完成任务在认知系统中保持更高可及性（后续综述支持减弱但方向稳定）。

**对应架构**：commitment 生命周期（defer 不淘汰、衰减不出局）是 prospective memory 的
**存储侧**实现；`_defer_to_interest` 的探索播种（mark_active 把暂缓概念推入活跃前沿）
是 BAM 自发提取的雏形。但播种只对 exploration 类生效，communication/interest 类被 defer
后无任何周期性重提——Zeigarnik 保持性在 HARU 里只覆盖承诺、不覆盖兴趣。

## 5. Memory Recomposition / Episodic-to-Semantic Extraction

**机制**：情景记忆向语义知识的转化需要跨情景提取共同结构（recurring features across
episodes → semantic gist；McClelland et al. 1995 互补学习系统：海马快速绑定、皮层慢速
统计提取）。类比式联想（relational memory）允许 A 与 B 因共享情景上下文 C 而产生
新关联判断（Eichenbaum 的 relational memory theory）。

**对应架构**：`_emerge_hypotheses` 的"共同锚点+无直连边→假设"正是 relational recombination
的实现（且配了情绪共鸣排序与伪锚点防御）。**结构上这套就是 ECS 理论的落地产物**——
它的设计不该动，需要的是：①锚点质量修正（话语_节点伪锚）②产出后的重放循环。
 consolidation 的"统计提取"半边（多情景共现→语义沉淀）完全缺失，但这属于更大的
工程，**不列入本轮最小改进**。

## 6. 汇总：一个映射表

| 研究机制 | HARU 对应物 | 状态 |
|---|---|---|
| 扩散激活 | graph diffusion engine | ✅ 完整运行 |
| DMN 广度调制 | retrieval.topk_scale | ✅ 完整运行 |
| 离线重放 replay | 无 | ❌ 缺失（本轮核心） |
| 关联重组 | _emerge_hypotheses | ⚠️ 运行但产出即死+锚点质量 |
| 前瞻记忆-存储 | commitment 生命周期 | ✅（当前无承诺故空转） |
| 前瞻记忆-自发提取 | _defer_to_interest 播种 | ⚠️ 仅 exploration 类 |
| 情景→语义巩固 | 无 | ❌ 缺失（大工程，暂缓） |
| current concerns → 自发思维 | note_interest + 情绪线索回忆 | ⚠️ 有账无复燃 |
