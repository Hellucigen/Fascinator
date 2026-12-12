# FAS_COLLABORATIVE_WORK_M52_DELIVERY_20261121.md
## Evidence-Grounded Collaborative A/B（R-协作 M5.2）

**日期**：2026-11-21　**前置**：M5.0/M5.1
**新增**：`collab_ab_runner.py`（实验运行器）+ `tests/test_collab_m52_experiment.py`（21 断言 Mock 全流程）+ `test_collab_m52_verification.py`（7 断言独立核验）+ `tests/m52_real_profile.py`（真实画像快照）+ `test_collab_m52_real_ab.py`（真实入口闸门默认关）
**模式**：Mock 全流程 + 真实历史数据只读快照。**真实 Token 消耗：0**（未授权，入口显式关闭）。

---

## 1. 实验条件审计（§一）

| 审计项 | 结论 |
|---|---|
| M5.1 真实闸门 | 框架是注释级——M5.2 落地为可执行 runner |
| Control 是否保留其他经验系统 | **修复关键设计**：Control=完整系统**只缺协作者实体**（经验检索/资源回忆/行动适应/预算全部一致）；T=同 KG+rebuild 出的实体。唯一有意差异=画像指导通道 |
| 两组同配置 | 同 Agent/Model/Provider/预算（默认档 300K）/核验标准 ✓ |
| 画像快照 | 实验前保存（entities+confidence+sufficient 评估）✓ |
| 独立核验 | 宿主 subprocess 运行测试 + 退出码 + 预期输出 + 文件 diff——与 final_response 完全独立 ✓ |
| 工作区隔离 | 每任务独立 tmp ws ✓ |
| Token/时长/终态记录 | get_usage 观测链 + 台账 ✓ |
| 预算保护覆盖 | 走同一 `_build_env` 路径，实验不覆盖 cap（7b 验证=300K）✓ |

## 2. Control/Treatment 设计（§二.1）

```
Control    = base_kg（真实历史经验节点）→ 无协作者实体 → 无画像指导
Treatment  = 同 base_kg → rebuild 生成协作者实体 → 画像→profile_guidance
其余       = 完全一致（M2 经验回忆 / M4.4 资源回忆 / M3.2 行动适应 /
             M4.3 预算闸 / TaskLoop 核验）
```
不把 Control 简化成无历史经验 FAS——两组共享同一经验 KG，隔离的只是 Collaborator Model 的**增量**。

## 3. 配对任务与执行顺序（§二.2/.3）

3 对 × A/B 变体 = 6 任务（全 testing 类、内容互不相同、每任务独立 tmp 工作区）：
- p1：sub 加减号错 / comma_join 空格逗号错
- p2：clamp 上限 5/10 错 / safe_abs 负数错
- p3：get_name 缺键 None/unknown 错 / first_two 切片方向错
- 顺序：C→T / T→C / C→T（runner 按 task_key 排序依次分配，记录 execution_order）

## 4. 初始 Collaborator Model 画像（§三——真实数据）

`m52_real_profile`：21 个真实会话（qwen3.8-flash，离线只读）→ 快照落盘 `m52_real_profile_snapshot.json`。

**如实评估**：独立核验成功样本 = **0** → `sufficient_for_meaningful_treatment=False`。Treatment 只能提供"历史样本不足→加强独立核验"的保守指导；**主要价值=链路验证与行为差异观察，而非画像效用结论**。未用 Mock 画像冒充。

## 5. 独立核验设计（§四——最重要的实验要求）

五态不压缩：`verified_success`（退出码 0+预期输出）/ `agent_failed`（测试可运行断言失败）/ `verification_failed` / `host_env_failed`（can't open file/No module——不判 Agent 失败）/ `insufficient_evidence` / `budget_stopped`（优先判定）。
文件 diff 独立记录（未修复=[]、修复=["calc1.py"]）。7/7 断言含"修错方向→按行为不按意图"。

## 6. 离线实验结果（Mock 全流程 21/21）

- 6 任务全部执行、顺序正确交替、6 独立工作区 ✓
- Control guidance_append 空 / Treatment 含验证要求（指导通道差异真实产生）✓
- Mock agent 未真修 → 独立核验判 agent_failed（≥4，独立于声明）✓
- 记录 §五 全字段齐备（26 字段）✓；重复 run 幂等 ✓；中断恢复（记录重载）✓
- 汇总含原始样本+分母（hits/n/rate）✓；预算=默认档未提高 ✓

## 7. 真实实验准备状态与预算（§九——未启动）

| 项 | 值 |
|---|---|
| 任务数量 | 6（3 对 × 2 组） |
| 单任务预算上限 | 300,000 tokens（M4.4 默认档，不提高） |
| **预计总预算上限** | **1,800,000 tokens**（硬上界）；预期实际 ~60-100 万（单任务实测 8-16 万） |
| 预计时长 | 10-35 分钟 |
| 依赖 | 现有 OpenHands Server + Qwen 配置（无新依赖） |
| 画像充分性 | **不足**（0 独立核验样本）——Treatment=保守验证指导 |
| 所需授权 | ① 6 任务 Token 消耗批准（上限 1.8M）② 批准后 `FAS_M52_REAL=1` + Server 运行 |

真实入口 `test_collab_m52_real_ab.py` 默认 SKIP——**未自行启动**。

## 8. 统计纪律（§十）

每组 3 次 = Pilot 规模：只能验证链路、观察机制行为差异、发现明显正负效果；**不做显著性声明、不写因果**。两组成功率相同≠画像无价值（还须看行为/资源差异）；Treatment 更差不改评价标准。预算截停=右删失（token 样本分开存）。

## 9. 已支持/未支持的结论

**已支持（离线）**：实验链路完整可重复；独立核验独立于 Agent 声明（修错方向也按行为判）；两组唯一差异=画像指导通道；指导差异真实产生；预算/隔离/幂等/恢复全部就位。

**未支持**：画像改善真实协作结果（需授权后真实 A/B）；画像在真实数据上的 Treatment 区分度（当前真实画像 0 核验样本——只能走保守指导路径）。

## 10. 下一阶段建议

1. 授权真实 A/B（1.8M tokens 上限）→ 首要收获是**行为差异与链路数据**，其次才是效用倾向
2. 若需要强 Treatment：先积累 ≥2 个独立核验成功样本（如 M4.2 式真实任务入库生产 KG 并重建画像）
3. 真实 A/B 结果回填 E1/E3 框架（runner 记录格式已兼容）
