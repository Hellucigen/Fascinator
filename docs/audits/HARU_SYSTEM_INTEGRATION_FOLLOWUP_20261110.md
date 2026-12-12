# HARU_SYSTEM_INTEGRATION_FOLLOWUP_20261110.md
## 系统集成审计与缺陷修复（第二阶段自主任务）

**日期**：2026-11-10 00:0x-00:40　**窗口**：约 40 分钟　**生产**：FAS 29464 运行中原样（零触碰），SnowLuma 运行中（零触碰），Charon 停止

---

## 1. 集成审计（§九-1）

### expression audit + P5.37 defer：发现并修复一个真实集成缺陷

**缺陷**：P5.36 审计块插在感知闸之前，但它后面还有两个**会修改 text 的闸**——归属核验（strip_unsupported_user_quotes 剥离用户引语）和 ENV 闸（剔除环境断言句）。后果：**chat_log 记录的 claims 对应审计时版本，实际发送的是被后置闸修改过的版本**——正是任务书 §一-A 点名的"claims 与发送文本版本错配"。

**修复**：审计块移至 ENV 闸之后、chat_log.record 之前（text 定稿点）——审计对象=最终发送文本。回归 11/11 ✓（veto/pass/fail-open 全语义保持）。

### QQ typing provider：5/5 全过
缺失防御 ✓、挂起生效 ✓、异常不阻塞 ✓、幂等 ✓、未挂接 False ✓。

### Charon P5.33：覆盖终检无遗漏
三入口（Start/TryAdopt/Restart）+ 单飞 startMu + adopted 幂等 + occupied 拒 spawn 全覆盖；窗口重开不触发 Start（前端仅手动按钮）；`go vet/build/test` 全绿。

## 2. 重复写入审计（§九-2 区分）

| 层 | 结论 |
|---|---|
| **实际节点** | **0 重复**——PTCG招式:N 共 1,755 个全部唯一（add_node 幂等返回 False） |
| 日志 | "node_added" 867 次为**重复 add 尝试的日志**（调用者对已存在节点仍记日志）——写入放大（CPU/日志噪音）但无数据污染 |
| 定性 | 登记不动（add_node 内部幂等是正确的；日志去噪收益低） |

## 3. 新发现问题（§九-3）

| # | 问题 | 严重度 | 证据 | 状态 |
|---|---|---|---|---|
| 1 | **claims/发送文本版本错配**（审计块位置） | 中——账本污染回流注记 | 源码顺序（cc:3569 audit vs 3714/3736 剥离闸） | **本轮修复 ✓** |
| 2 | **裁判"包装式编造"绕过**（"我感觉你昨天已经把卡组打完了"判 inner） | 中——伪装断言免审 | 边界回归实测翻转点 | **本轮修复 ✓** |
| 3 | SnowLuma OneBot 上报不带 Authorization header（用 ?access_token= query） | 低——已由 FAS 入站三形式兼容覆盖 | 生产 accepted ✓ | 已兼容 |
| 4 | FAS 入站免鉴权在 qq_token 为空时对所有本机 POST 开放 | 信息——绑定 127.0.0.1，本机进程可写 qq 通道 | 设计如此（qq_token 空=本机免鉴权） | 登记 |
| 5 | test_express_pipeline POC3-13 stub 缺失（既有失败，非本轮引入） | 低 | git HEAD 定性（HEAD 无 epistemic_annotate） | **本轮修复 ✓** |

## 4. 实际修复（§九-4）

### 修复 1：审计块移位（continuous_cognition.py）
从感知闸前（3569）移至 ENV 闸后、`now = time.time()` 前——**审查对象=最终发送文本**。旧位置的 claims 在归属/ENV 剥离后与发送文本错配。选择此位置而非 record 前：veto 需要 `_register_veto_fp`（told 落账前的 veto 不污染 told 账）。影响：ENV/归属剥离后的 text 由裁判终审——claims 与发送版本严格一致。

### 修复 2：裁判 prompt 堵包装式编造（expression_audit.py _AUDIT_SYS）
新增规则："我感觉/我觉得只豁免第一人称自身的感受与偏好——包装对外部世界或对方行为/状态的断言仍是 kind=factual"。实测：该案例从 pass 翻转为 veto ✓（回归 7/7）。

## 5. 测试（§九-5）

| 命令 | 结果 | 隔离方式 |
|---|---|---|
| `pyflakes app.py` | undefined name = 0 | 静态 |
| `tests/test_expression_audit.py` | **11/11 ALL PASS**（移位后复跑） | stub llm + 隔离 tempdir |
| `tests/test_expression_boundary.py` | **7/7 语义边界 + mock 层 PASS** | 真实 qwen 冒烟（受控 7 次调用） |
| `tests/test_typing_provider_chain.py`（新） | **5/5 ALL PASS** | 纯 mock |
| `tests/test_defer_backoff.py` | 6/6（上轮，未回退） | 真值表 |
| `go vet ./... && go test ./backend/modules/`（Charon） | 全绿 ok | 源码+mock 测试 |
| `pyflakes app.py`（POC3-13 stub 缺失） | 既有失败→**已修** | stub 补齐 |

## 6. 未完成事项（§九-6）

- 审计 veto 的误伤率确认——需自然流量（当前样本 1，且为正确拦截）
- typing provider 真实 QQ 行为验证——需 NapCat 替代品（SnowLuma）接 QQ 好友私聊后自然发生
- Charon P5.33 修复的实机验证——需 exe 重建+启动（待授权）
- 全部改动 Git commit——待你批准

## 7. 环境确认（§九-7）

FAS（python×1，29464，graph 200）✓ 运行中原样｜SnowLuma（node×5，QQ 主号在线）✓ 运行中原样｜Charon ✓ 停止。零进程操作、零生产数据写入、零 commit。

## 8. 下一步建议（只给一个）

**观察窗收口**：让 Haru 用 QQ 自然运行 24-48 小时（零干预），收一个完整窗口的 audit veto/pass 分布+typing provider 实际触发+defer 退避降频效果——这是当前唯一缺的证据类型（其余全部已验证）。之后统一做一次 Git 分批 commit。

**完成。停止，等待指令。**
