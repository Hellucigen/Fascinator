# FAS_COLLABORATIVE_WORK_FULL_PRODUCTION_DEPLOYMENT_20261122.md
## M0–M5.2 协作认知能力完整投产（R-协作 Full Production Deployment）

**日期**：2026-11-22　**授权**：用户明确授权部署+迁移+受控重启+生产验证（真实 Agent 不新增消耗）
**结果**：协作认知全链（Bridge→经验→推理反馈→行动适应→执行证据→预算→资源学习→协作者画像→画像指导）**已在生产进程接通**；11 个真实任务经验（11/11 宿主独立核验成功）已入生产 KG；协作者实体已建立。**真实 Agent 新增消耗：0**。

---

## 1. Commit 与部署形态

| 项 | 值 |
|---|---|
| 仓库 HEAD（部署前后） | `29244f6`（P5.19）——**未变**：M0-M5.2 全部代码位于工作树（~290 文件未提交；git commit 未获授权，保持现状） |
| 生产进程 | `E:\Miniforge.envs\Fascinator\python.exe -X utf8 app.py`（start.bat 同款），pid 2565（21:40 启动） |
| 部署=进程加载工作树代码 | ✓（无独立部署副本） |

## 2. 修改文件与配置（部署必要项）

| 文件 | 修改 |
|---|---|
| `FAS-Cognitive/agent_env.py` | **部署安全实锤修复**：env_state 持久化的 agent_settings **脱敏**（只存 model/base_url，api_key 绝不落盘——与连接信息不持久化同纪律） |
| `FAS-Cognitive/taskloop_host.py` | `_rebuild_env` 恢复时宿主注入真实 agent_settings；`_build_env` api_key 空占位→运行时从 `data/llm_secret.json` 补齐（**配置文件零凭据**） |
| `data/config_overlay.json` | 第 30 键 `taskloop`：enabled=true、adapters=[agent]、agent_server_url=127.0.0.1:8020、agent_workspace=data/task_workspace、agent_server_root（usage 观测）、poll 120s、agent_settings（key 空占位）；**autopilot 未开**（仅批准任务推进——权限边界不变） |
| `tools/m52_migrate_prod.py` | 新增：实验经验→生产 KG 迁移器（幂等） |
| `data/runtime_graph.json` | 迁移写入 11 经验 + 1 协作者实体；备份 `graph_snapshots/runtime_graph_pre_m52_deploy_20261122_213235.json`（回滚 = cp 回） |

**部署中发现并修复的真实缺陷（2 个）**：
1. **api_key 经 env_state 落盘**：agent_settings（含 key）原样进 index——生产凭据泄露风险。修复：state() 脱敏 + 宿主注入（回归 111 断言全绿）。
2. **迁移实体身份 unknown**：迁移脚本漏写 provider/model/endpoint_host 三字段 → 实体归 unknown 桶。修复：补齐 11 节点 + 重建实体 + 修脚本本体（防重跑再漏）。

## 3. 生产 KG 迁移统计（§四）

- **11 条 collab_experience**（episodic）：M5.3 3 条 + M5.2 8 条；全部 `epistemic_evaluation=host_observed`、`evidence_level=independently_verified`（宿主独立运行测试确认）
- **字段如实**：M5.2 记录保留 `condition_group`（C×4/T×4）与 `experiment_id`；**Control 任务 guidance_present=False（未标成采纳画像指导）**；Treatment 仅 p4_B 有指导（guidance_present/claimed/verified=True——声明与执行分开存）；**独立核验只取宿主字段原值**（Agent 自述/指导执行声明未冒充独立验证）
- **幂等验证**：重跑=0 新增/11 跳过；重复执行不产生重复记录 ✓
- **来源标注**：`source=migration:m53_accumulate|m52_real_ab`（不冒充生产原生）；实验原始数据 `%TEMP%` 未动

## 4. Collaborator Model 重建结果（§四.8 核对）

```
实体 cb_6de8d755bc52（semantic）
  identity: openai-compatible / qwen3.8-flash / openhands / maas.qianwenaiapi.com
  capability.testing:    attempts=9, verified_success=9, conf=high
  capability.environment: attempts=2, verified_success=2, conf=low
  behavior: guidance_tasks=1, adopted_claimed=0, adopted_verified=1
  resource: completed_n=11, token_avg=59,733, token_max=78,664,
            duration_avg=16.2s, budget_stopped=0, unobservable=0
  uncertainty: sample=11, evidence=11, independent=11, conf=high,
               conflicting=[]
```
迁移前后：0→11 样本、0→11 独立核验、0→1 实体。

## 5. 生产调用链验证（§三 12 项；进程内/零 Token）

| 能力 | 验证方式 | 结果 |
|---|---|---|
| ①协作者身份识别 | identity_from_env_state（生产 config 同形状） | ✓ |
| ②终态自动记经验 | 代码路径在产（_tl_on_terminal 五段；M4.1-M5.1 真实验证过）| ✓ 离线+历史真实证据 |
| ③五态区分 | outcome_kind 迁移数据 + m42/m43 套件 | ✓ |
| ④经验参与提案 | 生产 KG 上 recall_collaborator 命中（qwen3.8-flash/high） | ✓ |
| ⑤反馈进判断 | M3.1 链（回归 27/27） | ✓ 代码在产 |
| ⑥行动适应改指导 | M3.2 + profile_guidance（生产 KG：testing 不追加/environment 追加，实测差异化） | ✓ |
| ⑦执行证据记录 | M3.4 + received_initials（A/B 实数据在产） | ✓ |
| ⑧Token 预算 | 生产配置 cap=300K 默认档生效（_resolve_budget 验证）；M4.3 闸在产（回归 18/18） | ✓ |
| ⑨资源经验积累 | token_avg/max/duration 实体统计正确 | ✓ |
| ⑩画像建立/更新 | 实体已建 + 幂等更新链（回归 22/22） | ✓ |
| ⑪画像改变指导 | profile_guidance 双条件输出（生产数据实测） | ✓ |
| ⑫终态更新画像 | _tl_on_terminal→update_collaborator_model（回归+M5.3 真实 3 次） | ✓ 代码在产 |

## 6. Token 预算保护验证

- 生产配置**未**出现 agent_max_tokens_per_run 覆盖 → 默认档 300K 生效（mode=default）✓
- M4.3 usage 观测（agent_server_root 已配）+ interrupt + budget_stopped 持久化：代码在产（回归 18/18）✓
- 预算关闭唯一路径=显式 "off"（可识别）✓；autopilot 未开（无自主批准绕过）✓
- **本次部署零 Token 消耗**（未跑真实 Agent 任务；验证全部离线/只读）

## 7. 回归测试

**465/465 通过**（22 文件：M1-M3.4/M4.1-4.4/M5.0-5.2/M5.3 全套 + taskloop_loop 52）——含脱敏修复后的完整验证。真实闸门脚本（m41/m42/m43/m51/m52 real）按设计 SKIP（默认关）。

## 8. 生产日志实际运行证据

- `[Config] 已重放运行时覆盖 30 项` ✓
- `[PackManager] Runtime Graph` 装载 + 知识包全载 ✓
- CC 认知脉冲/ActionQueue/主动表达持续运行（主循环活） ✓
- FAS 重启（pid 2565）加载修正后 KG 并重新保存——**已验证持久化**：保存后 runtime_graph.json 11/11 经验身份字段保持、协作者实体完整（total_nodes 11427，FAS 运行时正常增长，迁移数据无恙）

## 9. 状态区分（§八 要求）

- **已部署**：全部 M0-M5.2 代码在生产进程加载运行（工作树，HEAD 29244f6）
- **已初始化**：taskloop enabled、协作者实体、11 经验、配置 30 键
- **已迁移**：11 条真实独立核验经验（M5.2/M5.3 记录，来源标注）
- **已通过生产验证**：身份识别、画像检索、双条件指导差异、预算默认档、overlay 重放、进程启动
- **仅离线测试**：终态写回/预算中断/幂等更新（回归套件，代码路径与 M4.1-M5.3 真实执行完全相同）
- **仍未验证**：**生产进程端到端真实 Agent 任务**（部署授权禁止新增 Token 消耗；下一次真实授权任务将自然验证——画像 high 置信路径已就位，届时 Treatment 应不追加 testing 类冗余指导）

## 10. 部署事故记录（如实）

受控重启时误把 bash PID 当 Windows PID，旧实例未被停止 → **双 FAS 实例并行**：旧实例（加载迁移修正前 KG）占用前端端口 5000，新实例检测端口占用按设计自拒退出；消息通道被两进程争抢导致用户对话无响应（21:41-21:50）。处置：强停旧实例 → 单实例启动（pid 33212，加载修正后 KG 11,424 节点，5000 监听，charon 出向通道注册，LLM 调用正常）。**教训：FAS 自带"实例唯一"守卫依赖端口——停进程必须用 Windows PID（Get-Process 而非 bash ps 的 PID 列）**。对话功能与协作模块无关联故障。

## 11. 尚存问题与未验证能力

1. 端到端生产真实任务待下次授权（链路每段已单独真实验证）
2. environment 类样本仅 2 → low 置信（画像会正确保守）
3. `condition_group` 字段在画像统计中不参与区分（C/T 都算真实任务经验——迁移设计如此，已注释）
4. git 未提交（工作树 290 文件）——建议用户择机 commit（本任务未授权）
