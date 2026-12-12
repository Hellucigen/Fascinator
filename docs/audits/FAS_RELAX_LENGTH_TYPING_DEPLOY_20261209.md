# FAS / Haru · 长度硬约束放开 + typing 挂起取消（验证与部署报告）

日期：2026-12-09　执行：独立副本验证 → 生产部署 → 真实 prompt 验证

## 1. 起因

用户抱怨"她咋这么呆啊"。现场诊断（三层，均查实）：

| 层 | 现象 | 结论 |
|---|---|---|
| 在线 | 白天 16h 无日志，17:42 才启动 | 进程没跑（机器睡眠/关机），非代码 |
| 主动表达 | 17 点 15 次评估、0 输出，36 次 `deferred_user_typing` | 用户打字时挂起整拍 |
| 被动回复 | "今天我出来吃点好的"→"吃好的"，`completion_tokens=2` | prompt 硬塞"短、单行" |

git blame 确认 `cognitive_context.py:213-226` 的短约束来自 **2026-10-08 初始提交**（"认知核心拆仓"，更早继承自主仓），`git log -S` 零命中——两个半月无人改过。属于历史粗暴防御，与人格 prompt"长短浓淡跟着此刻走"直接冲突。用户授权改。

## 2. 改动（只改 2 文件，独立副本 `data/backups/relax_length_typing_20261209/`）

### cognitive_context.py（三处）
- `:213-216` 场合约束：去掉"回复要短、单行"，改为"长短由此刻想说的内容决定，可长可短，不必压成一句话，也不要硬凑"；保留"不要标题/列表/Markdown"和"场合约束"字样（测试兼容）。
- `:220-226` channel!=web 分支 `length_constraint` 由 `"短、单行"` 改为 `None`。
- `:376-377` `build_outline` 不再用"场合约束"兜底塞短。
- `ack_only` 的极短确认、`minimal_len` 的一两句以内（决策层明确裁决）**保留不动**。

### continuous_cognition.py（一处）
- `tick_express_check()` 移除 `if self._user_typing_active(): ... return` 挂起块。
- `_user_typing_active()` 方法保留（通道状态观测仍有价值，P3-h/i 测试依赖）。
- `app.py` 的 provider 装配不动。

未碰：模型 / Token / NO_SPEAK / 频率 / 冷却 / 认知证据闸 / 复读闸。

## 3. 验证

- **定向 10/10**：生产对照（outline=短单行、副本否；typing=True 时副本调用评估 1 次、生产 0 次）；场合约束保留但不含"短"；ack_only 仍生效；方法保留；禁改项未动。
- **认知/上下文**：`test_cognitive_context` ALL PASS、`test_context_io` 21/21、`test_commit_p521` ALL PASS（生产/副本一致）。
- **表达链**：`test_suppress_cooldown` 12/12、`test_expression_failure_replay` 32/32、`test_citation_strip` 4/4（一致）。
- **typing 方法层**：`test_typing_provider_chain` 5/5、`test_machine_life_p0` ALL PASS（方法保留，不受影响）。
- **社交**：`test_social_expression_20261202` ALL PASS、`test_social_m23_20261203` ALL PASS、`test_social_m231_20261203` ALL PASS；`test_social_m21` / `test_social_m22` 各只失败 1 项——恰好是"typing 挂起"断言（旧契约，本次主动取消），其余全过。`test_social_m2` typing 场景仅记录不 check，无失败。
- **既有无关失败**：`test_proactive_quality` 生产基线本身无输出，与本次无关。

## 4. 部署

- 哈希：cognitive_context `24c72104 → 0e95276a`、continuous_cognition `34f15256 → b741be36`，与副本逐字节一致。
- 回滚备份：`data/backups/rollback_20261209_relax_length_typing/`。
- py_compile 通过；生产路径冒烟 7/7。
- 旧 PID 17920 停 → 新 PID 1904（18:25:34 装配，94749 节点 / 196247 边），HTTP 200、5000 监听。

## 5. 真实 prompt 验证

部署后触发一轮 reply，检查 `logs/prompt_capture.jsonl`：18:25 那轮 answer prompt **不再出现"长度=短、单行"**；仅有"一两句以内"，是决策层针对该输入的 `minimal_len` 裁决，非全局硬塞。验证通过。

## 6. 观察点

- typing 期间现在会照常评估主动表达——连发消息时可能插话，观察是否显得打断。
- 长度放开后观察是否出现啰嗦或复读；如有，收口点在 `cognitive_context.py` 场合约束文案或决策层 minimal_len，可回滚。
- 回滚：见第 4 节备份目录。
