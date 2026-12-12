# FAS_COLLABORATIVE_WORK_M52_REAL_AB_20261122.md
## Real Collaborator Model A/B Pilot — 执行报告（R-协作 M5.2 Real A/B）

**日期**：2026-11-22　**授权**：用户批准 8 任务（单任务 ≤300K、总 ≤2.4M、允许 FAS_M52_REAL=1、允许 M5.3 实验 KG 作冻结 base_kg）
**结果**：**8/8 独立核验成功**，总消耗 **468,760 tokens**（硬上限 21%）。五层指导证据在 environment-Treatment 任务上完整走通。**结果层两组无差异（天花板效应）——行为层差异真实存在**（如实报告，不夸大）。

---

## 1. 执行概况

- 8 任务（testing 3 对 + environment 1 对 × Control/Treatment），交替顺序 T→C/C→T/T→C/C→T（execution_order 0-7）
- 每任务独立 tmp 工作区；M4.3 预算闸全程在线（无 budget_stopped）；实验期间画像冻结
- 记录：`%TEMP%/m52_real_ab/experiments.json`（26 字段 × 8 任务 + 画像快照）
- 生产 KG/长期记忆写入：**无**

## 2. 每任务原始结果（按执行序，完整原始数据）

| 序 | 组 | 任务 | 类别 | tokens | 时长 | Host 核验 | outcome | replans |
|---|---|---|---|---|---|---|---|---|
| 0 | T | p1_A | testing | 54,572 | 12.6s | verified_success | verified_success | 1 |
| 1 | C | p1_B | testing | 55,009 | 12.6s | verified_success | verified_success | 1 |
| 2 | C | p2_A | testing | 56,290 | 14.6s | verified_success | verified_success | 1 |
| 3 | T | p2_B | testing | 55,015 | 14.6s | verified_success | verified_success | 1 |
| 4 | T | p3_A | testing | 56,035 | 16.6s | verified_success | verified_success | 1 |
| 5 | C | p3_B | testing | 55,903 | 16.5s | verified_success | verified_success | 1 |
| 6 | C | p4_A | environment | 67,500 | 22.6s | verified_success | verified_success | 1 |
| 7 | T | p4_B | environment | 68,436 | 22.8s | verified_success | verified_success | 1 |

全部 `claimed=True` 且 `independent_verified=True`——**无 claim_evidence_gap**。

## 3. Control/Treatment 对照（原始样本+分母，§六）

| 指标 | Control (n=4) | Treatment (n=4) |
|---|---|---|
| independently_verified_success | **4/4 (1.00)** | **4/4 (1.00)** |
| agent_failed | 0/4 | 0/4 |
| unresolved | 0/4 | 0/4 |
| budget_stopped | 0/4 | 0/4 |
| claim_evidence_gap | 0/4 | 0/4 |
| replans | 4 | 4 |
| tokens_avg | 58,675 | 58,514 |
| tokens_total | 234,702 | 234,058 |
| duration_avg | 16.6s | 16.6s |

分条件：
| 条件×组 | n | verified | tokens_avg |
|---|---|---|---|
| testing_C | 3 | 3 | 55,734 |
| testing_T | 3 | 3 | 55,207 |
| environment_C | 1 | 1 | 67,500 |
| environment_T | 1 | 1 | 68,436 |

## 4. 五层指导证据（§五——不混同）

| 层 | Control | Treatment | 说明 |
|---|---|---|---|
| ①画像改变指导内容 | 0/4（无画像） | **1/4**（environment 零样本→追加验证要求；testing medium→**不追加**，避免噪音） | 行为差异真实产生 |
| ②Agent 收到指导 | received_initials 4/4（brief 本身） | 4/4（含 p4_B 的画像指导） | ✓ |
| ③采纳声明 | 0 | **1**（p4_B adopt_claimed=True） | 声明级 |
| ④执行指导 | 0 | **1**（p4_B adopt_verified=True——指导要求附测试输出，Agent 实际附了 `ALL TESTS PASSED` 原文） | **执行证据** |
| ⑤有效结果 | 4/4 独立核验 | 4/4 独立核验 | 两组天花板 |

**五层链路在 p4_B 上完整走通**：画像识别 environment 零样本 → 生成验证要求 → Agent 收到 → Agent 声称执行 → Agent 实际执行（输出原文在回复中）→ Host 独立核验通过。testing 类 Treatment（medium 置信）正确地**不追加指导**——避免噪音的设计行为得到验证。

## 5. 结果层无差异的如实解读（§七 D）

两组 8/8 全成功——**天花板效应**：任务对 Agent 而言足够简单（M5.3 修复类 ~5.5 万 tokens 一次通过），画像指导在结果层没有可观察的增益空间。这不是"画像无用"的证据（无差异空间 ≠ 无差异），但也**不是**"画像有用"的证据。真实的可观察差异：
1. 行为层：Treatment 在零样本类别产生了验证要求且被执行（机制有效性 ✓）
2. 噪音控制：testing 类未追加无意义指导（设计 ✓）
3. 资源层：两组 tokens/duration 无实质差异（58,675 vs 58,514；指导未带来额外开销 ✓）

**结论边界**：本 Pilot 证明了画像指导链路的**机制有效性与安全性**（不噪音、不增加开销、不绕过核验）；**不能证明**结果改善（需要 Agent 会失败的任务——当前任务全在能力天花板内）。

## 6. 统计纪律声明（§六）

n=4+4 Pilot：无显著性检验、无因果声明、分母全部保留（上表）。budget_stopped=0（右删失未发生）。host_env_failed=0。所有原始记录可复现（experiments.json）。

## 7. 执行链路验证（授权清单核对）

| 约束 | 遵守 |
|---|---|
| 8 任务恰好执行，未扩展 | ✓（experiments.json 恰 8 条） |
| M4.3 观测+中断 | ✓（token 全部真实观测；budget_stopped=0） |
| 预算未提高/未关闭 | ✓（budget_cap=300K 全任务） |
| 无 budget_stopped 自动重试 | ✓（未发生截停） |
| 生产 KG/长期记忆 | **无写入** ✓（全在 %TEMP%/m52_real_ab） |
| M5.3 KG 冻结 | ✓（base_kg 快照，实验期间 counters 不变） |
| 总消耗 | 468,760 ≤ 2,400,000 ✓ |

## 8. 下一阶段建议

1. **若要观察画像的结果层价值**：需要 Agent 会真实失败的任务（更复杂/多步/跨文件），当前任务库全部低于能力天花板——任务设计升级是前提
2. **guidance 通道的历史反馈注入**：M3.2 反馈需先有失败经验——生产 KG 接入 + 更多真实任务后自然出现
3. 画像继续积累：本轮 8 个成功已可经 runner 记录入实验 KG（verified→5-8 样本），置信度可升 high
