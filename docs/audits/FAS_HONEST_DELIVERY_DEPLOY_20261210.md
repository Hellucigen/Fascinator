# FAS 诚实投递记账修复部署报告（2026-12-10）

## 1. 问题

用户 QQ 没收到主动投递，但系统记 `delivery_settled success=true`，主动话语也进了 `chat_log`。
取证（11:29 / 11:32）：

| 时间 | QQ 通道事实 | 系统记账 |
|---|---|---|
| 11:29:35 | `[Channel] send_failed qq ← self: OneBot 不可达 WinError 10061`、`[QQ镜像] 主动话语未送达` | 11:29:38 记 `delivery_settled success=true`，"生日快乐"写进 chat_log |
| 11:29:38 | `throttled qq ← self: 同文去重或最小间隔未到`（失败那次占了 120s 窗口） | — |
| 11:32:06 | `sent qq ← self: 已送达 OneBot 服务`（HTTP 受理层，非 QQ 到达） | "今天是你生日"记 success=true，用户未收到 |

## 2. 根因

1. `app.py:_QQProactiveMirror.deliver()` **恒返 True**（2026-10-23：QQ 失败不影响 Charon 主通道）。QQ 通道的失败被吞，上层拿不到。
2. `continuous_cognition.py:note_delivery()` 的 success 来自 `communicate` 动作，该动作只发 `charon` 通道，**与 QQ 无关**；主通道成功即记全链成功。
3. `chat_log.record(proactive=True)` 写在**投递之前**，无论是否送达都进材料账。

## 3. 修复（独立副本改，生产零改动至验证通过）

副本：`data/backups/honest_delivery_20261210/`

| 文件 | 改动 |
|---|---|
| `app.py` | `_QQProactiveMirror` 增加 `last_result` 存真实回执；`deliver()` 返回 `bool(r.get("ok"))`，异常返回 False（非主动话语仍 True，不算本通道失败）。Charon 主通道不读该返回值，隔离语义不变。 |
| `FAS-Cognitive/continuous_cognition.py` | ① `_express` 收集各外部通道回执到 `CI.extra_attrs.delivery_mirrors`；镜像抛异常也落账为未送达。② `note_delivery` 见 `qq.ok=False` → 整体 `success=False`、reason 标 `qq_mirror_failed:*`，`delivery_settled` 日志与 CI delivery 带 `mirrors` 字段。③ proactive chat_log 写入后移到投递之后，QQ 明确未送达则不写。 |

未触碰：模型、Token、NO_SPEAK、频率、冷却、认知证据闸、复读闸、去重窗口参数。

## 4. 验证

| 测试 | 结果 |
|---|---|
| `test_honest_delivery.py`（新写，副本优先加载） | **18/18 PASS**：QQ 失败→say_failed+不写 chat_log；QQ 成功→delivered+写；无镜像→旧行为；镜像异常→say_failed+不写；直接 note_delivery 回归；app 源码契约 |
| `FAS-Cognitive/tests/test_qq_channel.py` | 10/10 PASS |
| `FAS-Cognitive/tests/test_arch_decoupling.py` | 18/18 PASS |
| `FAS-Cognitive/tests/test_proactive_delivery.py` | 生产 8 项失败 / 副本 8 项失败，**完全一致**（既有桩过时不匹配当前代码，非本次引入） |
| `tests/test_commit_p3.py`、`test_commit_p42.py` | 生产/副本同一既有错误（SimpleNamespace 桩缺 `_norm_topic_key`），非本次引入 |

## 5. 部署与回滚

- 生产原文件备份：`data/backups/rollback_20261210_honest_delivery/`（`app.py` `f5f0a111…`、`continuous_cognition.py` `b741be36…`）
- 部署后哈希：生产与副本逐字节一致——`app.py` `0b205c57…`、`continuous_cognition.py` `ec991518…`
- 旧进程 PID 17736 已停；新进程 PID 31596，`127.0.0.1:5000` 监听正常，启动日志无 Error/Traceback。
- 回滚：停当前进程，把 `data/backups/rollback_20261210_honest_delivery/` 下两个文件复制回 `app.py` 与 `FAS-Cognitive/continuous_cognition.py`，重启。

## 6. 遗留（本次未做）

- **QQ "受理但未到达" 未解决**：11:32 NapCat 返回 ok，但用户 QQ 侧没看到。只读探测显示 OneBot 在线（`get_status online=true good=true`）、目标号 892755828 在白名单。需查 NapCat 侧日志或发一条测试投递验证——均需用户授权。
- 本次没有发任何测试消息到 QQ，也没有改 NapCat 配置。
