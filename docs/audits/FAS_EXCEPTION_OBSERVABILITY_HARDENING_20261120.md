# FAS_EXCEPTION_OBSERVABILITY_HARDENING_20261120.md
## 认知层异常可观测性治理（R4 · 第一批）

**日期**：2026-11-20　**依据**：FAS_RUNTIME_WRITE_SURFACE_AUDIT_20261119.md §5 R4（"393 处 except Exception 于认知层，大量无日志——发酵器 sort 案证明静默吞错能把'上线即失效'藏 6 天"）
**边界遵守**：未动算法/状态机/调度参数/表达策略/生产记忆；未启动生产服务；未做生产异常注入；分批——其余异常登记未改

**原则遵守声明**：不以减少 except 数量为目标（本轮 except 总数几乎不变），以减少不可见的功能失效为目标。

---

## 1. 异常处理分类统计

### 1.1 口径说明
393 处为 2026-11-19 审计的"认知层"口径。本轮对**第一批范围（任务书 §6 的 10 个关键模块）逐处精读分类**，其余模块（app.py 472 处、nlp_processor、ui_desktop 等宿主层）按模式扫描登记、不在本批。

### 1.2 第一批 10 模块的语义模式分布（脚本实测）

| 模块 | bare_pass | ret_default | 已有日志 | other* | 合计 |
|---|---|---|---|---|---|
| graph_model.py | 2→**0** | 0 | 8→**14** | 4 | 14 |
| digestion.py | 6 | 2 | 2 | 3 | 13 |
| thought_fermentation.py | 0 | 0 | 0 | 0 | **0**（零 except——见 §5 发现） |
| diffusion_engine.py | 1→**0** | 2 | 5→**6** | 5 | 13 |
| self_graph.py | 2 | 0 | 2 | 1 | 5 |
| expression_feedback.py | 3 | 0 | 2 | 0 | 5 |
| action_system.py | 10 | 2 | 21 | 10 | 43 |
| continuous_cognition.py | 49→**45** | 20 | 37→**41** | 28 | 134 |
| activities.py | 42 | 12 | 20 | 19 | 93 |
| projects.py | 14→**13** | 9 | 4→**5** | 8 | 35 |
| **合计** | **129→124** | 47 | **101→113** | 78 | **355** |

\* other = 有实质处理逻辑（重试/降级分支/结构化回执）的 except。

### 1.3 E1–E4 分类结论（第一批范围）

| 类 | 定义 | 第一批典型 | 处置 |
|---|---|---|---|
| **E1 正常控制流** | 可选模块缺位/实验屏蔽探测/数据缺失按设计 | cc:332 实验屏蔽探测、digestion 头部解析兜底、as:871 note_pressure | 保持，不加日志 |
| **E2 可恢复** | 单条解析失败/材料扫描失败/可选信号读取 | cc 信号通道 ×4、diffusion 活动上下文、exprfb 材料扫描、digestion 实体归一 | **fallback 保持 + debug 级留痕**（生产 INFO 下零噪声，诊断时可开） |
| **E3 关键功能** | digestion 批/发酵 tick/表达管线 | projects digest_beat 的 digestion 调用、cc 脉冲的 TF.tick | **本批重点修复**（§3.1） |
| **E4 系统完整性** | 持久化被拒/快照/图操作观察者 | kg.save 拒绝路径、graph_model 观察者回调、_note_evo | **本批重点修复**（§3.1） |

## 2. 本批实际修改的文件与代码位置

| # | 文件:位置 | 修改 |
|---|---|---|
| 1 | `app.py` `_write_graph_once` | 接 `kg.save()` 返回值：**拒绝路径（返回 False）→ `logger.error("[SAVE拒绝]")` + return False + 节流戳不刷新** |
| 2 | `projects.py` digest_beat | digestion.beat 裸 pass → `logger.warning("[Digestion] 晨报消化批失败", exc_info=True)`（不拦晨报语义保持） |
| 3 | `FAS-Cognitive/continuous_cognition.py` 脉冲 TF.tick 段 | **意图级 try/except 隔离**：异常 → `logger.exception("[TF] 发酵 tick 异常（意图 %s，累计失败 %d 次）")` + `_tf_fail_count` 累计 + 本意图本拍跳过 |
| 4 | `FAS-Cognitive/continuous_cognition.py` `__init__` | 新增 `_tf_fail_count = 0`（诊断面计数器） |
| 5 | `FAS-Cognitive/continuous_cognition.py` ×4 | drive 参数通道/认知场快照/社交驱力直读/世界信号注入：裸 pass → `logger.debug` |
| 6 | `FAS-Cognitive/graph_model.py` ×8 | 观察者回调（node_added×2/node_removed/edge_removed×2/node_renamed）+ `_note_evo` 观测写入：裸 pass → `logger.debug` |
| 7 | `FAS-Cognitive/diffusion_engine.py` 活动上下文 | 裸 pass → `logger.debug` |
| 8 | `tests/test_exception_observability.py` | **新增**（14 断言） |

## 3. 修改前后的异常处理行为

### 3.1 修复的三处高价值缺陷（关键路径精读实锤）

| 缺陷 | 级 | 修复前行为 | 修复后行为 |
|---|---|---|---|
| **kg.save 拒绝被记成功** | E4 | save() 三重守卫的拒绝路径（load_failed/源文件损坏缩小平）返回 False **且不抛异常**；_write_graph_once 不接返回值 → 记 "[SAVE] 图谱保存完成" + 刷新 30s 节流戳 → **持久化被拒但系统认为已保存，直到下次重试前运行态与持久态不一致** | 拒绝 → ERROR 留痕 + return False + **节流戳不刷新**（30s 窗口内可重试） |
| **digestion 当日静默失效** | E3 | digest_beat 的 digestion 调用裸 pass；digest 状态已记 last_day=today → **当日不再重试，失败即失效一整天无任何痕迹**（发酵器 sort 案同型） | warning + 堆栈留痕；"不拦晨报"与 last_day 幂等语义保持 |
| **TF 异常炸整拍** | E3/E4 | TF 内部零 except（wheel 源码确认 0 处），cc 脉冲的 TF.tick 调用无保护 → TF 任一异常穿透整拍，**拍内后续阶段（DEFER 出口/表达候选/意图生命周期）静默丢失**；仅靠线程级 _loop 兜底（留痕但整拍报废） | 意图级隔离：本意图失败 ERROR+计数，同拍其它意图与后续阶段照常 |

### 3.2 保留的容错（有意容错清单）

- cc:332 实验屏蔽探测（experiment_mode 可选）
- digestion 头部解析/实体归一/别名查重（E1 数据缺失兜底）
- expression_feedback 配置合并/材料扫描/反馈事件记录（E1/E2）
- self_graph 情绪 observe/mark_active（E2 观察者）
- action_system 优先级读取/快照兜底/note_pressure（E2，已有 debug 的保持）
- activities recent_seeds 记档/兴趣水位/browse 预算上下文（E2）
- graph_model save() 内部 tmp 清理 OSError pass（E1：残留 tmp 不致命）
- 全部 **fallback 行为零改动**——T4a 验证默认值路径与原语义一致

## 4. 现在能够被观察到的异常

1. 图谱持久化被内部守卫拒绝（ERROR + 不误报成功）
2. 晨报消化批失败（WARNING + 堆栈）
3. 发酵 tick 异常（ERROR + 意图 id + 累计失败计数）
4. drive/激素参数通道断供、认知场快照失败、社交驱力直读失败、世界信号注入失败（DEBUG）
5. 图谱观察者回调失败、演化观测写入失败（DEBUG——观察者隔离语义不变）
6. 扩散活动上下文读取失败（DEBUG）

## 5. 源码级发现（不在修复清单，登记）

- **thought_fermentation.py 全模块 0 处 except**——模块自身无吞错问题，但其健壮性依赖调用方隔离（本批已在 cc 调用点补上）
- app.py:1214 启动早期 `kg.save(_runtime_backup)` 拒绝路径同样返回 False 不检查（有 except 包络但拒绝无异常）——备份路径，登记第二批
- activities.py:1021/1543、app.py:8783 的 `led.save()`（活动台账）失败语义未核——登记第二批
- expression_feedback:349 反馈事件节点落图失败 pass——E2 偏 E3，登记第二批

## 6. 测试用例与实际执行结果（tests/test_exception_observability.py，14/14 全绿）

| 组 | 断言 | 方式 | 结果 |
|---|---|---|---|
| T1 digestion | 3 | stub _DG.beat 抛异常 → digest_beat 不拦晨报正常返回 + WARNING 留痕 + last_day 幂等保持 | ✓ |
| T2 发酵隔离 | 3 | stub TF.tick 抛异常 → 4 拍轮转调用下 `_pulse` 不炸 + `_tf_fail_count` 累计 + ERROR 留痕 | ✓ |
| T3 持久化拒绝 | 4 | **ast 提取 app.py 的 _write_graph_once**（不 import app）exec 到 stub 全局 → save 返回 False → 函数 False + 节流戳不刷新；正常路径 True + 戳刷新 | ✓ |
| T4 可恢复 | 2 | host 注入坏 drive_evaluator → 默认快照 fallback 保持 + DEBUG 留痕（不升级 ERROR） | ✓ |
| T5 噪声 | 2 | TF 正常路径脉冲 → 零 ERROR（修复不产生正常路径噪声） | ✓ |

## 7. 日志噪声与重复记录检查

- **生产噪声**：新增的运行时留痕全部为 DEBUG 级（生产 logger 级别 INFO+ 时不输出）；ERROR/WARNING 只在真实异常路径出现，且频率受天然节流（digestion 每日一批、TF 每拍轮转 1/4 意图）
- **重复记录**：TF 异常单点捕获（意图级），无多层重复记；线程级 `_loop` 兜底只在 TF 隔离未覆盖的路径出现（双层防御非重复——隔离层记意图级、线程层记 tick 级，语义不同）
- 正常路径零 ERROR 由 T5b 断言锁定

## 8. 剩余未处理异常清单（登记，第二批候选）

1. app.py:1214 启动早期 save 拒绝路径检查（低）
2. activities led.save() ×2 / app.py:8783 台账持久化失败语义核（中）
3. expression_feedback:349 反馈事件落图失败（中低）
4. app.py 472 处宿主层 except 分类（量大，独立批次）
5. nlp_processor/ui_desktop 等宿主层（独立批次）
6. digestion ④ 测试失败（**并行会话领域**——digestion.py 当日正被隔壁修改，其测试落后于其自身变更，按"不覆盖其他会话修改"纪律不代修）

## 9. 生产部署建议

1. 本批与 P0-P5/M0 系列同窗部署（重启生效）；`_tf_fail_count` 上线后若持续增长即发酵链异常的强信号——建议纳入 status/观测面（一行读取，下一批可加）
2. `[SAVE拒绝]` ERROR 出现 = 持久化守卫拦截（load_failed/源文件损坏）——**立即人工介入**，此时运行态与持久态不一致，不可盲目重启（重启会用旧文件，反而是安全的；危险的是带病覆写——守卫已拦）
3. DEBUG 留痕的诊断用法：临时把 cc/graph_model/diffusion 的 logger 级别调 DEBUG，可看到全部降级路径（无需重启代码）
4. 后续批次建议顺序：② 台账持久化语义 → ③ expression_feedback:349 → ④ app.py 宿主层批量分类

## 10. 验证状态汇总

| 内容 | 状态 |
|---|---|
| 六文件补丁 + 14 断言测试 | **已修改+已测试（14/14）** |
| 全量回归 | **121/122**（唯一失败为已定性沙箱音频伪影；A/B/C 认知行为回归全过——digestion/TF/扩散/表达/活动生命周期 38 个既有断言无变化） |
| save() 拒绝路径的真实触发（磁盘满/损坏文件真机） | **未验证**（Mock 注入验证语义，真实故障注入按边界禁止） |
| 393 处的完整逐处分类 | 第一批 10 模块 355 处已逐处精读；宿主层按模式登记 |
