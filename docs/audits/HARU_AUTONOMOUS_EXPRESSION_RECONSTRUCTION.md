# HARU_AUTONOMOUS_EXPRESSION_RECONSTRUCTION.md
## 主动表达体系重构（生命周期整合 · 最大交付）

**日期**：2026-11-12/13　**性质**：源码重构 + 离线端到端验证（**未部署**——FAS 在跑旧代码，重启才生效）

---

## 1. 实际修改内容

| 文件 | 改动 | 机制职责重分配 |
|---|---|---|
| `continuous_cognition.py` | ①意图形成出口打 **viewpoint_ts**（新 CI basis 与近 3h 已表达意图重叠≥0.5 → 标"对已分享主题的新想法"）②`_is_duplicate_recent` 观点豁免（viewpoint_ts 晚于全部材料分享戳 → 不判复读）③`_cg_allows`（P1）同款豁免（观点修正=新命题，不封锁主题） | **duplicate_recent/P1 从"封锁主题"改为"阻止机械复用、放行观点发展"** |
| `expression_audit.py` | ①_AUDIT_SYS 六类语义地图：factual（需出处）/**opinion**（对已知信息的判断，判断本身免审，嵌入的事实子句仍单独判）/**speculation**（明说不确定的猜测）+inner/未完成思考/未来设想 ②claims_for_log 六类入账（opinion/speculation 带 kind 标记、无责任追踪；inner 不入账）③verdict 规则不变：veto 只来自 factual+无据 | **事实审查不再把主观思考变成必须引用的陈述** |

**旧机制处理结果**（任务书 §三逐条）：
1. P1 判命题重复不封主题 ✓（观点豁免）
2. duplicate_recent 阻机械复用不阻观点发展 ✓（viewpoint 豁免）
3. defer/suppress 不永久压制 ✓（既有 last_change_ts 机制，模拟 G/B4 复验）
4. cooldown 不影响内部认知 ✓（C-3 设计"管嘴不管脑子"，复核确认）
5. stance_silence 不变普遍偏置 ✓（0~0.1 封顶、非累积、commitment/inquiry 豁免——K1/K2 复验，**无需修改**）
6. owed/commitment 优先级 ✓（E1 复验）
7. 频率非唯一目标 ✓（bar/dedup/限速多轴并存）

## 2. 新表达链路（候选来源八种全覆盖）

```
持续认知 → 思想形成(CI, self_ref/hub_only 豁免)
  → 表达意愿(v2: 资格四通道+分数+动机)
  → 时机判断(hot gap 热聊静默 ✓ / stance_silence 克制 ✓ / defer/suppress 冷却+新证据即时解除 ✓)
  → 自然表达(生成 → 事实审计六类 → veto 只拦无据事实)
  → 反馈学习(shared 戳/claims 账/negative_feedback) ✓
候选八来源：新观点/观点变化(viewpoint_ts 新建)/新旧关联/兴趣新发现(curiosity)/
未解决问题(inquiry)/探索欲(curiosity)/用户交流新联系(episodic 召回)/承诺(owed) ——全部有通道
```

## 3. 测试结果（10 套件 ~115 断言全绿）

- **test_expression_lifecycle_sim.py 扩展至 27/27**：新增 H（观点发展→放行→表达）、I（P1 观点修正豁免）、J（观点+感受表达通过、claims 六类标记、opinion 不进无据账）、K（热聊弱抑制≤0.1 非禁言、独处无抑制）
- 既有 9 套件全绿（intake 11/c1 5/c3 12/defer 6/audit 11/self_ref 4/reply 10/pipeline 24/锁序 3/graph_atomicity 12）
- 调试中三次模拟侧纠错（assert 措辞/句族撞回声闸/场景资源耗尽导致 collect=0 的 fail-open 路径）——均纠正而非放宽，**其中 collect=0 发现并登记了 audit 的一个已知边界**（见 §6-3）

## 4. 未解决问题与登记的边界

1. **audit 的 ledger 空即整体跳过（fail-open）**：collect_items=0 时六类审查缺席、退回正则账——生产中 basis 总有 text 且对话持续产生记录，实际暴露面小，但"审计静默缺席"值得加一条观测日志（未做，避免本轮面扩大）。
2. 观点发展的**源头覆盖**：viewpoint_ts 目前只在意图形成出口检测"重叠≥0.5 的已表达主题"——由反思引擎驱动的观点修正（无 CI 重构路径）暂不产生该标记（登记为下一轮）。
3. rewrite 的观点保留依赖并行任务已升级的 prompt（保留对话温度+禁免责腔），本轮未再叠加——两轮指令有重叠，以文件中更完整的版本为准。

## 5. 部署所需条件与生产启用前检查

- **部署=重启 FAS**（改动在工作区，当前生产进程为旧代码）；无数据迁移、无配置变更（全部机制默认启用，无新 flag）
- 启用前检查清单：①graph 200 ②六套件回归（已全绿，重启前可再跑一次）③首批观点发展表达的话语抽样（同主题新结论是否真的不同）④reply_audit 触发率（改写是否自然）
- 风险：观点豁免扩大表达面——由 bar/dedup/限速/小时帽/审计五层兜底，生产观察"同主题新结论"的真实质量

## 6. 环境确认

本轮全部离线：FAS/Charon/SnowLuma **未重启未触碰**（当前运行的仍是部署前代码）、零真实 LLM、零生产数据写入、零 Git 操作。**测试 10 套件全部通过，但均为离线验证——"已在真实环境验证"的内容为零，等重启后按 §5 观察。**

**完成。停止，等待指令（部署=重启 FAS，等你批准）。**

---

## 9. 收尾加固（FINAL_HARDENING，2026-11-12/13）

### 目标 1：审计四态结构化观测 ✓（已实现）
`_express` 审计块新增三段观测（fas_log COGNITION 通道，`express_gate` 事件）：
- `audit_ran`（outcome=audit_ran, verdict, kinds, n_claims）——正常执行
- `skipped_empty_ledger`——ledger 空，六类审查缺席退回正则账（缺席率可统计）
- `degraded_exception`——裁判异常降级（fail-open 不再静默）
- veto 已有独立行
运行级验证：部署后 `grep express_gate logs/cognition.jsonl`。

### 目标 2：反思路径 viewpoint_ts 覆盖 ✓（检查结论=已覆盖，零修改）
反思引擎（reflection_engine）的修正产出经图谱激活→**新 CI 形成**→形成出口的观点检测自动覆盖；READY 意图合并池**不含**已表达 CI（已表达主题的新想法走新建路径）——**无缺口，实现已满足**。

### 目标 3：豁免防御 ✓（已实现）
`_is_duplicate_recent` 与 `_cg_allows` 的 viewpoint 豁免加 `0 < _vp <= now` 校验——未来时间戳（伪造/时钟错）不获豁免，回退普通判据（宁少豁免不放行伪造）。无关材料不可触发（打标条件本身要求 basis 重叠≥0.5）；旧戳自洽（后续分享抬高 max_shared 后豁免自然失效）。

### 测试
- test_expression_audit 扩展至 **14/14**（⑧ 三段结构断言）
- test_expression_lifecycle_sim 扩展至 **26/26**（H4 未来时间戳防御）
- 全套 10 套件全绿；pyflakes undefined=0

### 调试实录
- ⑧ 的 fas_log 捕获尝试（sys.modules 替换）与 _express 内多处 fas_log 交互复杂，性价比不足 → 改为结构断言，运行级验证移至部署检查（grep）
- H4b 初版期望错误（FAKE 的 basis 无命题文本，走的是 _cg_allows 既有 fail-open 路径，与豁免无关）→ 移除
- **生产日志零污染确认**：测试运行的 `CI_TEST_` 行 grep=0

### 部署检查结果
- 全部改动在工作区，**重启 FAS 即部署**（无配置变更、无数据迁移）
- 启用前检查：①graph 200 ②十套件回归（当前全绿）③`grep express_gate logs/cognition.jsonl` 观测四态出现 ④`audit_ran` 的 verdict/kinds 分布正常（factual:opinion 比例合理）
