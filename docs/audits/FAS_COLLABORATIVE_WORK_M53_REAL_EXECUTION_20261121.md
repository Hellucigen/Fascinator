# FAS_COLLABORATIVE_WORK_M53_REAL_EXECUTION_20261121.md
## 真实协作积累执行报告（R-协作 M5.3 Real Execution）

**日期**：2026-11-21　**授权**：用户明确批准 p1_A/p2_B/p3_A 三任务（单任务 ≤300K、总 ≤900K）
**结果**：**3/3 独立核验成功**，总消耗 **188,304 tokens**（上限 21%），画像从"0 核验样本"演进到 **3 个真实独立核验成功**（conf=medium）。

---

## 1. 执行前检查（授权范围确认）

| 检查 | 结果 |
|---|---|
| OpenHands Server | ✓ 活跃（uptime 3419s，1.63.1） |
| Qwen3.8-flash 配置 | ✓（data/llm_secret.json，同 M4.1 起配置） |
| 任务列表 | ✓ 恰好 p1_A/p2_B/p3_A（脚本 `chosen` 硬编码） |
| 预算保护 | ✓ runner 无 cap 覆盖参数（grep=0），默认档 300K 生效；M4.3 观测+中断在线 |
| 实验隔离 | ✓ 实验 KG/台账/工作区全在 `%TEMP%/m53_accumulate`；生产 ledger mtime 不变（Oct 23 21:55——旧残留非协作数据，本次入口不引用） |

## 2. 每任务实际结果（§交付清单）

| 任务 | tokens | 执行时长(台账/墙钟) | Host 独立核验 | claimed | ledger | independent | outcome |
|---|---|---|---|---|---|---|---|
| p1_A（sub 加减号） | **54,808** | 14.4s / 19.6s | **verified_success**（退出码 0+预期输出） | True | True | **True** | verified_success |
| p2_B（safe_abs 负数） | **54,832** | 14.3s / 19.2s | **verified_success** | True | True | **True** | verified_success |
| p3_A（get_name 缺键） | **78,664** | 16.5s / 21.3s | **verified_success** | True | True | **True** | verified_success |
| **合计** | **188,304** | | | | | | |

- **verified_success 数量：3/3**（每个都由宿主 subprocess 独立运行测试确认，非 Agent 自述）
- **无 unresolved、无 budget_stopped、无环境故障**（三态全部干净）
- guidance adoption：本轮无历史反馈 → guidance_append 为空 → `guidance_tasks=0`（无指导可采纳——如实记录，非缺失）
- decisions 全部 CONTINUE→COMPLETED（无 REPLAN、无轮询超时）

## 3. 协作者画像执行前后变化

| 维度 | 前（21 历史快照） | 后（3 真实任务入图） |
|---|---|---|
| sample_n | 21（全 unresolved） | **3**（实验 KG；3/3 独立核验成功） |
| independent_verification_count | 0 | **3** |
| capability.testing | 无 | attempts=3, **verified_success=3**, failed=0, unresolved=0, **conf=medium, unknown=false** |
| resource | unobservable=21 | **completed_n=3, token_avg=62,768, token_max=78,664** |
| uncertainty.confidence | low | **medium**（派生：3 样本 3 独立核验） |

快照序列（每任务后）：indep 0→1→2、conf None→very_low→low→medium——**置信度随证据质量演进，未被人为拉高**。
完整视图：`%TEMP%/m53_accumulate/collaborator_view.json`。

## 4. 执行中发现并修复的真实缺陷

1. **`_task_id` 同类任务 dupe（M0 既有缺陷，本轮实锤）**：brief 在批准时才注入 constraints，propose 时的 hash 无内容区分度 → 第二个同类委派任务永远 dupe、Agent 根本不执行。修复：hash 加入 utterance（同 utterance 重试保持幂等）。
2. **p2_B/p3_A 首轮未真实执行**（dupe 所致，Agent 零运行、零 token）→ 清除两条非真实执行记录后按授权完成真实执行（**不是**预算截停重试，也不是重复消耗）。
3. **幂等保护新增**（`already_done`）：修复 hash 后防止 p1_A 重复消耗——重跑验证 6 处幂等跳过、零重复 token。
4. M53 记录构造遗漏 `usage_observable` 字段 → 补齐（三任务均 True）。

## 5. 数据与隔离核对（授权清单 §8）

- task_id 幂等：重跑 6 处幂等跳过、experiments.json 任务数恒 3 ✓
- 数据隔离：生产 ledger/tasks mtime 不变 ✓；实验数据全在 `%TEMP%/m53_accumulate`（experiments.json / C_tasks.json / C_ledger.json / collaborator_view.json / ws_*）✓
- token 上限：单任务 ≤300K ✓、合计 188,304 ≤900K ✓
- 生产 KG 写入：**无** ✓

## 6. 未解决问题与边界

1. **guidance 维度暂空**：本轮任务无历史反馈指导——behavior 维度需后续带指导的任务（M3.2/M5.1 通道）填充
2. **画像只在实验 KG**：3 个真实样本未入生产 KG（生产接入待授权 rebuild）；M5.2 A/B 需将本实验 KG 作为 base_kg 传入 runner
3. **_task_id 修复影响面**：新任务 id 含 utterance——历史记录的旧格式 id 不受影响（id 幂等键按 task_id 存续）
4. **样本量**：3 个 verified_success → conf=medium 封顶（high 需 ≥5 样本 ≥3 独立核验——派生纪律不放宽）

## 7. M5.2 A/B 就绪状态

**就绪**：真实画像现含 3 个 testing 类独立核验成功样本（≥2 门槛达成）→ Treatment 可产生"历史支持较充分"的能力措辞与 **profile_guidance 不追加**（高置信路径）的真实对照——也可构造低置信类别（environment 无样本）验证保守指导路径。启动仍需单独授权（M5.2 闸门保持关闭）。
