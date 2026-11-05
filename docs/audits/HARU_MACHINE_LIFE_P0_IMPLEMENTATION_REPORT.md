# HARU_MACHINE_LIFE_P0_IMPLEMENTATION_REPORT.md
## 机器生命 P0 接线实施报告 + 第二批机制研究

**日期**：2026-11-05　**基线**：main @ `eaa029e`（工作区未提交，用户独立修改 36 文件全程未碰）
**测试**：`tests/test_machine_life_p0.py` **29/29**；回归 p514/p514b/p517/p518 ALL PASS、express_pipeline 24/24、evidence_dedup exit 0
**生效状态**：代码已入工作区；**运行中的 FAS 主进程（21:33 启动）仍是旧代码——需重启才生效**。真实运行验证项（typing/teaching/反例审批的实际触发）依赖 QQ 链路恢复（等扫码），如实列为待验证，不虚报。

---

## 1. 修改清单（每项独立回滚）

### P0-1 反例审批链（preference_counter_evidence）
| 文件 | 位置 | 作用 |
|---|---|---|
| `FAS-Cognitive/reflection_engine.py` | `_parse_candidates` | 接受新候选类型（带 target+evidence，缺失即丢） |
| `FAS-Cognitive/self_model.py` | 模块级 `_anchor_event_ref` | 反例引用锚定：事件节点 id 或「MM-DD HH:MM」时间戳→唯一 episodic 节点；锚不上=无效（推测/自由解释进不了账） |
| `FAS-Cognitive/self_model.py` | `SelfGraphManager.register_counter_evidence` | 记账→按锚定 id 去重（同事件换措辞幂等）→≥2 独立且无待批且不在冷却→生成 `preference_downgrade` 候选（恒 pending）；单反例只记账；账本封顶 24 |
| `FAS-Cognitive/self_model.py` | `process_reflection_candidates` 新分支 | 反例候选走记账通道（不参与 importance、不 upsert）；达标生成候选**突变传入列表**（与 _persist_reflection 持久化对齐，审批 index 一致） |
| `app.py` | `reflection_approve` API | `preference_downgrade` 分支：1 天冷却检查→`adjust_preference_confidence(-0.05)`→记 `last_neg_adjust`/关 `neg_candidate_open`；新增 `action:"reject"` 人工拒绝（标记+解锁下次积累） |
| `prompt_templates.py` | 反思模板【候选更新】+JSON 示例 | 一小节说明新类型与证据要求（**无新增 LLM 调用**——同一反思节拍产出新 type） |

**纪律落实**：不触碰 belief；单反例不推翻；不自动写回（恒人工审批）；重复候选幂等；拒绝/冷却/过期路径明确（拒绝=rejected 标记；冷却=409 拒批；账本与 last_neg_adjust 持久化在图上=重启恢复）。

### P0-2 teaching_intent
| 文件 | 位置 | 作用 |
|---|---|---|
| `FAS-Cognitive/self_model.py` | `_detect_teaching_intent`+`_TEACHING_PATTERNS` | 教学语境判定（纠正 Haru/要求记住/教授概念三类正则；观点/经历/寒暄负向前缀排除；宁漏勿滥）。**住 self_model 而非 app**：app 是装配大脚本，逻辑下沉保证测试可隔离导入 |
| `app.py` | `_auto_consolidate_curiosity_knowledge` | 新参数 `teaching_intent=False`；节点 extra_attrs：teaching=True 记 `teaching_intent`+`taught_by_user`；**否则不再打 taught_by_user**（w_scale≥1 一刀切收紧——旧图不动） |
| `app.py` | 主管线调用点 | `_detect_teaching_intent(text)` 联合判定（确有沉淀才打标） |

**纪律**：VALID_SOURCES 枚举未动（chat_inference 未使用）；teaching_intent 不提升可信度（仅来源语义）；无字段膨胀（一个布尔）。

### P0-3 打字暂停
| 文件 | 位置 | 作用 |
|---|---|---|
| `FAS-Cognitive/qq_channel.py` | `__init__`/`on_event`/`user_typing_active` | notice 事件宽松匹配 input_status/typing（白名单用户）→ 60s 窗口状态戳；限频 debug 日志记录真实格式（待实测收紧）；**用户真实消息到达立即清除 typing**；60s 超时=事件丢失保护 |
| `FAS-Cognitive/continuous_cognition.py` | `tick_express_check` 开头+`_user_typing_active` | typing 活跃→本拍挂起主动表达评估（log `deferred_user_typing`）；**挂起≠取消**：念头形成/记忆/思考全部照常；provider 注入式（测试不注入即不启用）；开关 `user_typing_pause_enabled` 默认开 |
| `app.py` | 装配处 | `cc.user_typing_provider = qq_channel.user_typing_active` |

### P0-4 里程碑钩子 + 评估短路
| 文件 | 位置 | 作用 |
|---|---|---|
| `FAS-Cognitive/self_model.py` | `update_user_relationship` | important_experiences 首次入账→落普通图谱节点 `里程碑: X`（episodic、weight 0.3、属-用户关系边）——经扩散自然参与认知，**不造 CI、不强制表达**；幂等 |
| `FAS-Cognitive/continuous_cognition.py` | 表达循环 hub_only 段 | **仅此一处短路**：hub_only 判定是纯 basis 属性（零时间依赖），缓存键 (ci.id, basis 集, last_change_ts)——新证据/合并必变键；命中即行为等价复用（省每拍重复普查），缓存 64 条兜底清空 |

**未实施项（安全不能证明就不短路）**：duplicate_recent（30min 时间窗语义，判定随时间翻转可能）、eligibility_no_evidence（依赖 ev 普查但位于深层分支，收益/侵入比不合算）——原样保留每拍重算（成本=纯 Python 微秒级，取证已证 LLM 侧无浪费）。

## 2. 测试结果

- `tests/test_machine_life_p0.py`：**29/29 ALL PASS**
  - P0-1 十一用例：单反例只记账/双独立生成候选/同事件重复幂等/同事件换措辞幂等/推测引用丢弃/不可锚定零计数/人工拒绝语义/人工批准 adjust/冷却期拒绝/重启恢复/belief 零触碰
  - P0-2 七用例：纠正/记规则/教概念→教导；观点/讲述经历/闲聊/空文本→非教导
  - P0-3 九用例：初始无/进入/持续/超时窗口/丢失恢复/消息到达解除/非白名单忽略/provider 缺失故障安全/接通联动
  - P0-4 三用例：里程碑落图不造 CI/幂等/hub 判定时间无关性（缓存前提）
- 回归：p514/p514b/p517/p518 ALL PASS；express_pipeline 24/24；evidence_dedup exit 0。

## 3. 失败案例（如实记录）

1. **测试 import app 事故**（已修复）：首版测试 `from app import _detect_teaching_intent` 触发 app.py 全量装配——加载生产图（14,849 节点）并启动认知循环 141 秒，退出时把测试进程内存态写回 `data/runtime_graph.json`（00:53:04）与 `chat_log.json`（00:52:20）。**处置**：函数迁至 self_model（逻辑不下沉到装配脚本）；测试禁止 import app；**主进程（24472）自始至终在跑、持有权威内存态，其下次保存会覆写测试进程残留**——数据无丢失，但这是本报告记录的最重要的测试卫生教训。
2. 首跑 P3-f/g/i 假失败：测试夹具用了非标准消息段格式（`{"type":"text","text":…}`，OneBot 标准是 `data.text`）——实现正确、夹具错，修正后全绿。

## 4. 未解决 / 待真实运行验证
- typing 事件的真实字段格式（宽松匹配+诊断日志已埋；等 QQ 恢复后按日志收紧）。
- 反例候选的实际产出率与审批体验（反思 LLM 是否愿意产出该 type、锚定命中率）。
- teaching_intent 的识别精度（正则保守，宁漏勿滥——首轮运行后按 false negative 样本扩模式表）。
- FAS 主进程未重启：新代码未生效（重启动作留待与 QQ 恢复同批进行）。

## 5. 回滚方法（逐项独立）
- P0-1：审批 API 的 `preference_downgrade` 分支删除即停（记账/锚定函数无副作用可留）；reflection prompt 新节删一段。
- P0-2：调用点去掉 `teaching_intent=` 参数（恢复默认 False=不打标）；_detect_teaching_intent 留存无害。
- P0-3：`user_typing_pause_enabled=false` 一键关；或删装配行。
- P0-4 短路：`self._eval_shortcut = {}` 清空即回原行为（或注释短路块）；里程碑：update_user_relationship 钩子段注释。

## 6. 第二批机制研究（只设计，未实施）

### 6.1 引发边 observe 通道
- **它表达什么**：`事件-[导致(causal_relation)]→情绪` 是**因果声明**（"这段经历引发了这种情绪"），不是情绪强度本身。当前 weight=创建常数 0.7（hebbian 白名单不含 causal——**复核已证**）。
- **是否需要动态权重**：需要的是"关联强度"=该事件-情绪对被**再次共同经历/被语义佐证的次数**——这恰是 `observe()` 语义（n_observations 累积、来源窗口）而非 hebbian 共激活。方案：emotion_resonance 命中既有边时调用 `edge.observe(source="resonance")`——不进 hebbian 白名单、不碰 weight 演化、只加计数。**避免错误归因**：只有语义佐证命中才 observe（结构命中不算）；n_observations 只作 M2 排序键，不改闸行为。
- **与 semantic/emotional 边区别**：semantic 边=知识共现（hebbian 可强化权重）；emotional=情绪-自我附着；causal=事实性因果声明——**计数可演化，权重不应漂移**（因果是陈述不是强度）。
- **验证**：隔离图 A/B——同事件二次共振→n_observations=2→M2 排序前置；长期价值看 M2 回捞与人工判的相关性（阶段五 Q2）。

### 6.2 反刍熔断（机器版 RIF）
- **原则**：降低可达性，不销毁经历。
- **设计**：M2 命中计数器（内存/图上轻量账）：同 (情绪,事件) 对 48h 内第 2 次命中→该对在 M2 排序乘性折减 0.5；第 3 次→0.25（地板）。**重要记忆保护**：hebbian 高权（>1.0）或 commitment 关联的事件豁免；**恢复机制**：7 天无重复命中→折减衰减归一（记忆自然"痊愈"）。
- **依赖**：无（纯 M2 内部）；先行观察项=阶段五 Q5（重复回忆）。

### 6.3 情绪调制巩固
- **理论**：McGaugh——唤醒调制巩固强度（情绪记忆更持久），非记录内容。
- **FAS 对位**：Hebbian ε 是唯一的"巩固"原语，但与情绪无关。
- **设计**：**不做**"调 ε 时读情绪"（耦合点错——hebbian 在扩散层，情绪语义在图节点层）；改为**边类别系数**（P1-4 原案）：config 里 emotional_relation 类 ε 系数（如 ×2，cap 不变）——情绪-自我附着边强化更快=情绪经历更持久，**零代码分支**（hebbian 已按类别白名单读 config）。
- **区分情绪价值与事实可信度**：巩固只影响"记得多牢"（边权/可达性），**绝不**影响"是不是真的"（provenance/置信分离——纪律红线）。
- **强负面情绪污染防护**：cap（±2.0/hebb_w0 基线封顶）+soft_forgetting（self 空间除外）+6.2 熔断——三层已有或已设计。
- **依赖链**：observe 通道（6.1）先行 → 否则 emotional 边强化的是"情绪→Self"附着而非"事件-情绪"关联，效果打折。

## 7. 交付状态对照任务书 §八
1. P0 四项接通 ✅（代码+单测；运行验证待 QQ 恢复）
2. 独立验证 ✅（29/29+逐项回滚）
3. 未破坏既有机制 ✅（回归全绿；闸原则未动）
4. 形成侧基线 ✅（FORMATION_BASELINE，含数据覆盖期声明）
5. 非沟通类缺失原因 ✅（充能不对称——20 拍出局；形成瞬间无 kind 日志=诚实缺口）
6. 第二批研究 ✅（三项设计+依赖链，未实施）
7. 依赖链 ✅（observe→巩固；熔断独立；第一批五项无依赖可并行）
