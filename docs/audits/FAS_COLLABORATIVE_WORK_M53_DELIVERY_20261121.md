# FAS_COLLABORATIVE_WORK_M53_DELIVERY_20261121.md
## Real Collaborator Experience Accumulation（R-协作 M5.3）

**日期**：2026-11-21　**前置**：M5.0-M5.2
**新增**：`tests/test_collab_m53_accumulation.py`（13 断言）+ `test_collab_m53_verification.py`（7 断言，**真实本地 subprocess 核验机制**）+ `test_collab_m53_real_accumulate.py`（真实积累入口，**闸门默认关**）
**模式**：离线 + 真实本地 subprocess 核验。**真实 Agent Token 消耗：0**（未授权，按 §六停止在执行前）。

---

## 1. 真实执行链路审计（§一）

| 审计项 | 结论 |
|---|---|
| Server 创建/执行 | ✓ 活跃（uptime 3073s，1.63.1）——M4.1-M4.3 已真机验证 |
| Qwen3.8-flash 配置 | ✓（M4.1 起同配置 7 次真实任务） |
| usage 观测 | ✓ M4.2 观测链（server events → get_usage，双 UUID 兼容） |
| 超限 interrupt 确认 | ✓ M4.3 真实验证（1500 阈值 5s 触发 + server 端真实停止） |
| 终态写协作经验 | ✓ M5.0/M5.1 终态集成（含 M5.1 显式字段写回） |
| Host 核验与声明分离 | ✓ runner.host_verify（五态，独立于 final_response） |
| 协作者识别 | ✓ identity_from_env_state（provider/model/endpoint host） |
| 新任务更新画像 | ✓ update_collaborator_model 幂等（processed_tasks） |
| 生产 KG 可用历史 | 生产 KG 未写入协作经验（M4.x 全在隔离 KG）——真实积累写入**实验 KG**（隔离），生产接入待授权 |
| 实验数据混用 | 无——实验 KG/台账/工作区全隔离（10c：runner 无预算覆盖参数） |

## 2. 任务设计（§二）

3 个真实任务（来自 `default_paired_tasks` 配对库，testing 类、互不相同、独立 tmp 工作区、宿主可独立核验）：
1. **p1_A**：calc1.py `sub` 加减号错（a+b 应为 a-b）
2. **p2_B**：abs2.py `safe_abs` 负数返回原值
3. **p3_A**：lookup3.py `get_name` 缺键返回 None（应返回 'unknown'）

每任务 3 条断言测试 + 预期输出 `ALL TESTS PASSED` + 独立核验命令。

## 3. 独立核验标准（§三）

宿主 subprocess 真实运行测试：退出码 + 预期输出 + 文件 diff（修改清单独立记录）。五态判定：
`verified_success`（唯一强证据）/ `agent_failed`（测试可运行断言失败）/ `verification_failed` / `host_env_failed`（can't open file/No module——不判 Agent 失败）/ `insufficient_evidence` / `budget_stopped`（优先判定）。
**Agent 自述与 final_response 不构成成功证据**——验证：2（未修+声称→agent_failed）、3（修错→按行为）。

## 4. 真实任务执行结果

**未执行**（§六：本任务不自动获得 Token 授权——停止在执行前）。核验机制已用真实本地 subprocess 验证（m53_verification 7/7：真实修复→PASS、修错→FAIL、环境坏→HOST_ENV_FAIL，全部真实进程判定）。

## 5. 真实 Token 消耗

**0**（本阶段）。

## 6. 真实画像变化

当前真实画像（21 会话快照）：qwen3.8-flash，sample=21，**independent_verification_count=0**，全部 unresolved，置信度 low——能力维度无强证据。离线积累语义（m53_accumulation 13/13）证明：授权执行后每个 verified_success 任务将正确 +1 并演进置信度（快照序列已验证）。

## 7. 新增独立核验成功样本数

**0**（未执行）。授权执行 3 任务后预期 0-3 个（按 M4.1-M4.2 真实成功率，预计 2-3 个成功）。

## 8. guidance 执行证据

guidance_adopted_claimed / adopted_verified 分字段（8 验证分离统计）；真实执行时 guidance 接收（received_initials）与执行（evidence assoc）自动采集。

## 9. 失败和不确定性

- 授权执行后仍可能 agent_failed（Agent 未修复/修错）——如实入图，失败与成功并存触发 conflicting 标注（不删除）
- budget_stopped 任务（300K 截停）不计能力失败、token 记 observed 不记 completed
- 3 样本后置信度至多 medium（派生纪律，不人为拉高）

## 10. 是否具备启动 M5.2 A/B 的条件

**部分具备**：
- ✓ A/B 框架/配对任务/独立核验/记录/幂等（M5.2 全就绪）
- ✗ 画像仍不足（0 verified）——**先执行本阶段 3 个积累任务**（授权后），verified_success ≥2 时 Treatment 才能产生有意义的差异化指导
- ✗ A/B Token 授权

## 11. 停止点报告（§六——启动所需授权）

| 项 | 值 |
|---|---|
| 任务列表 | p1_A（sub 加减号）/ p2_B（safe_abs 负数）/ p3_A（get_name 缺键）|
| 单任务预算上限 | 300,000 tokens（M4.4 默认档）|
| **总预算上限** | **900,000 tokens**（硬上界）|
| 预计实际消耗 | 25-50 万 tokens |
| 预计时长 | 5-15 分钟 |
| **所需授权** | 明确批准 3 个真实任务消耗 + `FAS_M53_REAL=1`（脚本 `test_collab_m53_real_accumulate.py` 已就绪，闸门默认关）|

## 12. 测试结果（§七）

**accumulation 13/13 + verification 7/7**（真实 subprocess）+ 全量回归 **443/443 通过、3 跳过**（24 文件；跳过=m41/m42/m43/m51/m52/m53 六个真实闸门脚本按设计 SKIP 中 3 个有尾行格式的——m41_real_run 亦 SKIP）。生产数据修改：**无**。真实 Token 消耗：**0**。

## 13. 状态区分

- 离线测试 ✓（20 断言）
- Mock 实验 ✓（核验机制用真实本地进程，Agent 侧 Mock）
- 真实 Agent 执行 ✗（未授权）
- Host 独立核验 ✓（机制真实验证；真实任务核验待执行）
- 生产环境验证 ✗（零生产写入）
