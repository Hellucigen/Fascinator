# FAS_COLLABORATIVE_WORK_M3_DELIVERY_20261120.md
## Experience-Guided Reasoning（R-协作 M3）

**日期**：2026-11-20　**前置**：M0/M0.5/M1/Pilot/M2 完成
**新增**：`tests/test_collab_experience_reasoning.py`（20 断言全绿）+ `collab_eval.py` 扩展（recall_full/build_reasoning/link_experience_update ~110 行）+ 三处接线修复
**模式**：常规。零 LLM、零生产写入、零真实 OpenHands（条件缺，同 M0.5）。

---

## 1. 修改前认知架构审计（源码核对）

| 问题 | 核对结果 |
|---|---|
| 扩散对 experience 节点的覆盖 | **天然覆盖**——diffusion_engine 按 graph_space 逐空间解析传播参数（`_space_rules`），episodic 节点参与扩散；get_topk 返回活跃前沿内全部节点（无 type 排除）——**经验落图即参与激活层，无需新机制** |
| 经验是否只被检索拼接 | M2 状态确认：expected 注入是文本层；**激活层经验已参与扩散**（落图 activation=0.9）但从未被验证过（本轮 F1/F2 补验证） |
| 判断过程可观测接口 | **缺失**——expected 只有文本字段（limits/approach），无结构化判断依据载体 |
| 独立判断过程 | cc 脉冲的意图生命周期/表达候选评估（focus_score）——与协作经验无交点 |
| 激活强度 vs 事实可信度 | 分离已天然存在（activation=图属性，verdict/epistemic=节点属性）——但从未被联合验证 |

## 2. 实现位置与理由

**判断载体 = `expected["reasoning"]`**（结构化 dict：prior_experiences/judgment/approach_adjustment/superseded/basis）——理由：
1. propose_goal 是 M2 确认的统一提案入口（自动回忆已在此），reasoning 与 expected 同生命周期（index 持久化、审批可见、终态评价可读）
2. 判断输出可观测、字段级可追溯（prior_experiences 直接引用经验节点 id）
3. 不引入新机制——复用 M2 recall_full（区分 current/superseded）

**经验演进** = 追加式图关系：新经验落图时对同主题旧经验建 **「验证更新」边**（`link_experience_update`），旧经验记 `updated_by`——保留旧经验不覆盖；recall_full 将有边指向的旧经验降级 superseded（旧 finding 不再当当前事实）。

**激活层补丁**：`app._tl_on_terminal` 的 collab_experience 落图后补 `engine.mark_active(_xid)`——**M1 缺陷修复**（直写激活必进前沿的不变量此前只对 task_outcome 执行）。

## 3. 经验如何参与判断（规则化，如实标注）

`build_reasoning` 按 current 经验的 verdict 组合生成 judgment（**规则化判断，非一般语义推理**——如实标注在载体 basis 字段）：

| current 组合 | judgment | approach_adjustment |
|---|---|---|
| partial | "缺口可能仍在——执行前需重新确认历史发现的缺口当前是否仍然存在" | "先重新检查历史发现的缺口现状，再决定执行范围" |
| failed（无 success） | "历史同类任务曾失败——不必然重演，先确认同类风险" | "先排查历史失败原因是否已消除" |
| success+failed 并存 | "不同方案的结果不同——成功方案可作参考，失败方案不必然重演，按方案区分对待" | "优先沿用经核验的成功方案" |
| unverified | "历史声明未经核验——列为待验证线索，不作为判断依据" | 无（unverified 不调整方案） |
| superseded 非空 | "历史结论（[verdict]）已被后续经验更新——不再作为当前事实" | — |
| 无相关经验 | **judgment=None**（经验不改变判断——3.3 允许不采用） | — |

**可信度与激活分离**（实验 E2）：经验节点 activation=5.0（高激活）下 unverified 经验仍不进 approach 依据——判断只看 verdict/epistemic。

## 4. Control / Treatment / Negative / Updated 实验结果（20/20）

同一 propose_goal 输入（GOAL 恒定），仅图状态不同：

| 实验 | 图状态 | 判断结果 | 断言 |
|---|---|---|---|
| A-CTL | 空图 | judgment=**None**（无相关经验不改变判断） | ✓ |
| A-TRT | partial 经验（模块X 缺口） | judgment="需重新确认缺口现状" + approach 调整 + prior=[Collab_x1] | ✓ ×4 |
| B | success+failed 并存（不同方案） | 组合判断（成功可参考+失败按方案区分）+ 两节点可追溯 | ✓ ×3 |
| C-Updated | partial 旧经验 + success 新经验 + **验证更新边** | judgment="已被后续经验更新——不再作为当前事实"；current 只含新经验；旧经验进 superseded | ✓ ×3 |
| C-对照 | 仅旧经验（无更新） | judgment="需重新确认缺口"（不被跳过） | ✓ |
| D-负对照 | 无关经验（厨房调料） | judgment=None（词面重合不强行关联） | ✓ |
| E-unverified | unverified + **activation=5.0** | "待验证线索" + approach 不调整（激活不影响可信度） | ✓ ×2 |
| F 激活层 | 经验节点在图 | 扩散真实处理（0.9→0.81 衰减在场）+ get_topk 前沿可见 | ✓ ×2 |
| G 端到端 | propose→批准→执行 | reasoning 载体随提案进入 index 并全程在场 | ✓ ×3 |

**因果可追溯**：每次 judgment 变化都能指认到 `prior_experiences` 中的具体经验节点（断言 A-TRT/C3 直接比对 node_id）。

## 5. 六层区分（任务书 §10 的不同层次，逐层落地）

| 层次 | 落点 | 状态 |
|---|---|---|
| 经验检索 | recall_collab_experience（M2）+ recall_full（M3 current/superseded） | 已实现+已测试 |
| 经验激活 | 图落图 + mark_active（本轮补 M1 缺陷）+ 扩散处理（F1/F2） | 已实现+已测试 |
| 经验参与判断 | expected["reasoning"].judgment（规则化组合） | 已实现+已测试（Mock） |
| 经验改变方案 | approach_adjustment（partial/failed/success 组合三型） | 已实现+已测试 |
| 新证据修正旧经验 | 验证更新边 + updated_by + superseded 降级 | 已实现+已测试 |
| 经验影响后续行为 | **部分**——expected.reasoning 已进执行链（G1-G3），但"行为差异"（如执行范围实际缩小）需真实 Agent 才能观测（Mock 无真实执行差异） | 部分（载体已进链，行为差异待真机） |

## 6. 修改文件

| 文件 | 改动 |
|---|---|
| `FAS-Cognitive/collab_eval.py` | recall_collab_experience_full（current/superseded 区分，updated_by-only 淘汰）、build_reasoning（组合判断+superseded 动态措辞）、link_experience_update（演进边）+ `_cts` 提为模块级 + Edge 导入补齐 |
| `FAS-Cognitive/taskloop_host.py` | propose_goal 接 reasoning 载体 |
| `app.py` | _tl_on_terminal：collab_experience 落图补 mark_active（不变量）+ 演进边接线 |
| `tests/test_collab_experience_reasoning.py` | **新增**（20 断言） |

## 7. 回归结果

collab_pilot 30/30、collab_experience_informed 25/25、collab_work_m1 24/24、collab_bridge 31/31、agent_env 18/18、taskloop_loop 52/52、thought_lifecycle_sim 11/11、exception_observability 14/14——**全绿**。

## 8. 生产隔离确认

全程内存图 + tmp index/ledger + Mock Server；生产 data 零读写；taskloop.enabled 未开启；无 LLM/Token 消耗；无安装。

## 9. 未实现能力与架构限制（诚实声明）

1. **规则化判断**——组合模板生成，非一般语义推理（任务书措辞纪律）；语义级判断需 LLM（M3+，接口形状已就位：build_reasoning 可被 LLM 版替换，输出结构不变）
2. **行为差异未真机观测**——Mock 的 Agent 执行无真实差异；"经验改变执行范围"需真实 OpenHands
3. **无经验置信度数值**——verdict 是离散分档；连续置信度需台账统计演化（未实现，如实记录）
4. **演进边为单向**——只有"验证更新"一种关系；矛盾/部分推翻的表达留待真实场景驱动
5. 过时判断仍受限：无时间自动衰减的时效判定（只有显式演进边）

## 10. 下一步最小建议

1. M3.1：`_tl_on_terminal` 落新经验时把上一轮 reasoning 传给评价器——评价 verdict 与事前 judgment 形成对照记录（"我预期需重新确认——实际确认了缺口仍存在"）
2. M3.2：`_tf_fail_count` 同款，把 reasoning.judgment 非空的提案数纳入诊断面
3. 真机验证获批后：真实 OpenHands 下重跑 A-E 实验（同断言，仅换 base_url）
