# FAS · 陈旧 ready 占位退场修复与生产部署（2026-12-08 21:50）

## 一、问题（21:08「咋这么安静」诊断坐实）

- 现象：18:38 重启后 2.5h 零投递；126 次 `express_eval` 中 100 次 `duplicate_recent`、
  23 次 `eligibility_no_evidence`、3 次 express 全 `no_speak`。
- 根因：单个旧念头 `CI_726128124`（`novelty=0 / drive_support=0`）长期 `status=ready`、
  `activation=1.0`：
  - social 驱力每拍回充激活（`continuous_cognition.py:1983-1989`）；
  - TF `ferm.deltas=9 / hold_until` 使 `_hold_live=True`，绕过 stale_defer 出口（1940-1948）；
  - `duplicate_recent` 每 ~2min 命中一次，但 suppress 分支只盖 `last_suppress_ts`、
    **不改意图状态**（3374-3380）。
  - 结果：同一冷饭占位 2.5h / 76 次评估，真新候选被挡在评估位外。
- 证据：6 个运行时快照（18:40→21:19）显示 `last_change_ts` 冻结在 19:10、`last_suppress_ts`
  持续滚动、`novelty/drive_support` 恒 0、`social_drive` 2.49→3.56 攀升。

## 二、修复（最小改动，独立副本验证）

副本：`data/backups/stale_ready_20261208/`（基于已部署基线，97 模块），仅改 `continuous_cognition.py`：

1. 新增配置 `stale_ready_retire_s = 1800`（与 `expression_defer_max_s` 同档 30min）。
2. 在 `_evaluate_expression_v2` 的 suppress 分支追加退场出口，严格限定：
   - 仅 `reason == "duplicate_recent"`（不误伤小时帽 / `no_new_production`）；
   - 仅 `kind != "commitment"`（owed 交付豁免）；
   - 起算点 = **首次压制时刻** `dup_press_since`（非 `born_ts`）；新料使 `last_change_ts`
     前进即重置，自动免疫；
   - 连续压制超过阈值 → `status=discarded`、`discard_reason=stale_ready_duplicate`、
     `discarded_at`、演化日志 + `intention_retire` 运行日志。

**不触碰**：模型 / Token / NO_SPEAK 判据 / 表达频率 / 冷却 / 认知证据闸 / 图谱 / 配置 overlay。

### 设计修正记录
初版用 `now - last_change_ts > 窗` 起算，导致「首次压制即退」，误杀离线回填的旧 CI
（既有回归 `test_expression_lifecycle_sim` B4 失败）。改为「首次压制起算 + 新料重置」后，
定向测试 10 次连跑稳定。

## 三、验证结果

| 测试 | 结果 |
|---|---|
| 定向 `test_stale_ready_retire`（13 项，含 3 类豁免+边界+真实快照形状） | 13/13，10 次连跑稳定 |
| `test_expression_lifecycle_sim` | 20/20 |
| `test_suppress_cooldown` | 12/12 |
| 社交 M2 / M2.1 / M2.2 / M2.3 / M2.3.1 | 全 ALL PASS |
| `test_citation_strip` | 4/4 |
| `test_expression_failure_replay`（单跑） | 32/32 |
| 生产路径冒烟（生产文件加载 + 改动形状 + 禁改项未动） | 6/6 |

说明：
- `test_expression_failure_replay` 在多测试连跑时因前序测试污染 `_topic_suppressions` 报 ERROR，
  单跑 32/32 通过；属测试间状态污染，非本次引入。
- `test_proactive_quality` 在生产基线同样失败（`_revisit_reason` 缺字段），既有问题。
- G1 专项脚本用 `time.time_ns()` 生成 id，原副本自身也偶发 1-4 项失败；`expression_feedback.py`
  三处（生产 / 原副本 / 新副本）哈希一致，与本次修复无关。

## 四、部署记录

- 部署前生产哈希 `d701f13a…` = 已部署基线（无他人改动）；回滚备份
  `data/backups/rollback_20261208_stale_ready/`。
- 部署后生产哈希 `34f15256…` = 副本逐字节一致；`py_compile` 通过；生产路径冒烟 6/6。
- 21:50 重启：旧 PID 10880 停止 → 新 PID 3100（21:50:31 启动）。
- HTTP `GET /` 200；5000 端口 LISTENING（PID 3100）；新会话 `ses_20261208_215038_bfc0`
  认知脉冲 / LLM 调用正常。

## 五、观察点（未做的部分）

- 新代码下是否出现 `intention_retire / stale_ready_duplicate` 日志 + 投递是否恢复。
- 21:51 仍有一次 `主动表达沉默（来源无具体话题）CI_737861961`——这是 LLM 对无具体话题
  的诚实 `no_speak`，本修复按约束**不碰 NO_SPEAK**。
- 如需进一步改善「有话可说」，属材料侧（真实 episodic 见证 / 具体话题供给），另案处理。
