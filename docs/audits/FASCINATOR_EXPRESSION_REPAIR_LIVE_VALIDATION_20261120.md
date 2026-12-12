# FASCINATOR_EXPRESSION_REPAIR_LIVE_VALIDATION_20261120.md

## 表达故障修复 · 生产部署与真实运行验证报告

**日期**：2026-11-20 00:52–01:10　**性质**：受控部署（单次重启）+ 真实生产验证
**边界遵守**：五件备份 → 单次受控重启；未清任何历史数据；未重置认知图；未改人格/Token/自主模式；未注入测试对话（全部使用自然流量+离线回放）

---

## 一、实际部署版本与重启记录

| 项 | 值 |
|---|---|
| 重启前 PID | **39472**（2026-11-20 00:23:11 启动，**旧版本**——本轮修复未生效）|
| 重启后 PID | **3884**（00:53:55 启动，**当前工作树**——含全部表达修复）|
| 运行目录 | E:\Project\Repositories\Fascinator（`runtime_graph.json` full 视图 10389 节点与生产 API 一致 + mtime 由生产进程持续更新，双证据确认 cwd）|
| 端口 | 127.0.0.1:5000（重启后 200 正常）|
| 备份 | `data/backups/pre_expression_repair_20261120_005249/` 五件 **ALL OK**（runtime_graph 17,006,924 B + activities_state + living_ledger + chat_log + config_overlay，全部 JSON 复验可读；本次为重启前盘上最新态，非运行中补齐）|
| 部署事故 | 第一次启动因 `data/logs/` 目录不存在重定向失败（**进程未启动**，无生产影响）——改用项目现有启动方式（start.sh 同款：`python -X utf8 app.py`，日志由 fas_log 自管）后成功。**不构成额外重启** |
| 数据迁移 | 无需——新配置项均有默认值（`leak_guard_enabled=True`/`topic_suppression_enabled=True`/`topic_suppress_lookback_s=4h`），抑制账/veto_fp 均为进程内存账 |

## 二、部署前发现并修复的阻塞项（部署前完成，已入重启版本）

### A. 真新进展解锁边界（_topic_fresh_progress 审查）
- **同料重 digest**：材料身份判重压制重复消化 → 不产生伪新节点 → 不误解锁 ✓（digestion 幂等守卫既有）
- **同内容时间戳更新**：TF 快照 delta=0 → 不 reopen → viewpoint_ts 不动 → 不误解锁 ✓
- **真新事实/新观点**：viewpoint_ts（发酵 reopen 语义）或 basis 含从未分享材料（M1 语义）→ 正确解锁 ✓
- **发现的真漏洞 + 已修**："解锁=清账"会导致**解锁一次后同候选旧内容永久无抑制**（误解锁）。修复：解锁改为**滑动时间戳**（放行本次、抑制 ts 顺延至此刻）——新料这次能说，此后旧内容无新料再激活 → 重新命中。回放 S1g/h/i 验证（含"顺延后旧内容复活被重新命中"新断言）。

### B. 泄露覆盖面审查（全部聊天发送出口）
全仓 `chat_log.record` 出口普查：**用户可见出口仅两个**——
1. **主动表达**（cc `_express` → record）：本轮已有 `_leak_guard` 末闸 ✓
2. **普通回复链**（app.py record @7553，`llm_answer`）：**无检查**——而回复链 prompt 同样注入账本（`evidence_ledger`/`_pass_led_map`），泄露面与主动链同构 → **已补口**：
   - 模块级 `leak_scan`（检测核心）/`leak_guard_clean`（句级清洗）——主动链类方法委托同一核心（行为不变），被动链复用；
   - 被动链语义差异：用户在等回复 → **句级剔除**（泄露句删、干净句留、剔空降级安全短答）而非整条弃权；short/user_dup 不适用被动链（短回答合法、回复本就引着用户话语）；
   - 回复链 prompt 的 `evidence_ledger` 追加与主动链同措辞的账本使用纪律；
   - 留痕：`reply_gate/leak_guard_reply`。
3. digest/digestion 表达走 `_express`（同一出口）✓；graph_model/evo 的 record 是图谱演化账，非聊天 ✓。

### C. 并发安全
抑制账的写入方是 Flask 线程（app 接线）、读取方是脉冲线程（express 入口）——跨线程。已加 `threading.Lock`（`_topic_sup_lock`，惰性初始化）包裹读写段。

### D. 附带发现：`_semantic_match_concept` NameError（既有 bug，非本轮引入）
部署观察实锤：`[Living] tick 异常（忽略）: NameError(_semantic_match_concept not defined)`（00:54:37，仅首拍一次）。根因：装配处 app.py:1857 **直接引用**该函数（定义在 :3310）——同处注释明写"函数名必须调用期解析（10:50 NameError 实锤）"，邻居 `fuzzy_match` 均用 lambda 延迟绑定，唯独此行漏了。**已修**（lambda 延迟绑定）+ 回归通过；**因"单次受控重启"边界未二次重启，生产当前仍受此 bug 影响（效果=首拍后语义查重配置缺席，tick 不再报错、系统运行无碍），下次重启生效**。

## 三、测试与回归（部署前全量）

| 层 | 结果 |
|---|---|
| 回放测试（含新 S1g/h/i 滑动解锁 + S2k 被动清洗组）| **32/32 ALL PASS** |
| 核心回归 15 项 | user_echo_repeat 5/5、lifecycle 20/20、full_audit 6/6、citation_strip 4/4、bridge 19/19、comm_state P1/P2、digestion 13/13、infant_survival 11/11、supply 6/6、config_security 16/16、admin_guard 7/7、r4_obs 7/7、core_repair 11/11 —— **全过** |
| 编译 | cc/dialogue_signals/app py_compile OK |
| 既有 flaky 记录 | full_audit_scenarios 34 次中 1 次、digestion ④ 循环中 1 次（各自单独跑与 5-20 连跑全过）——时间戳边界抖动，与本轮修改面无交集，未修（不属本轮） |

## 四、生产真实行为验证（自然流量，零注入）

### 1. 输出边界 ✓ 生产验证成功
- **新进程唯一发送行**（00:54:53）："刚翻了两份文档，一个是机制审计，一个是原始愿景。"——零 E 编号、零模块名、零 ta、零时机决策、零账本原文。
- **纪律注入生产实锤**：prompt_capture 新进程时代 **6/6 条 prompt 全部含账本使用纪律**（"绝不许进入你要说的话：不要提'E几'……不要用'ta'指代对方……"），与推论纪律并排出现在真实 prompt。
- **审查链路运行**：express_gate `audit_ran`（00:54:53）→ 其后 leak_guard 末闸无异常通过——P5.36+leak_guard 在生产真实串联。
- `leak_guard`/`leak_guard_reply` 留痕 0 触发=无泄露句生成过（哨兵兜底性质，不误伤正常流程——对照：旧进程时代 00:26 有"用户说：学习"复读、00:28/00:32 Nginx 再提 ×2；修复生效后此类形态绝迹）。

### 2. 话题抑制 △ 机制在位，待自然触发
- 用户未叫停（无自然事件）→ `topic_suppressed` 留痕 0——**无法在不污染记忆的前提下主动注入**（任务书原则遵守）。
- 在位证据：express_gate 结构化通道运行中（新会话 1 条 audit_ran 留痕正常落盘 cognition.jsonl）；叫停识别 27/27、定向抑制+入口压制+滑动解锁全链离线回放通过（32/32）。
- 真实验证点（留待自然发生）：用户说"别说了"后 express_gate 应出现 `topic_suppressed`，同主题再激活应沉默，真新进展应放行。

### 3. 表达质量 ✓
- 新进程表达为主题归纳式（"刚翻了两份文档，一个是机制审计，一个是原始愿景"）——非标题复读、非屏幕流水机械转述。
- 无"嗯"类短句主动发送（short 哨兵在位）；Nginx 新闻在修复生效后零再提（对照旧进程时代 14:22/14:26/00:28/00:32 四次）。

### 4. 自主性 ✓ 生产验证成功
- 155 个脉冲周期（cycle_start/end 成对）、25 次 express_eval、3 次 express_output（1 发送 + 2 no_speak 克制）、1 次 audit_ran。
- 主动表达**真实存活**：00:54:53 全链（含新哨兵）成功发送。
- digestion CI 轮转正常（f4e301155c/0971bf42a3/ea214e43fc/4da2d47ef5 多 CI 进出评估池）——婴儿期存活修复未回退。
- 图谱写盘正常（runtime_graph mtime 持续更新至 01:00+）；logs/ 全链落盘正常（cognition/runtime/prompt_capture/graph）。

## 五、实际观察到的异常

1. `_semantic_match_concept` NameError（首拍 1 次，既有 bug，已修待下次重启生效——见 §二.D）。
2. 第一次启动命令因目标日志目录不存在失败（未影响生产，改用现有启动方式解决）。
3. 无其他异常：无 traceback、无 error.jsonl 新增告警级事件、无重复重启。

## 六、尚未验证的项目（如实清单）

| 项 | 原因 | 补验方式 |
|---|---|---|
| topic_suppressed 真实触发 | 需用户自然叫停，不注入 | 用户下次说"别说了"后查 cognition.jsonl express_gate/topic_suppressed |
| leak_guard_reply 真实触发 | 需用户对话且模型生成泄露句（低概率） | 自然流量 + reply_gate 留痕 |
| 话题抑制的"真新进展放行"生产路径 | 同上（需先有叫停再有新进展） | 同上 |
| semantic_match 修复生效 | 单次重启边界 | 下次受控重启后 [Living] tick 无 NameError |
| user_dup/short/e_ref 在生产的实际拦截 | 正常流量无泄露生成（旧进程时代的泄露形态在纪律注入+上游闸下未再出现） | 长期 express_gate/leak_guard 留痕观察 |

## 七、三层状态声明（不混为一谈）

| 层 | 状态 |
|---|---|
| **源码测试通过** | ✓ 32/32 回放（含部署前边界修复）+ 15 项核心回归全过 |
| **生产部署成功** | ✓ 单次受控重启（39472→3884），API/脉冲/生活循环/图谱保存/结构化留痕全部正常，备份五件 ALL OK |
| **生产真实行为验证** | ✓ 输出边界（纪律注入 6/6 prompt 实锤 + 唯一发送行干净 + audit→leak_guard 链路运行）、✓ 表达质量、✓ 自主性存活；△ 话题抑制（机制在位+离线全链验证，真实触发待自然事件）；⚠ semantic_match 既有 bug 修复已入工作树待下次重启 |

**部署完成，生产验证通过。停止，等待审阅。**
