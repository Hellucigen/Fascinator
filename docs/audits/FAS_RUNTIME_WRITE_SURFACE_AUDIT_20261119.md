# FAS_RUNTIME_WRITE_SURFACE_AUDIT_20261119.md
## 全局运行时写入面审计（Runtime Write Surface Map）

**日期**：2026-11-19　**性质**：严格只读审计（源码级+生产数据枚举），零修改零启动零调用
**方法**：全路由提取脚本（190 端点逐一分类）+ graph_model 写函数清单 + data/ 持久化文件枚举 + 静默吞错统计（393 处 except Exception 于认知层）

---

## 1. 总览

| 维度 | 数量 |
|---|---|
| HTTP 路由总数 | 190 |
| **写路由（POST/PUT/DELETE）** | **104** |
| ├ W1 记忆/知识写入 | 8 |
| ├ W2 状态/调度写入 | 82 |
| ├ W3 配置写入 | 2（PUT /api/config、/api/autonomy/mode） |
| ├ W4 权限/执行写入 | 7（actions/execute、self/preference·emotion·goal·diffuse、desktop/action、cognition/call） |
| └ W5 破坏性写入 | **5**（activate/reset、buffer/clear、embedding/rebuild、internal/reset、chat/log/clear） |
| graph_model 写函数 | 7（add_node/remove_node/add_edge/remove_edge/remove_edges/update_edge/rename_node） |
| 运行时持久化文件（data/） | 264 个（含 **214 个测试残留**，见风险 R5） |
| 破坏性文件操作 | os.remove ×3（快照轮转/原子写临时文件——均为受控）+ shutil.rmtree ×1（pack 删除） |
| 静默吞错点（except Exception 于认知层） | 393 处（无日志的 except 占比高——本轮已登记为系统性风险 R4） |

## 2. 完整写入面清单（W 分类，按风险焦点列关键项）

### W3+W4（最高关注）
| 端点/函数 | 写目标 | 主体 | 授权 | 评级 |
|---|---|---|---|---|
| PUT /api/config → `_apply_cfg_updates` | config 内存+config_overlay.json | 用户/Charon/本机进程 | **敏感六键需 X-Config-Token（本轮已部署，生产 403 实测）**；普通键无鉴权 | W3 |
| POST /api/actions/execute + 节点 execution 字段 | **exec() 执行动作代码** | 用户/LLM 生成 | 双闸：`allow_api_execution_write`(默认 False) ∈ 敏感键 + 回环限制；D 层加固后开闸本身也需 token | **W4/中**（开闸链已封） |
| POST /api/packs/delete·import·create | 知识包目录（shutil.rmtree） | 用户 | 无 token | W5/中 |
| POST /api/packs/enable·disable | 加载开关 | 用户 | 无 token | 低 |
| POST /api/autonomy/mode、/api/pc_autonomy | 自主等级 | 用户（本机） | **经 D 层后走 token**（pc_autonomy∈敏感键） | W3/中→已收紧 |
| POST /api/cognition/call | 白名单调用（state/poll/summary/attach） | Charon/前端 | 白名单只读为主 | 低 |

### W5（破坏性五端点）
| 端点 | 实际行为 | 备份 | 评级 |
|---|---|---|---|
| /api/activate/reset | 激活清零（内存） | 不需 | 低（可重建） |
| /api/buffer/clear | buffer.clear()（内存对话缓冲） | 不需 | 低 |
| /api/chat/log/clear | `get_chat_log().clear()`——**对话账清空** | 无备份 | **中**（不可逆丢对话史） |
| /api/embedding/rebuild | FAISS 全量重建（图为准，安全） | 旧索引被覆盖（图是源） | 低 |
| /api/internal/reset | 内部状态重置 | state 快照存在 | 低 |

**共性**：五个端点均无 token/确认（与本机互信威胁模型一致）；**全部需要人工触达**（无自主触发路径）。

### W1/W2（其余 82 端点）
主体为用户/Charon 经 API 触达；**她自己的主动表达不经 API 写面**（cc 内部闭环：fermentation/digestion/_stamp_shared 直接写 kg）。全部落在图锁内、幂等或有界（本轮各报告已逐一验证）。

## 3. 调用链（三条主干）

```
用户 ─► Charon/HTTP ─► /api/nlp /api/config /api/packs ─► cc/graph_model/config_store ─► runtime_graph.json + overlay + chat_log.json
LLM 输出（她的表达） ─► cc._express 内部闸链（33+） ─► kg.add_node/_stamp_shared ─► runtime_graph.json（30s 自动保存）
自主模块（activities/living） ─► beats/digestion/fermentation ─► kg + activities_state.json + sts2_plays.jsonl
外部进程 ─► PUT /api/config（本机） ─► overlay.json ⚠ 唯一跨进程写面
```

## 4. 权限边界图

| 触发者 | 可达写入 |
|---|---|
| **人类（你）** | 全部 104 写端点；敏感键需 token |
| **LLM（她）** | 经 v2→_express 的图内学习（W1）；**无 HTTP 自调、无文件写、无代码写**（execution 写闸关闭且开闸需 token） |
| **自主模块** | 图内学习+状态层（W1/W2）—— fermentation/digestion/活动状态；无 W3/W4/W5 |
| **外部进程（本机）** | 104 端点全部可达（无鉴权）——含 W3/W5 ⚠（D 层已挡敏感六键，其余 98 端点仍开放） |
| **仅开发者** | 源码/config.py 默认值 |

## 5. 风险清单（真实发现，按严重度）

| # | 风险 | 级别 |
|---|---|---|
| R1 | **104 写端点中 98 个无鉴权**（本机进程可触达 W2 全部+W1 大部+W5 全部）——D 层只护了 6 个敏感键 | 中（本机威胁模型内已知；建议下轮同规格扩展） |
| R2 | **chat/log/clear 无备份不可逆**（对话账一键清空）——唯一"丢了就真丢了"的端点 | 中 |
| R3 | **214 个 cl_*.json 测试残留污染生产 data/**（ChatLog path 用 os.getcwd() 相对路径 + 测试 os.chdir）——测试卫生缺陷；纯垃圾无功能影响 | 低（登记待清） |
| R4 | **393 处 except Exception 于认知层**，大量无日志——发酵器 sort 案证明静默吞错能把"上线即失效"藏 6 天 | 中（系统性；已立"except 必留痕"纪律，存量待批清理） |
| R5 | **packs/delete + graph 删除端点可批量删节点**（/api/nodes/<id> DELETE 也开放）——无 token | 中低（人工语义） |
| R6 | **多线程同进程写 runtime_graph**（Flask/cc/living 三线程+30s 自动保存）——kg._lock 保护内一致；**跨进程**（C2 案）已有"确认唯一写者"纪律 | 已知已控 |

## 6. 十问逐答

1. **LLM 输出能否触发任意文件写入？** 否——她的输出经 33+ 闸进 kg/对话账；`execution` 字段（exec 面）写闸关闭且开闸需 token（D 层）。
2. **自主模块能否改自己的代码/Prompt？** 否——代码为静态文件；prompt 模板静态；无运行时写路径（源码核实）。
3. **能否注册新工具/扩权？** 否——executors 来自 config.py 静态表；skill_plugins 默认关且开关∈敏感键。
4. **Charon 能否绕过 FAS 权限边界？** 部分——Charon 经同机 HTTP 与她同权（本机互信模型）；D 层后敏感键同样需要 token（Charon 可配 token 保有管理能力）。
5. **绕过 /api/config 的敏感修改路径？** 无——config 唯一热写入口即 PUT（其余为启动读 env/文件）。
6. **不经学习机制的图谱批量写入？** 有——/api/nodes、/api/edges CRUD、packs/import、graph 导入（用户语义）；自主模块无批量写（逐节点+锁）。
7. **无备份的全局破坏性操作？** chat/log/clear（唯一）；其余均有图快照/备份/可重建。
8. **静默吞错路径？** 393 处 except（无日志占多）——发酵器 sort 案实证；已立纪律，存量清理待批。
9. **并发写竞争？** 进程内 kg._lock 全覆盖 ✓；跨进程已由 C2 案立"唯一写者确认"纪律 ✓。
10. **当前生产实际启用的写入能力**（源码默认/当前配置/运行状态三分）：
    - 源码默认：execution_write=False、插件=False、autonomy level=off、发送白名单
    - 当前 overlay：audit/ledger=True、expression_audit=True、suppression 冷却 120、**pc_autonomy.level=off**、qq_enabled=True、预算 150
    - 运行态：cc 脉冲中、living daemon 中、audit 层已实测拦截、发酵器 sort 已修复待观察

## 7. 最终结论

| 能力 | 是否具备 |
|---|---|
| 自主认知学习 | ✅（图内，可逆，有界——本轮验证） |
| 自主状态调整 | ✅（有界+护栏） |
| 自主配置修改 | ❌（无路径） |
| 自主权限扩张 | ❌（execution 写闸+敏感键 token 双封） |
| 自主代码修改 | ❌（无路径） |
| 自主数据删除 | ❌（W5 全部需人工触达端点） |

**学习与边界分离成立**：她能学的全在图里，她不能碰的都在闸外。

**遗留待批事项**：①R1——98 端点鉴权扩展（下轮同 D 层规格）；②R3——214 测试残留清理 + 测试 ChatLog path 改 tempfile（源码修改，本轮禁改未动）；③R4——393 处吞错留痕清理（分批）。

**审计完成。零修改、零启动、零调用、零删除。**
