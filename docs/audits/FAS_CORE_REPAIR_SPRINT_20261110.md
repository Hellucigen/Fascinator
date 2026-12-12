# FAS_CORE_REPAIR_SPRINT_20261110.md

## 修复清单（3 个真实缺陷）

| # | 缺陷 | 修复 | 验证 |
|---|---|---|---|
| 1 | **P5.38 rewrite 后未重审**——审 A 发 B 的版本错配（任务书点名的红线） | app.py 插桩重构为至多两轮循环：改写稿**必再过裁判**，最终发送文本=最后一次被审计的文本；终稿仍 veto 则带 `veto_after_rewrites` 标记发送（可用性优先可追责） | 循环结构静态断言 + audit/rewrite 模块级 6/6；运行级待真实流量 |
| 2 | **P5.37 v1 出口漏盖退避戳**——`_evaluate_expression`（仍在被 tick 调用，cc:4440）的 eligibility 出口无 `last_defer_ts`，v2 关闭时同一念头逐拍全量重评 | v1 出口补盖戳（与 v2 主出口对齐） | 静态断言 ②a + defer_backoff 6/6 |
| 3 | **hub_only 出口漏盖退避戳**——纯 basis 构成的结构性结局，basis 不变则每拍 log+重评空转（8h 实测 522 次） | hub_only defer 盖戳；新证据改变 last_change_ts→缓存键变→自动重评 | 静态断言 ②b |
| 4 | Charon **Stop 非幂等**——重复点击报 "fascinator not running" | 无管理中进程时静默成功（幂等 nil） | TestStopIdempotent（含收养 detach 后二次 Stop） |

## 各检查点结论（无缺陷项，如实通过）

- **self_ref（P0）**：资格闸只给生成机会，score/bar/去重/限速/审计五闸原样；借道 self_ref 的外部事实断言在审计层仍被拦（资格与证据两体系独立，③a/③b 断言钉死）；self_ref 字符串不进任何审计/惩罚逻辑。
- **分享饱（P1）**：veto 不消耗 ✓、裁判故障 fail-open 仍算真实成功（发出才饱）✓、只砍 semantic/self、episodic 记忆不动 ✓（①a-①d 全过）。重复表达再饱=每次真实消费，语义正确，登记不改。
- **WORLD_BRIEF（P1）**：只含存在边界+判定语（"清单里没有的她就没做过"），不含可引用的事实内容，③c 断言。
- **版本一致性（P1）**：审计插桩（app:7135）在 chat_log.record（7385）与通道返回之前——记录/发送/审计三者同一 `llm_answer` 变量 ✓；L1 短回应与 curiosity 直通路径同过出口 ✓；无绕过分支（语音/网页/QQ 全走 /api/nlp 单入口，voice_io.py 注释确认）。
- **Charon 生命周期（P1）**：双重身份验证（python exe + app.py cmdline）拒绝任意端口主人 ✓；killFn 失败返回错误不吞 ✓；端口无监听静默 detach ✓；Start 侧 occupied 拒 spawn 与端口释放延迟天然兼容 ✓；全模块测试 ok（38s 含新旧全部）。
- **测试纪律**：ownerFn/killFn 注入、零真实 OS/LLM/网络；旧 adopt 测试按用户变更的需求重写（非放水）。

## 测试结果

| 套件 | 结果 |
|---|---|
| test_core_repair（新，定向） | 11/11 |
| test_expression_audit / test_defer_backoff / test_self_ref_eligibility / test_reply_audit | 11/11、6/6、4/4、6/6 |
| Charon `go vet` + 全模块 | 清洁 / ok |
| pyflakes（三文件）undefined | 0 |

## 未解决与风险

1. rewrite 重审循环的**运行级**验证需真实 QQ 流量（离线只有模块级+静态级）。
2. v2 退避在念头被持续 rehearsal 时会被 `last_change_ts` 更新解除（1064 行）——高频反刍念头退避窗内可能反复重评；本轮未动（涉及意图生命周期语义，建议观察窗看实况再定）。
3. 分享饱对 basis>6 截断（`basis[:6]`）——超长 basis 尾部概念不衰减；影响极小，登记。

## 部署候选判定

**修复 1/2/3（FAS 三文件）与 Charon 幂等修复全部可进入下一次部署候选集**；Charon exe 未重建（约束），下次重建时幂等修复自动带上。生产保持停止，零启动零数据写入。
