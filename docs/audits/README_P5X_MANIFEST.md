# P5.x 审计文档与测试记录索引

2026-11-07 整理：此前散落在 E:\Project 根的阶段性报告、测试日志与数据快照
统一迁入仓库（用户指示：工作产物一律放仓库内，不再放 E:\Project 根）。

## 本目录（docs/audits/）
HARU_P517~P527 各阶段审查/部署/压测报告（含 EPISODIC_MEMORY_DIALOGUE_TRACE_P5201、
RUNTIME_*_P520 等运行观察文档）。

## docs/audits/logs/
- p523_passive_log.json — P5.23 生产链路 20 轮压测实录
- p524_attack_log.json / p524_chain_log.json — P5.24 虚构前提攻击 + 五步自增强链
- p525_regress_log.json / p525f1_chain_log.json — P5.25/F1 沙箱回归
- p526fa_B_results.json — P5.26FA 受控主动表达五场景

## backups/（仓库根，建议加入 .gitignore）
- p523_backup/ — P5.23 测试前生产数据快照（回滚已兑现）
- p525f1_backup/ — app.py F1 修复前版本
- p526fa_backup/ — F-A 部署前 config_overlay.json（SHA256 见 P526FA 报告）
- p526fa_b2/ — P5.26FA 加速压测前全量数据快照（回滚已兑现）

注意：旧报告中引用的 E:\Project\p5xx_backup 等路径自本日起以本索引为准。
