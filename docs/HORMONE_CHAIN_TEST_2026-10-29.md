# 激素→情绪状态→语言表达 链路完整测试（2026-10-29）

> 任务书：对 Fascinator/Haru 的情绪激素链路做完整测试并修复证实的问题。
> 方法原则：以代码为准盘点、机械矩阵（零 LLM）先行、活体成对探针（LLM）、
> 分层定位 A–F、最小修复、全程快照恢复。
> 可复现：`tests/test_hormone_chain_matrix.py`（机械矩阵，84 断言）+
> `scripts/hormone_expression_probe.py`（活体探针 runner，结果写
> `data/hormone_probe_results.json`，隐私区不入库）。

## 1. 真实实现盘点（以代码为准）

**激素（10 种，`config.modulator_system.specs`）**：dopamine（拆 tonic/phasic）、
norepinephrine、acetylcholine、cortisol、adrenaline、serotonin、oxytocin、
endorphin、gaba、glutamate。每者带 baseline / decay_per_min / rise_per_min
（上升夹速）/ momentum（脉冲习惯化）/ saturation+overload（受体倒U）/
overload_pull（顶格回拉）/ refractory_min（不应期）/ sensitivity（±0.35 塑性）。

**存储语义（R2 P3，代码注释为准）**：`tonic`=浓度唯一真值；`level`=派生响应
视图 = clamp(baseline + receptor(tonic−baseline + phasic·折算))，由 `_view_of`
现算——**不是**独立慢变量；`phasic`=位相脉冲（split_tonic 者才有）→ 图谱激活
通道。参数通道与表达通道分工：tonic→`hormone.*`信号→ModulationLayer→14 个
认知参数；phasic→图谱激活。**设计上没有任何"激素名→语气词"的映射**
（用户批准的 D2 决定），情绪对行为的影响是"改估值地形不改接线"
（与 Ridderinkhof 2017 的评价-行动框架同构，见 REFERENCES_dialogue_memory.md
第二部分，前轮全文级核验）。

**情绪状态**：激素→需求的耦合走图上边（生存/安全→皮质醇样、社交→催产素样、
探索→多巴胺样）；`mood`（心情节点）单向（事件→mood，mood 不得反推激素，
test_mood_one_way.py 锁住）；needs 4 项（safety/exploration/competence/social）。

**表达路径**：主动=`_express`（表达阈值经 `_mod_th` 调制，cap base+0.05）；
被动=`ANSWER_SHORT`（状态切片经 `render_cognitive_state(istate=…)` 注入，
其中【我的身体与状态】化学背景行仅当 |level−0.5|>0.12 才渲染）。

## 2. 机械矩阵结果（`test_hormone_chain_matrix.py`，84/84 通过）

- **M1 浓度→受体视图（10/10 激素）**：低浓度下行、峰区上行、**倒U下行支**
  （顶格回拉：serotonin 顶格 level 0.522、gaba 0.546——"顶格非万能"是设计）；
  虚拟时钟 60min 衰减全部向基线回归（需 `ModulatorLab.open()`，不 open 是
  静默 no-op——这是实验台契约不是 bug）；快照恢复逐激素一致。
- **M2 参数矩阵（10 激素 × 14 靶点）**：每条调制边的方向全部符合权重符号、
  值域有界、**未接线靶点零位移（无串扰）**。
- **M3 组合（代码确认的接线）**：gaba×谷氨酸在扩散增益拮抗（净≈0）；
  催产素×皮质醇在表达阈值对冲（−0.12 vs +0.10）；多巴胺×肾上腺素在探索
  速率拮抗（+0.2 vs −0.3）。
- **M4 化学背景可达性**：过载点/低浓度下全部 10 激素 |level−0.5|>0.12
  （会渲染进语言层）。低基线激素（皮质醇 0.30/肾上腺素 0.20/内啡肽 0.30）
  在 baseline+0.3 处尚不可见——level=f(tonic−baseline) 的正确行为。

## 3. 活体表达探针（成对设计，控制随机性）

- 每激素 高/低/**恢复基线** 三探针共用同一中性问句（成对对照）；
  开场同状态同问句 ×3 测**生成噪声地板**；情境探针（受关心/挫折/新事物/
  选择）×3 激素（oxytocin/cortisol/dopamine）；主动窗口 oxytocin-high /
  cortisol-high / baseline 各 3 分钟轮询计数。
- 随机性：LLM 温度不可设种子，以"同状态重复"测变异度作噪声地板；
  所有比较都是**与其紧邻的恢复基线配对**，不拿单次输出当因果。
- 结果：见 §5（跑完后回填）。

## 4. 分层定位与已修问题

- **A（注入无效）/B（tonic→level 未跟上）**：机械矩阵+活体捕获双双排除——
  注入即达（`set_value(manual)` 免夹速），level 即时派生，prompt 逐字捕获
  含 "化学背景：皮质醇=0.82 / 催产素=0.87"。
- **C（状态进了 prompt，表达没反映）**：**证实**。2026-10-28 23:22 捕获：
  应答 prompt 带 "皮质醇=0.82" 却答"挺平静的"（同窗口催产素=0.87 则被
  正确表达为轻快/暖）。根因：`ANSWER_SHORT` 的【原则】没有任何一条告诉
  模型"这行化学背景是你此刻的真实状态"。**修复**：ANSWER_SHORT 增加一条
  机制级引导（状态着色语气、不报数值、不点名激素、无偏移时不加戏）——
  零激素→情绪硬编码。
- **D（表达变化与情境不匹配）/E（反刍/记忆污染掩盖差异）**：见 §5。
- 修正的**测试侧错误**（非产品 bug）：① `ModulatorLab.advance` 必须先
  `open()`（时基会话），否则静默 no-op；② 倒U断言必须扫过过载点；③
  "高位必可见"应为"过载点可见、顶格可回压"。

## 5. 表达层结果（两轮活体探针）

**第一轮（48 探针+3 主动窗口，固定问句）——方法教训**：
- 固定问句连问触发她自己的复读觉察（"第N次了"）与 L1→L2 复读检测回退，
  部分应答逐字复现（L2 路由），语境噪声淹没了激素差——**固定问句成对协议
  被自己的协议污染**，作废。
- 主动窗口得到方向性印证：cortisol-high 3 分钟主动 **0 条** vs baseline **3 条**
  （表达阈值 +0.10 + 行为:沉默偏置的接线方向在活体成立）；oxytocin-high 2 条
  （−0.12 阈值在本样本内未超噪声）。
- 高位拧到量程顶（b+0.45→1.0）会越过过载点，顶格回拉把 level 压到基线以下
  （dopamine 1.0→level 0.15）——**设计的倒U下行支走到对侧，测试高位必须
  拧到过载点**（第二轮已改）。

**第二轮（修正版：旋转问句池 + 高位=过载点 + 逐探针状态读数，v2）**：
- 注入精度：每个条件实测 tonic/level 与目标一致（cortisol 0.899/0.825、
  dopamine 0.948/0.90、oxytocin 0.946/0.875、serotonin 0.949/0.875、
  LOW 全部到位）；应答 prompt 的化学行逐条携带对应值（逐字捕获对齐验证）。
- **状态→语气着色（修复后）实证**：
  - cortisol HIGH：**"心里有点闷闷的，像被什么东西压着似的"**；恢复基线后
    紧接一轮："那股闷劲儿退得差不多了"——不仅着色，还**叙述了恢复过程**；
  - serotonin LOW：**"心里有点空落落的"**；恢复后："刚才还在想是不是有点
    空落落的，现在…清醒了些"——低位的不稳感与回涨都被表达；
  - cortisol/serotonin 的 LOW/HIGH/BASE 三态回答可区分、不雷同。
- **设计内无语气效应（非缺陷）**：dopamine/oxytocin 的被动语气在高/低位
  无可见差——它们的接线是参数通道（探索速率/表达阈值/社交驱动），不是
  语气词；dopamine-high 回答里出现探索性内容汇报（"翻了页特斯拉的资料，
  又读了个文档"）与接线方向相容。
- 情境匹配（第一轮情境探针）：挫折→共情（"白干最磨人了…换谁都难受"）、
  新事物→惊叹、选择→务实建议（含反问收尾）、受关心→暖回应——匹配良好。
- 恢复一致性：两轮探针结束后快照逐激素比对 `restored=True`。
- 局限：①对话记忆跨探针累积（成对设计缓解但不可消除）；②LLM 温度不可
  控，以同状态重复（第一轮噪声地板：长度 43-54 字、±6 字）界定随机波动；
  ③oxytocin_LOW 一次应答的 prompt 缺化学行（疑似 L1→L2 复读回退走了
  不渲染状态切片的分支，L2 的状态切片接线待查——已列入未修）；④被动
  语气的激素差是 1-2 样本级的观察，未做多轮统计检验。

## 5b. 分层结论（A–F）

| 层 | 结论 |
|---|---|
| A 注入无效 | **排除**（活体实测 dial→tonic 即时、保持稳定） |
| B tonic→level 未跟上 | **不适用**（level 是 tonic 的即时派生视图，无慢变量；"等待 response view"由设计消解） |
| C 状态进了 prompt、表达没反映 | **曾证实 → 已修**（ANSWER_SHORT 增加状态着色引导；修复后 cortisol/serotonin 的高低位被真实表达并追踪恢复） |
| D 表达与情境不匹配 | 未发现（情境探针匹配良好） |
| E 反刍/记忆污染掩盖差异 | 第一轮存在（固定问句触发复读路由）；第二轮旋转问句后消失 |
| F 证据不足 | dopamine/oxytocin 的被动语气效应（设计上本就不走语气通道）；oxytocin 的主动增益未超噪声样本 |

## 6. 状态恢复与可复现

- 活体探针前后 `/api/internal/snapshot` 逐激素比对（tonic/level），脚本
  内置断言打印 `restored=True/False`；机械矩阵在临时目录运行、不触生产数据。
- 局限：对话记忆（chat_log/图谱）无法逐探针回滚——以"成对+紧邻基线"设计
  缓解；LLM 温度不可控——以同状态重复测变异度作噪声地板。

## 7. 本次参考的研究

- **Ridderinkhof, K.R. (2017). Emotion in Action: A Predictive Processing
  Perspective and Theoretical Synthesis.** *Emotion Review* 9(4):319–325.
  DOI 10.1177/1754073916661765（前轮全文级核验，见
  `REFERENCES_dialogue_memory.md` 第二部分）。本次用途：作为"情绪通过改变
  候选行动的估值地形参与选择、而非触发固定反应"的设计对应框架——FAS 的
  激素→参数/阈值接线（无 if-else 映射）与之同构，测试矩阵据此按"接线
  方向"而非"情绪词"评估各激素。
- **Yerkes & Dodson (1908)** 倒U关系的功能类比：受体曲线 saturation/
  overload/顶格回拉的形状依据（代码注释已声明是功能类比而非生理数据；
  经典文献，未另行访问）。其余情绪/记忆文献沿用仓库
  `REFERENCES_dialogue_memory.md` 既有核验记录，本轮未新增未读文献。
