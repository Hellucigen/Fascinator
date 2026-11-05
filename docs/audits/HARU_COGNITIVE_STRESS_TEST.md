# HARU_COGNITIVE_STRESS_TEST.md
## Project Inner Weather · 阶段四：长期记忆与认知压力测试

**日期**：2026-11-04　**脚本**：`tests/inner_weather_stress_test.py`（隔离 KnowledgeGraph，真实机制，零 LLM，零 data/ 写入）
**结果**：**23/23 通过**（首跑即暴露 4 处真实接口约束，见 §三）

---

## 一、测试设计

全部场景使用**生产代码的真实函数**在隔离图谱上执行：`emotion_cued_recall`（P5.14b M2）、`_emerge_hypotheses`（M1）、`SelfGraphManager.upsert_preference/upsert_belief/adjust_preference_confidence`、`derive_self_facts`（P5.17）、`_stance_readout/_stance_silence_prior`（P5.14）、`_grounding_sentence_hit`（P5.13/P5.18）、`render_cognitive_state`、`KnowledgeGraph.add_edge` 幂等性。测试数据与真实用户记忆完全隔离（临时图，不落盘）。

## 二、执行结果（逐条）

### 记忆组
| 用例 | 结果 | 证据 |
|---|---|---|
| Me1 第一次接触→节点+边诞生 | ✅ | 节点入图、关于边建立 |
| Me2 重复接触→同对同关系幂等 | ✅ | `add_edge` 二次调用 edges 1→1（合并不重建） |
| Me3 相隔数月的相似情绪经历都被回捞 | ✅ | M2 捞出 2026-06-03 与 2026-09-12 两事件（同一"难过"） |
| Me4 偏好置信：正例升/反例降/地板钳制 | ✅ | 0.60→0.65（+0.05）→0.50（−0.15），0.1 地板不翻转 |
| Me4b 信念证据累积且同证据去重 | ✅ | 同引用 e1 重复提交后 evidence_count=2 而非 3 |
| Me5 长期沉睡旧事（激活 0.05）仍可被情绪重提 | ✅ | M2 不依赖当前激活，事件时间戳在列 |

### 情绪组
| 用例 | 结果 | 证据 |
|---|---|---|
| Em1 强情绪(1.2)开启回忆通道 | ✅ | 主导情绪=难过 |
| Em2/Em3 平静(0.1)/情绪消退后通道关闭 | ✅ | 返回 None（整体关闭，不降级为泛化回忆） |
| Em4 相似效价两情绪→按激活选主导，只捞其关联经历 | ✅ | 难过(0.9)胜失落(0.5)，只捞"外婆"事件 |
| Em5 情绪翻转(失落→1.3)→主导通道切换，事件归属跟随引发边 | ✅ | 改捞"毕业那天"事件 |

### 联想组
| 用例 | 结果 | 证据 |
|---|---|---|
| As1 共享语义锚→跨域假设 | ✅ | 假设：老照片与退潮 |
| As2 情绪共鸣对（路由器×星空）压过纯技术对（傅里叶×变换） | ✅ | 同池竞争 max_new=1，情绪锚 0.77>语义 0.30 |
| As2b 假设记档 anchor_kind=emotion_resonance | ✅ | source 同步改写 |
| As3 无共享锚→强情绪(1.5)不制造关系 | ✅ | 候选为空 |
| As4 平静状态普通语义联想正常 | ✅ | co_structure 通路无回退 |

### 自我认识组
| 用例 | 结果 | 证据 |
|---|---|---|
| Se1 今天真实行动→known_true | ✅ | 不误伤真回忆 |
| Se2 用户经历 subject=user 不归自己 | ✅ | 无 self|experience|known_true 误归属 |
| Se3 单次反例→置信下降但不推翻 | ✅ | 0.80→0.65（节点仍在场） |
| Se4 多次独立反例→磨到地板 | ✅ | 0.65→0.10（5×−0.15，钳制生效） |

### 自然表达组
| 用例 | 结果 | 证据 |
|---|---|---|
| Nx1 立场热时沉默先验存在（≤0.1 弱项） | ✅ | 0.12×0.8=0.096，封顶 0.1 |
| Nx2 强情绪直接表达句不被判据拦截 | ✅ | "我现在有点难过，想缓一缓。" 无据判定为 ""（放行） |
| Nx3 被动问答路径零诗意注入 | ✅ | render 无 emotion_cued 时无素材块 |
| Nx4 主动窗出现个人化旧事素材+主观注记 | ✅ | 事件行+「不能讲成…事实上的关系」注记在场 |

## 三、意外发现（真实接口约束，均为**设计特性**而非缺陷，已如实记录）

1. **provenance 五字段强校验**：`upsert_preference/belief` 缺 `evidence_count` 等必填字段直接 `ValueError`（self_model.py:978）——来源治理是硬闸不是摆设。
2. **source 是封闭枚举**：`'experience'` 非法，合法集 `{explicit_statement, llm_inference, single_observation, designer_seed, multiple_experiences}`（self_model.py:984）——防止自造来源语义。
3. **add_edge 数据卫生闸**：端点缺失/自环边在唯一主写入口被拒并 warning（graph_model.py:597-620）。
4. **激活衰减自然模拟**：情绪从 1.2 手动降至 0.1（模拟衰减）后通道整体关闭——"情绪消退后不再回捞"边界成立。

## 四、未覆盖与局限（诚实）

1. **时间动力学未测**：真实扩散衰减（diffusion_engine.diffuse_round/decay_step）需要完整 engine 栈，隔离图谱无法忠实复现——Me5/Em3 用手动设定激活近似，**不能证明** 900s 半衰等参数下的真实节奏。
2. **矛盾记忆**：任务书要求"新证据与原有认识冲突"场景——测试用偏好置信升降近似。真正的语义矛盾检测在 FAS 中**不存在**（记忆审计 §6：无 belief revision，conflict 标注仅覆盖网页事实通道）——这是能力地图里的"尚未实现"项，不是本测试能验证的。
3. **表达闸全链**（express_eval 完整流程、NO_SPEAK）需要 CI 栈与 LLM，隔离测试只验证了判据层（Nx2/Nx3）与素材层（Nx4），**行为层留给阶段五真实运行观察**。
4. 本测试证明的是**机制正确性**；"Haru 是否真的产生个人化联想"属阶段五运行观察，本报告不代答。
