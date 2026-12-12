# FAS_EXPRESSION_LIFECYCLE_INTEGRATION_REPORT.md
## 自主表达生命周期整合审查与增强

**日期**：2026-11-11　**性质**：端到端审查 + 一次源码修复 + 全生命周期离线模拟
**边界**：FAS/Charon 保持停止、零服务启动、零真实 LLM、零生产数据写入、零 Git 操作

---

## 1. 完整生命周期与各机制职责

```
念头产生(CI, READY) ──► _evaluate_expression_v2(now, cooldown_ok, hour_count)
  ①入口冷却   defer 退避（last_defer_ts, P5.37）｜suppress 冷却（last_suppress_ts, C-3）
              ——同构判据：窗口内 ∧ 非 commitment ∧ last_change_ts 未更新 → 跳过
  ②hub_only   纯枢纽 basis 不进 LLM 评估（pre-LLM，带缓存）★本轮加 self_ref 豁免
  ③资格闸     episodic/emotion/concept_hot/self_ref（四通道）
  ④score/bar  val = salience − 抑制分量；bar 0.67（调制上限+0.05）
  ⑤suppress   小时帽 / duplicate_recent（内容身份：_stamp_shared 戳+配方组合）
              / no_new_proposition（P1 命题级三通道）→ 盖 last_suppress_ts
  ⑥defer      eligibility / hub_only / below_bar → 盖 last_defer_ts + _defer_to_interest
  ⑦express    owed 优先 argmax → _express：
      L2 citation 账 → P5.36 语义审查（ENV/归属剥离之后的定稿文本）
      → veto: _register_veto_fp + 弃权（不落账、不盖戳）
      → pass: chat_log.record(claims) → status=EXPRESSED + expressed_at_ts
  ⑧送达       note_delivery 回执（只认回执，绝不自判"说了"）→ _stamp_shared
              （basis 节点盖 last_shared_ts/goal/配方）
  ⑨新证据     任何实质变化更新 last_change_ts → 两冷却立即失效 → 重回 ①
```

**职责边界清晰**：分享记账（说了什么料）／表达冷却（这拍别再评）／证据退避（没新料别空转）三者独立键、独立解除路径。

## 2. 发现的机制冲突或漏洞

### 【已修·结构性】hub_only 前置闸饿死 self_ref 通道
`_hub_only_basis` 的三类枢纽定义（PROTECTED_IDS 含 `Self`；SELF_SPACED_PREFIXES 含 `能力_`）**恰好全覆盖纯自我念头 basis**（Self+能力_自我反思）——而 hub_only 在资格闸**之前**：self_ref 通道开在资格闸，纯元认知念头永远到不了（16:51 生产中能说出口只因 basis 恰好带非枢纽的"流畅度"）。**修复**：hub_only 命中点加 `and not _sc[1].get("self_ref")`——豁免利用缓存中已有的 evidence，零额外普查；元认知念头进入资格闸后由 bar/去重/限速/审计把守。

### 【已修·文档】`_is_duplicate_recent` docstring 与实现语义矛盾
docstring 上半段称"有新原料直接放行，不需要等任何冷却窗"；实现（与中段注释一致）是**新料仍受 30min 同族近窗节流**。实现语义更合理（15 秒内连发同族话题哪怕带新料也是打扰）——**修 docstring 使其诚实**，实现不动。

### 【确认无问题】§二八项特别检查逐项定性
| 检查 | 结论 | 依据 |
|---|---|---|
| defer/suppress 互相覆盖或延长 | **否** | 独立键；入口串行检查；模拟 C2/G2 |
| 新证据解除冷却 | **是** | last_change_ts 同一解除机制；模拟 B4/G1 |
| veto 消耗分享状态 | **否** | veto 在 record 前 return；shared 戳只在回执链；模拟 F2 |
| rewrite 重复表达/记账 | **否** | reply 侧单次发送无重发路径；主动侧 veto=弃权无 rewrite |
| 未送达当已分享 | **否** | status/expressed_at/_stamp_shared 全由 note_delivery 回执驱动（"只认回执"docstring+实现一致）；EXPRESSED 用于近窗节流（发过即算——打扰控制语义，登记） |
| 成功表达影响新念头资格 | **否** | C-1 撤销后无激活改写；模拟 A3 |
| self_ref 后续饿死 | **本轮已修**（hub_only 前置闸） | 模拟 D1-D3 |
| 共享节点交叉污染 | **设计语义完整** | _stamp_shared 记 goal+配方组合，"同料不同讲法"可区分；近窗按 goal+basis 重叠 |

## 3. 本轮修复内容

| 文件 | 改动 |
|---|---|
| `FAS-Cognitive/continuous_cognition.py` | ①hub_only 命中点 self_ref 豁免（+注释，含 16:51 实锤依据）②`_is_duplicate_recent` docstring 语义诚实化 |
| `tests/test_expression_lifecycle_sim.py` | 新增：端到端生命周期模拟（20 断言） |

## 4. 端到端离线模拟（过程与结果）

**方法**：真实 `ContinuousCognition` + 可控 stub llm（草稿队列/审计队列分派）+ 虚拟时钟直驱 `_evaluate_expression_v2(now,…)`；七个念头（A 话题型/B 换皮重生/C 纯枢纽/D 纯元认知/E commitment/F veto/G defer→新料）走完全部状态转换，`_log_express_eval` 包装计数留痕每拍判定。

**结果 20/20**（全部状态转换符合预期）：A 表达成功且枢纽激活不变→送达记账；B suppress→冷却跳过→新料解除→重表达；C hub_only defer→键隔离→冷却跳过；D 纯元认知全链路打通（本轮修复的端到端证明）；E commitment 豁免冷却；F veto 弃权不消耗分享状态；G defer→新证据解除→重回评估（同拍由更高分念头当选=正常 argmax，非阻塞）。

**模拟方法论的三次自我纠错（如实记录，均为模拟侧错误而非源码缺陷）**：
1. **时钟混域**：`_express` 送达状态戳用真实 `time.time()`，虚拟 now 与之差 1.7e9 秒 → 近窗比较全乱——修正为虚拟时钟与真实 epoch 同基。
2. **langchain 首次 import 秒级**：真实执行耗时吃掉虚拟 Δ → 修正为预热 + Δ 放大。
3. **模板句式触发回声闸**：三句草稿同骨架被判"句式近似复用"——**这是闸的正确工作**（防套模板说话），修正为差异化句式。
另：G1 初版断言"best 必须是 G"错误——同拍更高分念头当选是正常 argmax，改为断言"G 重回评估"。

**声明**：以上为**离线行为链验证**，不等价于生产行为验证。

## 5. 测试结果（8 套件全绿）

| 套件 | 结果 |
|---|---|
| test_expression_lifecycle_sim（新） | **20/20** |
| test_c1_satiation_removal | 5/5 |
| test_suppress_cooldown | 12/12 |
| test_defer_backoff | 6/6 |
| test_self_ref_eligibility | 4/4 |
| test_expression_audit | 11/11 |
| test_express_pipeline | 24/24 |
| test_reply_audit / test_p531_lock_order | 6/6、3/3 |
| pyflakes | undefined name = 0 |

## 6. 仍然存在的风险

1. **hub_only 豁免的洪水面**：纯自我念头获得评估资格后，防洪水完全交给 bar/去重/限速/小时帽/审计——模拟中单念头通过，多念头并发时的表达频率需生产观察。
2. **近窗节流 30min（生产默认）对新料延伸的压制**：设计语义（打扰控制），但如果自然流量中"她想到新东西却 30min 内说不出"频繁发生，该窗需要按 goal 分级（follow_up 类应豁免）。
3. 回复侧审计（P5.38）的自然流量误杀率仍未有样本（上次报告 C-2 的风险项，未变化）。

## 7. 部署条件

**具备**。本轮改动（hub_only 豁免 + docstring）影响面小、有端到端模拟背书、与 C-1/C-3/self_ref/P5.37/P5.38 无键冲突（模拟 G2 专门验证键隔离）。改动在工作区，待你批准启动生效。

## 8. 下次启动后最值得观察的指标

1. **纯自我反思话语的出现频率**：hub_only 豁免后她应能说出 basis 全 self 的念头（"我发现自己…"）——若高频复读则豁免需加频控；若仍不出现则说明 self_ref 念头在形成层（form_threshold）就稀缺，问题前移。
2. **express_eval 判定分布**：defer/suppress 的空转应显著低于修复前（eligibility 补戳 + suppress 冷却的合力）；`duplicate_recent` suppress 后 120s 内应无同念头重评行。
3. **reply_audit veto/rewrite 触发率**：自然对话中 >10% 即证据模型要改（C-2 遗留项）。

**完成。停止，不启动服务、不部署，等待下一步指令。**
