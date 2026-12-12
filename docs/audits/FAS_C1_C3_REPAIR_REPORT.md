# FAS_C1_C3_REPAIR_REPORT.md
## C-1 分享饱回退 + C-3 suppress 冷却（定点修复报告）

**日期**：2026-11-11　**性质**：定点源码修复 + 隔离回归，零服务启动（FAS/Charon 维持停止），零生产数据写入，零 Git 操作

---

## 1. C-1 原实现位置与撤销范围

- **原位置**：`FAS-Cognitive/continuous_cognition.py` 成功表达出口（`logger.info("[CC] 主动表达…")` 之前）——遍历 `ea["basis"][:6]`，对 semantic/self 空间节点 `activation *= 0.5` 并打 `[CC] 表达饱` 日志。
- **撤销方式**：整块移除，原地留撤销说明注释（记录决策依据与三层机制的职责归属）。该块为独立插入、不与其他机制共用代码，无需拆分。
- **未触碰**（按要求逐一确认）：`_stamp_shared`（cc:1654，调用点在 note_delivery 送达回执 cc:~4028）、`_has_new_evidence`（cc:1711）、`_is_duplicate_recent`（cc:2091）、self_ref 资格闸、意图衰减、Hebbian/激活传播——全部原样。
- **盖戳确认**：成功表达仍正常盖戳（行为测试 ④：basis 节点 `last_shared_ts` 被 `_stamp_shared` 正确盖上）。
- **新证据确认**：未分享过的新 basis 节点出现 → `_has_new_evidence=True`（测试 ⑤）。
- **枢纽确认**：表达成功后 `用户`（semantic）/`Self`（self）节点激活**一字不变**（测试 ②，前后快照相等）。

## 2. C-3 原调用链与新 cooldown 机制

**原链路（缺陷）**：v2 评估循环 → `_is_duplicate_recent`（cc:2278）等三源判 suppress（小时帽 / duplicate_recent / P1 命题级去重）→ 统一出口只对 `verdict=="defer"` 盖 `last_defer_ts`（P5.37）——**suppress 什么都不盖** → 证据不变时每拍全量重评（审查实锤：16:56 同一 CI 6 拍连评，间隔 2.6s）。

**新机制（与 P5.37 完全同构、独立键）**：
1. **出口盖戳**：统一出口新增 `elif verdict == "suppress": ea["last_suppress_ts"] = now`——三源一次覆盖；不调 `_defer_to_interest`（意图状态/衰减不动）。
2. **入口冷却**：defer 退避块旁新增同构判据——`last_suppress_ts` 存在 ∧ 非 commitment ∧ 窗口内（`expression_suppress_cooldown_s`，默认 120s）∧ `last_change_ts <= last_suppress_ts` → 跳过本拍。
3. **配置**：`cfg.setdefault("expression_suppress_cooldown_s", 120)`（与 defer_recheck 并排）。

**语义保证**（任务书 9 条逐项）：新证据（`last_change_ts` 更新）立即失效 ✓；commitment 豁免 ✓；不改变意图自然衰减（不触 `_defer_to_interest`/decay）✓；不改变 P5.37 defer 逻辑（独立键、defer 分支原样）✓；不改变 duplicate_recent 判定语义（只加冷却，判定式未动）✓；永不永久压制（窗口到期自动恢复）✓；时间戳持久化沿用 `ea`（extra_attrs 随图谱保存，与 defer 同机制，零新存储系统）✓；纯时间戳比较、不持 KG 锁调外部锁域 ✓。

## 3. 新旧行为差异

| 场景 | 旧行为 | 新行为 |
|---|---|---|
| 表达成功 | basis 6 节点激活×0.5（含 用户/Self） | 激活不动；仅既有三层机制记账 |
| 同一念头 suppress 后 | 每拍全量重评+打日志 | 120s 冷却内跳过；新证据立即重评 |
| 身份枢纽能量 | 随表达指数衰减（"越说越沉默"） | 不受表达影响 |
| defer/suppress 状态 | defer 有退避、suppress 无 | 两键独立、互不污染、同构解除机制 |

## 4. 测试结果（全部通过，含三次测试侧纠错）

| 套件 | 结果 | 说明 |
|---|---|---|
| **test_c1_satiation_removal.py**（新） | **5/5** | 源码零残留 + 行为级（真实 KG+stub llm 完整 pass 表达→激活不变）+ 三层机制原样 |
| **test_suppress_cooldown.py**（新） | **12/12** | 真值表 7 场景 + 源码结构断言 5 项（剥注释行解析，防注释措辞误报） |
| test_defer_backoff | 6/6 | 既有，未回退 |
| test_expression_audit | 11/11 | 既有（_express 全链路 stub） |
| test_self_ref_eligibility | 4/4 | 既有 |
| test_express_pipeline | 24/24 | 既有（直跑风格） |
| test_p531_lock_order | 3/3 | P5.31 锁序回归 |
| pyflakes | undefined name = 0 | 静态 |

**测试侧纠错记录（未放宽任何断言，三处均为测试自身错误）**：④ 初版断言 `_stamp_shared` 盖在 CI 上——实现在于 **basis 节点**（设计如此，cc:1661 docstring："长生话题才是复读检测的记忆"），改断言对象；⑩⑫ 初版 split 解析把**解释性注释**算进代码体（注释里提到键名），改为剥注释行后断言；⑤ 初版用 `born_ts` 模拟新证据——`_node_born` 实际读 `created` 串，改为生产主形态（未分享过的新 basis 节点）。

## 5. 与近期改动的冲突

**无冲突**。C-1 撤销恰好消除与 self_ref 的潜在叠加（self_ref 放开的自我反思念头若再被砍用户/Self 会加速沉默）；C-3 与 P5.37 键独立、判据同构，入口两块冷却串行检查（defer 先、suppress 后），任一命中即跳过，语义无歧义。reply 侧审计（P5.38）与 activities/projects（按要求）未触碰。

## 6. 实际修改文件清单

| 文件 | 改动 |
|---|---|
| `FAS-Cognitive/continuous_cognition.py` | C-1 撤销块（-19 行逻辑 +说明注释）；C-3 三处（cfg 默认键 / 入口冷却块 / 出口 elif 盖戳） |
| `tests/test_c1_satiation_removal.py` | 新增（5 断言） |
| `tests/test_suppress_cooldown.py` | 新增（12 断言） |

**未修改**（按要求）：expression_audit.py、activities.py、projects.py、app.py、生产配置/数据。

## 7. 尚未验证的风险

1. **生产行为未实测**（FAS 停止中，按边界未启动）：suppress 冷却的实际降频幅度、与 defer 退避叠加后的评估节奏，需下次启动后由 express_eval 日志分布验证。
2. **防复读效果回归观察**：撤销分享饱后，"同一话题反复说"完全交回既有三层——若自然流量中换皮复读复发，说明三层机制的窗口/判据需要调参（而不是恢复第四层）。
3. `expression_suppress_cooldown_s` 默认 120s 是拍的（与 defer 同值）；若小时帽场景下重评仍显频繁，可独立调大该键（flag 级回滚/调参路径已具备）。

**完成。停止，等待下一步指令。**
