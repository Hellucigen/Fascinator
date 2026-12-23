# FAS 日期相对关系修复部署报告（2026-12-15）

## 问题
主动表达把 12-10 生日说成"快到了/是不是快到了"（今天 12/15，已过 5 天）。
根因：证据清单只给绝对日期 `用户生日：12月10日`，没有把"12-10 vs 此刻 12/15"做相对换算，
LLM 自己算错；且审计只检查事实存在、不检查相对时间真伪。

## 方案（用户设想：把相对时间下沉为图上的确定边）
不碰模型/Token/NO_SPEAK/频率/冷却/证据闸/复读闸/同 basis twin 闸/祝福触发。
1. `temporal_awareness.py`
   - 新增 `_relative_date_fact(mmdd, today)` 纯函数：返回 (确定注记, 晚于/早于/当天, 下次日期)。
     今天>日期→已过 N 天+下次年份；今天<日期→还有 N 天；当天→就是今天；2-29 非闰年退回 2-28。
   - 新增 `refresh_date_relations(kg, now)`：扫所有 `blessing_occasion` 事实节点，
     写 `time_relation_note` + `time_relation_day` 到节点自身；建/刷新
     `当前作息感知 -晚于/早于-> 日期节点`（temporal_relation，forward 扩散从今天流向日期）。
     跨天幂等（同日零写注记但仍在边缺失时补边）；fail-soft。
   - `update_clock_state` 末尾挂 `refresh_date_relations`（CC 每拍，沿用现成钩子）。
2. `citation_ledger.py`（E 清单 `user_fact` 行，line ~216）：拼接 `time_relation_note`。
3. `continuous_cognition.py`（`derive_self_facts` 回答上下文，line ~4594）：同样拼接注记。

## 关键 bug（测试中修复）
初版把 rel 计算放在"同一天跳过"分支内，导致同日重跑走跳过分支时 rel 未赋值 →
UnboundLocalError 被 except 静默吞掉 → 边被清后永建不回。已改为每拍先算纯函数再分支，
并加回归测试"同一天重跑能重建被清掉的边"。

## 验证
- 独立副本 14 项测试全过：三情形(12/15 已过、12/09 还有1天、12/10 当天)、闰年健壮、
  边方向与跨天换向、同日幂等+重建回归、E 清单渲染。
- 生产图只读整链验证：唯一场合节点 `用户生日` 写出正确注记、建 `晚于` 边，
  `blessed_years=['2026']` 祝福字段未被碰，生产图文件未写。
- 生产实证：E1 从旧的 `用户生日：12月10日（用户配置登记）`（14:42）变为
  `…（用户配置登记；按今天 2026/12/15：12-10 已过去 5 天，下次在 2027 年 12-10）`（14:43:36 重启后首条）。

## 部署状态
- 三个文件已部署到 `FAS-Cognitive/`，哈希与副本一致，py_compile 通过。
- 原文件备份：`data/backups/date_relation_20261215/*.prod_before.py`（SHA-256 见备份目录）。
- 生产进程 PID 15160，单实例，认知脉冲正常到 tick 6+，重启后无 ERROR/Traceback。
- 生产图：13307 节点 / 33626 边；`当前作息感知 -晚于-> 用户生日` 在图中；
  `time_relation_day=2026/12/15`（跨天会自动重算换边）。

## 回滚
停进程 → 把三个 `*.prod_before.py` 复制回 `FAS-Cognitive/` 对应文件 → 重启。
注记留在生日节点属性里，回滚后渲染代码不再读它，行为即恢复旧状。
