# HARU_P526FA_DEPLOY_REPORT.md
## P5.26-F-A 主动表达 Citation Ledger 配置修复与生产验证报告

**日期**：2026-11-07　**范围**：仅配置（overlay +1 键），零源码/Prompt/模型/数据改动

---

## 一、部署前检查（§一）

| 项 | 结果 |
|---|---|
| overlay 完整结构 | 27 键（顶层含 `citation_ledger_enabled: true`，**无 `continuous_cognition` 键**——该子配置出厂由 cc.__init__ `setdefault` 创建，cc:186） |
| merge_overlay 合并逻辑 | config.py 无 `continuous_cognition` 出厂键 → `isinstance(config.get(k), dict)` False → 标量覆盖路径 `config[k]=v` 整 dict 注入；cc `setdefault` 返回注入 dict，其后 33 个 setdefault 默认键照常补入——**实测（P5.26 cfgtest + 本轮 GET /api/config 验证）无覆盖无丢失** |
| 现有 `continuous_cognition` 配置 | overlay 无；运行时由 setdefault 生成（33 键） |
| 新增键影响 | 仅 +1 键，与 33 个既有键并存（见 §三运行时证据） |
| 备份 | `E:\Project\p526fa_backup\config_overlay.json.pre_fa`，SHA256 `2691…31DA`；新文件 SHA256 `1B19…45A2` |
| 部署时生产状态 | PID 23160（F1 实例），graph 200，17:21 |
| F1 完好性 | app.py `P5.25-F1` 注释在位（grep 命中），未触碰 |
| 附属清理 | 发现两个漏杀的 P5.26 沙箱实例（33320/37492，CommandLine 不含 p526 导致上轮过滤失效）——确认身份（:5003/:5004）后清除，现生产独存 |

## 二、实际配置 diff（唯一修改，§二）

```diff
   "companion_charon_enabled": true,
   "citation_ledger_enabled": true,
-  "qwen_model": "qwen3.8-flash"
+  "qwen_model": "qwen3.8-flash",
+  "continuous_cognition": {
+    "citation_ledger_enabled": true
+  }
 }
```

部署方式：停 PID 23160 → 启动新实例（配置文件仅启动时加载，无热重载路径）→ PID **35248**，graph 200（17:26）。

## 三、运行时开关读取证据（§三"首先确认"四项）

**GET /api/config 实测（运行中实例自报，同一 config 对象即 cc 读取源）**：

```json
top:  citation_ledger_enabled = true
cc 子配置: continuous_cognition.citation_ledger_enabled = true   （子配置 33 键，setdefault 默认全保留）
```

第四项（`_express` ledger 装配条件实际为真）：`cc.cfg` 与 API 返回的是同一 config 字典的同一子键（`self.cfg = config.setdefault("continuous_cognition", {})`，cc:186）→ gate `self.cfg.get("citation_ledger_enabled")` = True（代码路径唯一，无环境变量覆盖——grep 证实该键仅 cc:3287/3467 与 app:6798 三处消费）。

## 四、观察指标（§四，本实例 17:26 起约 70 分钟窗口）

| 指标 | 值 |
|---|---|
| express_eval 总数 | ~1400 拍（tick 连续推进） |
| verdict 分布 | defer/eligibility_no_evidence 791（最新一轮），0 异常 verdict |
| 主动表达写入 | 0 条（express 判定 1 次在 17:26-17:35 窗口 → no_speak×2，与 P5.24 生产"来源无具体话题"同型） |
| no_speak | 2（17:2x 窗口），后续窗口 0 |
| LLM 调用失败 | 0 |
| 意图废弃/语义重复弃权 | 0 |
| CitationGate 违规（编造引用剔除） | 0 |
| 历史主动行基线 | 修复前 332 条主动行**全部 claims=N**（对照基线确立） |
| 新主动行 | 窗口内 0 条（自然频率低：历史约 3 条/日且多为 no_speak） |

**生产原生主动行 claims 样本：尚未自然出现**（诚实标注）。补偿性证据链：
1. 同一代码路径已在隔离环境全链验证（P5.26 §四 B 形态：ledger 装配→闸链→record(claims=ungrounded)）
2. 被动侧同一落账/回流机制已在生产实证（F1 后 15:52:59 行 claims 落账 + L3 注记）
3. 运行时开关三层值已实测为真（本报告 §三）

**被动回流验证（§三-5 机制部分）**：render_recent_dialogue 对带 claims 主动行的注记消费已在 P5.25F1 以真实生产结构验证（ungrounded → "（注：其中…当时没引用证据…）"）；待自然带账主动行出现后可对生产行直接复验（命令已备）。

## 五、正常表达对照与异常（§三 1/2/6）

- 无重复表达（语义重复弃权 0）、无异常延迟（无调用失败/无堆积告警）、no_speak 频率与修复前同型（低频、来源无具体话题）
- 无自发主动表达样本期内无法直接采样"想象/偏好是否受影响"——隔离验证（P5.26 §五）已证 ledger 附加零压制；此项转入观察窗（下次自然主动行出现时核对其无 FACTIVE 句是否照常自由输出且不进事实账）

## 六、回滚（§五）

1. 恢复配置：`cp E:\Project\p526fa_backup\config_overlay.json.pre_fa E:\Project\Repositories\Fascinator\data\config_overlay.json`
2. 重启生产实例（同部署方式）
3. F1 独立于本配置（app.py 源码），不受影响，无需检查但建议 `grep P5.25-F1 app.py` 复核
4. 数据层无需回滚（claim 账 additive；本窗口零新写入）

## 七、待观察窗收口项（不阻塞本轮）

1. 首条自然主动行的 claims 落账实证（预计数小时-1 日内随自然表达出现）
2. "刚刷到/刚看到"型无据指称的出现率对照（修复前基线：P5.26 沙箱 3 条/45 分钟自发；生产历史主动行含"刚上线的 Steam 我扫到一眼"等同型）
3. no_speak 比例变化（ledger 附加对生成沉默率的影响）
4. F-B（读取层级归一）与 F-C（_raw_dialog claim 注记）维持待批状态

**生产状态差异：config_overlay.json +1 键（哈希在案）；零源码/数据改动；实例 PID 35248 运行正常。**

**本轮完成。停止，不实施 F-B/F-C，不提交 Git commit，等待下一步批准。**
