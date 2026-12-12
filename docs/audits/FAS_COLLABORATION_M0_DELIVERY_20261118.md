# FAS_COLLABORATION_M0_DELIVERY_20261118.md
## CollaborationBridge M0 交付——外部 Agent Server 最小连接验证

**日期**：2026-11-18　**依据**：FAS_EXTERNAL_AGENT_COLLABORATION_RESEARCH.md（第一阶段）
**边界遵守**：未接生活循环/认知图/表达系统；未新增 activity kind；未启动生产服务；未调真实 LLM；**未安装任何依赖**（纯标准库 urllib/http.server）；零 Git 操作

---

## 1. 实际源码修改

| 文件 | 状态 | 内容 |
|---|---|---|
| `collab_bridge.py` | **新增**（~330 行） | CollabConfig / AgentServerClient / CollaborationBridge / 异常体系 |
| `tests/test_collab_bridge.py` | **新增**（~370 行） | Mock Agent Server（真 HTTP 栈）+ 24 断言 |
| `docs/audits/`（本文件） | 新增 | 交付报告 |

**未修改任何现有源码文件**（app.py/activities/continuous_cognition 等全部零触碰——M0 边界）。

## 2. 模块结构

```
CollabConfig（dataclass）
    base_url / api_key / timeout_s / get_retries / retry_gap_s / workspace_dir
    from_env()：FAS_COLLAB_SERVER_URL / FAS_COLLAB_API_KEY /
                FAS_COLLAB_TIMEOUT_S / FAS_COLLAB_WORKSPACE

AgentServerClient（REST 薄客户端，urllib）
    ping()                    GET  /                          健康检查（异常→False，ModTransport.health 同构）
    create_conversation()     POST /api/conversations          幂等（已存在→200）
    run(id)                   POST /{id}/run                   409→CollabConflictError
    get_conversation(id)      GET  /{id}
    conv_state(info)          宽容解析（status/state 双读，缺省 unknown 不伪装）
    final_response(id)        GET  /{id}/agent_final_response  404→None（无结果≠失败）
    pause(id) / interrupt(id) POST /{id}/pause | /{id}/interrupt
    delete(id)                DELETE /{id}

CollaborationBridge（FAS 侧语义层）
    start_task(brief, workspace_dir=…) → CollabTask   创建+提交（run 撞 409 → 记
                                                      already_running，不视为失败）
    status(task_id) → CollabTask（刷新服务器侧状态）
    result(task_id) → {task, response, raw}           无最终回复→None（不伪装）
    pause_task / interrupt_task / delete_task / list_tasks
    台账：tasks_store 注入式（M0 内存 dict；后续接 Haru 换持久化，接口不变）

异常体系：CollabError ← ConnectionError / TimeoutError / HTTPError(code,body) ← ConflictError(409)
```

**错误处理纪律**（与 ModTransport 的差异及理由）：
- GET 幂等 → 连接错误与 5xx **短重试**（`get_retries` 次，间隔可配）
- **POST 一律不自动重试**——run 非幂等，重复执行比失败更危险（ModTransport 全路径重试，因其操作读态/幂等；Bridge 语义不同）
- 409 专类 `CollabConflictError`，Bridge 层转译为 `already_running` 状态
- 超时归一 `CollabTimeoutError`（socket.timeout 与 URLError(reason=timeout) 双路径都接）

## 3. 接口调用示例

```python
from collab_bridge import CollabConfig, CollaborationBridge

# 配置外置：构造注入或环境变量（FAS_COLLAB_SERVER_URL / API_KEY / TIMEOUT_S / WORKSPACE）
cfg = CollabConfig(base_url="http://127.0.0.1:8020",
                   api_key="<X-Session-API-Key>",
                   workspace_dir="E:/Project/Repositories/Charon")
bridge = CollaborationBridge(config=cfg)

# 创建任务 → 提交执行（默认 OpenHands preset agent + confirmation-policy 建议服务器侧设 per-action）
t = bridge.start_task("给 Charon 桥接加重连退避，初始 2s 指数退避",
                      workspace_dir="E:/Project/Repositories/Charon")
print(t.task_id, t.state)                       # uuid-…, running

# 查询状态（刷新服务器侧）
t = bridge.status(t.task_id)
print(t.state)                                  # running / finished / paused / unknown

# 获取结果（尚无最终回复 → response=None，不伪装）
r = bridge.result(t.task_id)
if r["response"]:
    print(r["response"])

# 控制
bridge.pause_task(t.task_id)                    # 软停（等当前 LLM 调用结束）
bridge.interrupt_task(t.task_id)                # 即断（取消在飞请求）
bridge.delete_task(t.task_id)                   # 终止并清台账
```

## 4. Mock Server 测试（tests/test_collab_bridge.py，24/24 全绿）

Mock = `http.server.ThreadingHTTPServer` @ 127.0.0.1 随机端口（真 HTTP 栈：连接/超时/状态码/认证头全真，仅服务器内容为桩；零外部网络）。

| 组 | 断言 | 覆盖 |
|---|---|---|
| A1 | 1 | 健康检查 |
| A2 验收链 | 5 | 创建→提交→状态（running→finished）→无结果 None→final_response |
| A3 生命周期 | 3 | pause→paused / interrupt→即断 / delete 清台账 |
| A4 重复提交 | 2 | 重复 run→409 Conflict；start 撞 running→already_running 不炸 |
| A5-A6 | 2 | 404 未知 id；500 带 body |
| A7-A9 网络语义 | 6 | 连接拒绝/超时归一 CollabError 子类（Windows 未监听端口可能 DROP→超时，双路径都接）；ping 优雅降级 False；401 认证 |
| A10-A11 重试纪律 | 3 | **POST 不自动重试**（到达计数差值=1，非幂等）；GET 5xx 两次失败第三次成功（计数=3） |
| A12-A15 | 4 | from_env 四项；台账可列；final 404→None；create 幂等 |

**打磨中揪出并修复的缺陷**（断言驱动）：
1. `_req` 重试计数双计（except 手动 +1 与 finally 叠加）→ 名义 2 次实际 1 次——统一 finally 计数
2. GET 5xx 未走重试分支 → 补齐（4xx/POST 仍不重试）
3. Mock handler 传参错误（绑定方法 vs 类）→ 闭包工厂改名 `_make_handler()`

## 5. 测试结果

- **test_collab_bridge.py：24/24 全绿**（timeout 90s 实跑约 3s）
- **全量回归 117/119**（含本链路 collab_bridge 24 与 voice_interrupt 36）——两失败均为 P5 冻结时已定性的既有环境伪影（test_activities A8a 沙箱音频排空、test_voice_loop B4 ASR 对正弦音幻觉），M0 新增文件未触碰任何现有源码，零回归
- Mock 的 ConnectionAbortedError 为服务器线程对超时后已断开连接的写回噪声，不进断言

## 6. 后续接入 Haru 的最小方案（M1 建议，未实施）

按研究报告 §7 排序，Bridge 接口已为其预留：
1. **节奏接线**（最小）：进度摘要 → `activities._recent_events`（"agent_progress" kind）+ `cc.note_pressure("agent_task", 0.3)`——她自然知晓，不逐事件刷屏
2. **委提案批准链**：`POST /api/collab/propose`（brief 强制携带 Haru 预期）→ 用户批准 → `start_task`
3. **结果入图**：`_note_experience(kind="activity_agent")` + expected/verdict/evidence=[conversation_id]——只进体验层，不产事实边
4. **台账持久化**：tasks_store 换 `data/collab_tasks.json`（接口不变）
5. **真机对接**：本机起 `openhands-agent-server`（uv 安装其包，Docker 沙箱档位），Bridge 指向真实端口做一次端到端——**真实服务器字段名（status 等）在此步核验**（M0 已用双读宽容解析兜住）

## 7. 诚实边界

- **已实现+已测试**：REST 客户端全端点、Bridge 语义层、错误语义（含重试纪律）、Mock Server 生命周期
- **尚未验证**：真实 OpenHands Agent Server 对接（响应字段名按宽容解析兜底）、Docker 沙箱档位实际资源占用、Haru 侧任何接线（M0 边界明确禁止）
- **配置未写入 config_overlay.json**（遵守"不修改配置"边界）——部署时以环境变量注入即可，无需改文件
