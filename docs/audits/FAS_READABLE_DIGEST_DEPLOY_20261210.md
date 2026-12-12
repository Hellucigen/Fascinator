# FAS 材料侧可读摘要修复部署报告（2026-12-10）

## 背景

17:19 用户问"同 basis 抑制是什么意思"，随后要求"材料侧怎么给新东西，具体怎么改"，确认后指示"奏"（按独立副本→验证→备份→部署的既有流程执行）。

诊断结论：FAS 进程活着、认知在跑，但主动表达长期被"同 basis 抑制 / duplicate_recent"挡住。根因在材料侧——browse 抓到的正文是网页源码或站点模板（`// Capture landing parameters before SPA navigation...`），模型拿到这种碎片判断无话可说；且搜索分支的 browse 体验节点一律 `value=low`，建不了用户边、进不了社交显著性池。论坛分支 2026-11-12 已做"抓到正文升 medium"，搜索分支漏了。

## 改动（仅 `activities.py` 一处文件，3 处调用点 + 1 个新函数）

1. 新增 `_readable_digest(raw, limit=160)`：按句读切分页面正文，过滤
   - 代码特征（`//` `/*` `function` `window.` `http` `=>` 等）
   - 站点 boilerplate（为用户提供 / 致力于成为 / 全天候热点新闻 / 版权所有 / 京ICP 等）
   - 非中文句（中文字占比 < 45%）
   - 取前两句，总长 ≤ limit；一句都不合格返回空串。
2. `browse_beat`（原 :796-821）：`digest = raw[:110]` → `_readable_digest(page.get("text"))`；`_note_experience` 从固定 `value=low` 改为 `value="medium" if digest else "low"`。
3. `_forum_browse_run`（原 :962-966）：同样替换硬截断。
4. `_harvest_research`（原 :1722）：`[:100]` → `_readable_digest(..., limit=100)`。

**没有改动**：模型、Token、温度、`NO_SPEAK`、任何表达闸 / 证据闸 / 复读闸 / 频率 / 冷却 / 同 basis twin 闸（Jaccard 0.6、600s 窗）。`value` 是材料显著度，不是表达许可——它只决定这条经历能不能进社交池，不决定说不说。

## 验证

| 项 | 结果 |
|---|---|
| 编译 | 通过 |
| diff | 生产 vs 副本仅 4 处，77 行（含注释），无越界改动 |
| `_readable_digest` 离线回放 | 8/8：JS 注释 / boilerplate / 纯代码 / JSON / 过短 → 空；中文正文 / 混杂代码 / 英文产品名中文句 → 正确人话 |
| 写入路径端到端 | 3/3：Poki JS 与 boilerplate → 空串且 `value=low`；环球网正文 → 人话摘要且 `value=medium` |
| `test_offline_chain_acceptance.py` | 全通过 |
| `test_full_audit_scenarios.py` | ALL PASS (6/6)，含同 basis 场景 |
| `test_commit_p512.py` | ALL PASS，含 P-c 孪生抑制回归 |
| `test_activities.py` | 16/17，与生产基线**完全一致**（A8a 时序测试既有失败） |
| `test_life_continuity.py` | 与生产基线**完全一致**（:301 既有 AttributeError） |

## 部署

- 回滚备份：`data/backups/rollback_20261210_readable_digest/activities.py`（原哈希 `1faf2315...`）
- 副本与验证脚本：`data/backups/readable_digest_20261210/`
- 生产哈希：`1faf2315...` → `086c0754...`（与副本一致）
- 旧进程 PID 31596 已停，新进程 PID **5988**，`127.0.0.1:5000` 监听，启动无报错。

## 冒烟与观察点

- 17:19 之前的旧 browse 节点仍是 `value=low`、`// Capture...` 源码碎片——它们是部署前写入的历史数据，不会被追溯修改。
- 新代码只影响**部署后新增的 browse / research_found 节点**。需观察下一次真实 browse 写入的 `activity_experience.text`：应为可读中文摘要、`value=medium`（有正文时）。
- 效果边界：如果页面本身抓不到可读正文，仍如实写"没留下正文摘要"、保持 low——这是诚实降级，不是缺陷。
- 本次不保证"马上就有话说"：同 basis 抑制的解除需要新体验节点进 basis 并改变 Jaccard 相似度，这是逐步发生的。

## 结论

材料侧"给新东西"的三个具体改法已全部落地并部署。生产代码与验证过的副本逐字节一致，回滚路径完整。未触碰用户列出的任何禁改项。
