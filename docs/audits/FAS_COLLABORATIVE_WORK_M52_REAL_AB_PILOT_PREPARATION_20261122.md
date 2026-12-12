# FAS_COLLABORATIVE_WORK_M52_REAL_AB_PILOT_PREPARATION_20261122.md
## Real A/B Pilot Preparation（R-协作 M5.2 Pilot Prep）

**日期**：2026-11-22　**前置**：M5.3 真实执行（3/3 verified_success）
**新增**：`tests/test_collab_m52_pilot_prep.py`（23 断言）+ runner 扩展（`environment_paired_tasks` / `load_m53_base_kg` / guidance 执行层记录）+ `collab_model.py` 类别规则前置修复
**模式**：Mock 全流程 + M5.3 真实历史只读加载。**真实 Agent Token 消耗：0**（本阶段未授权真实 A/B，入口闸门保持关闭）。

---

## 1. M5.3 画像 → M5.2 实验入口审计（§二）

| 审计项 | 结论 |
|---|---|
| M5.3 实验 KG 加载 | **修复**：M5.2 real_ab 原入口用的是 server 持久化（21 unresolved/0 verified）而非 M5.3 积累记录——新增 `load_m53_base_kg(experiments.json)`，从 3 个真实独立核验成功记录构建 base KG（显式字段与 M5.1 同形状） |
| 协作者节点完整性 | ✓ 加载 3 经验 → rebuild → testing verified_success=3、conf=medium（1c 实锤） |
| 后续 Server identity 一致 | ✓ provider=openai-compatible / model=qwen3.8-flash / endpoint=maas.qianwenaiapi.com（与 M5.3 同键） |
| Control 保留 M1-M4.4 | ✓ base_kg 共享（经验/资源回忆一致），Control 仅无协作者实体 |
| Treatment 画像通道 | ✓ rebuild 实体 → propose_goal 检索 → profile_guidance |
| task_id 修复影响 | ✓ M5.3 修复后 8 任务 id 全独立（7 验证）；幂等/恢复正常（7b/7c） |
| 跨组泄漏 | ✓ 工作区零共享（8 独立 ws）；画像冻结（3c：实验期间 counters 不变） |

## 2. Control/Treatment 设计（§四）

```
base_kg（M5.3 真实 3 成功样本，冻结）
  ├─ Control    = base_kg（无协作者实体）→ 无画像指导
  └─ Treatment  = base_kg + rebuild 实体 → 画像→profile_guidance
其余（Agent/Model/预算 300K/核验标准/顺序）完全一致；实验期间画像冻结不更新。
```

## 3. 双条件任务设计（§三）

| 条件 | 任务 | 画像路径 | 观察点 |
|---|---|---|---|
| **testing（已有经验）** | p1-p3 配对（M5.2 库，3 对） | verified=3/medium → **不追加指导**（避免对充分证据重复施压） | FAS 是否避免噪音、是否仍保留 Host 独立核验 |
| **environment（零样本）** | p4 配对（新增：配置加载键名错 / 环境变量缺省错） | 无历史 → **追加独立核验验证要求** | FAS 是否识别经验缺乏、是否错误推广 testing 成功 |

2d/2e 实锤：同一画像对两类任务产生**不同指导决策**（testing=""，environment=验证要求）。
**类别规则修复**：environment 词面前置（配置类任务的核验命令也含 "test_"，testing 词面抢占——按任务语义归类）。

## 4. Mock 验证结果（23/23）

- 8 任务全执行（testing 6 + environment 2 × 双组）、顺序交替、独立 ws ✓
- Control 无画像指导 / Treatment-testing 无追加 / Treatment-environment 追加验证要求 ✓
- 五层证据字段齐备：①画像→指导 ②received_initials（Agent 实收）③guidance_adoption_claimed ④**guidance_adoption_verified**（新增执行层：指导要求附输出 → Agent 实际附了）⑤independent_verified ✓
- Mock agent 未真修 → 独立核验判 agent_failed（核验独立于声明）✓
- 幂等（重复 run 不重复执行）、中断恢复（记录重载）✓
- 预算=默认档 300K 未提高 ✓

## 5. 真实 Pilot 执行需求（§七——**未授权，停止在执行前**）

| 项 | 值 |
|---|---|
| 真实任务数量 | **8**（testing 3 对 + environment 1 对，× Control/Treatment） |
| 每组任务数量 | Control 4 / Treatment 4（交替 T→C / C→T / T→C / C→T） |
| 单任务 Token 上限 | 300,000（M4.4 默认档，不提高不关闭） |
| **总 Token 硬上限** | **2,400,000**（8×300K 硬上界） |
| 预计实际消耗 | **50-80 万 tokens**（M5.3 实测单任务 5.5-7.9 万） |
| 预计执行时间 | 3-6 分钟（M5.3 实测单任务 ~20s 墙钟） |
| 所需授权 | 明确批准 8 任务消耗 + `FAS_M52_REAL=1` + Server 运行（`test_collab_m52_real_ab.py` 已接 M5.3 KG） |

## 6. 最终判断（§九）

1. **M5.3 画像是否正确加载**：✓（3 真实经验 → rebuild → verified=3/medium，1c 实锤）
2. **Control/Treatment 是否只有一个有意差异**：✓（同 base_kg 同配置，唯一差异=协作者实体与画像指导通道；画像冻结防中途污染）
3. **实验是否具备启动条件**：✓ 框架/任务/核验/记录/幂等/预算全部就绪——**只差 Token 授权**
4. **能否同时观察已有经验与未知经验**：✓（testing 双条件 + environment 零样本对照，2d/2e 实锤差异化）
5. **需要多少 Token 授权**：硬上界 2.4M（预计实际 50-80 万）
6. **影响可信度的问题**：①样本量 4+4 为 Pilot 规模——只验证链路与行为差异，无显著性 ②environment 无真实画像支撑（Treatment 只能走保守指导——这正是该条件的设计观察点）③Mock 验证不构成真实效用证据

## 7. 状态区分（§八 末）

- **已实现**：M5.3 加载、双条件任务库、guidance 执行层、画像冻结、类别规则修复
- **离线测试**：Pilot Prep 22/22 + 全量回归 **465/465 通过、0 跳过**（22 文件）
- **Mock 验证**：8 任务全流程
- **M5.3 历史真实证据**：3/3 verified_success（已入 base_kg）
- **尚未执行**：真实 A/B（8 任务，等待授权）
- **需要批准的预算**：硬上界 2.4M tokens
