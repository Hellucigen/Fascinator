# HARU_P531_INCIDENT_ROOT_CAUSE.md
## INC-20261107-CCSTALL 根因报告与最小修复

**日期**：2026-11-08 02:0x　**事故**：生产实例 17308 认知循环 11/07 20:22:45 起静默停摆（P5.30 发现，P5.31 preflight 确认）
**证据工具**：py-spy 0.4.2 线程转储（只读采样，未改变进程状态）+ 死锁复现回归

---

## 一、根因（已闭环，py-spy 双栈 + 死锁复现双重证明）

**AB-BA 锁序死锁**。停摆瞬间两线程互持互等（py-spy 转储原文栈）：

```
Thread 14748 "continuous-cognition"（cc）：
  _decay_intentions (cc:1236)          ← 在 with kg._lock 块内
  → get_all_drives → evaluate
  → cognitive_field.step (657)         ← 等 field._lock

Thread 25060 "living-loop"：
  beat (activities:2778) → _drive_scale → get_drive_state → evaluate
  → cognitive_field.step (683)         ← 持有 field._lock
  → bias 源 mood_projection (app.py:2676 接线)
  → get_in_edges (graph_model:763)     ← 等 kg._lock
```

- cc：**持 kg._lock**，等 `cognitive_field._lock`
- living-loop：**持 `cognitive_field._lock`**，等 `kg._lock`
- 经 bias 源 `mood_projection`（app.py:2676 `set_mood_source` 接线）把 `cognitive_field.step` 的锁内路径引回 `kg.get_in_edges`——锁序闭环

**死锁引入机理**：cc pulse 与 living-loop beat 的交叠是概率事件；图谱增长（pack 合并后 ≈1.5 万节点/4.1 万边）拉长了 `cognitive_field.step` 锁内耗时，20:22:45 那拍（`overdue:true`，已迟滞）首次撞上交叉点。死锁线程不抛异常 → 零日志（与全部观测吻合）。

## 二、最小修复（已实施工作区，随批准的重启部署）

**diff（FAS-Cognitive/continuous_cognition.py，`_decay_intentions`）**：把 social_drive 读数移到 `kg._lock` 之外（锁内只消费缓存值），并在函数头写明锁序纪律：**持 kg._lock 期间禁止进入 drive/field 层**。打断 AB-BA 闭环的 cc 侧一条边即全局解锁（living-loop 侧不需要改）。

影响范围：仅 `_decay_intentions` 一处（communication 念头充能的读数时机）；不碰决策算法/RPE/偏好模型/经验边结构。回滚 = 还原该函数两段（备份在 `backups/p529_pkg/continuous_cognition.py` 之后的当前版可再快照）。

**验证结果（tests/test_p531_lock_order.py，新建 3/3 ALL PASS）**：
1. **旧锁序 6 秒内复现死锁**（真实 CognitiveField+真实 kg+同构 bias 源；living 侧 step 数 0，2 秒零进展）——死锁机理复现
2. **修复后新锁序无死锁**（独立实例，living 侧 6 秒完成 **17,796 步**持续进展）
3. **源码级防回归断言**：`_decay_intentions` 锁内不得出现 `get_all_drives`
- 既有回归：p514b ALL PASS、express_pipeline 24/24、p528 11/11

## 三、恢复路径（更新 P5.31 preflight 结论）

- **恢复手段不变且更明确**：受控重启（预案 HARU_P531_RECOVERY_PREFLIGHT §三）——重启既恢复 cc，也**同时部署本死锁修复**（不修复直接重启 → 死锁是概率事件，随时可能复发；**建议本修复随重启一并生效**）
- 重启后核心信号：cc_pulse 恢复推进；若复发 → 事故升级（修复已覆盖已知的唯一互斥对，复发=存在第二对，继续 py-spy 取证）

## 四、STS2 生产链复核（§二）与真实运行预检（§三）

调用链五环节（activity evaluation → appeal → sts2_beat → play_session → _sts2_settle）此前已逐层走查（对话记录），本轮补三点终检：

| 项 | 状态 |
|---|---|
| 活动评估触发 | 依赖 cc pulse——**停摆中，重启后自动恢复**（欲望读数停在与 cc 同刻，证据一致） |
| appeal 数据源 | 真实生产图谱（偏好边/兴趣/念头水位——20:12 实测 base=1.59）✓ |
| ModTransport | 探测 `:8080/health` 无响应——**游戏未开，桥不在**（预期；不启动游戏，符合边界） |
| 屏幕动作协议 | 13 种屏幕全有分支；MODAL 只 dismiss、abandon/confirm 不自动碰；BUNDLE 两形态实测定格 ✓ |
| 图扩散参与决策 | decide_graph/decide_choice 全图清零→情势播种→价值源→Outcome 汇点，排序=扩散涌现 ✓ |
| 经验边进下一次决策 | 经验通道增益（48 局消融定标）+ 购物经验通道 ✓；hypothesis_leg 式防自强化（kind=response only）✓ |
| 退出路径结算 | 全部退出（胜/败/预算/断连/两类让渡/弃权）过唯一写点 ✓ |
| 幂等 | 局面+结果幂等键（floor8 中途停已结算过不再计）✓ |
| 让渡机制 | Steam 探针每两步 + 三步无动作屏变检测，save_and_quit 语义 ✓ |
| 日志追踪 | 每步屏幕/楼层/动作计数有日志；**无逐动作决策日志**（图扩散排序/选牌理由在 trace 变量，未落盘）——真实对局验证时建议临时开 log 参数（play_session 有 log 钩子，无需改码） |

**证据分级**：源码存在 ✓｜测试通过 ✓（含幂等/让渡/协议）｜生产运行 ✓（历史对局+欲望读数）｜**真实行为验证**：本轮"重放/复现级"验证充分，真实对局的**决策质量**待 cc 恢复后由真实运行承载。

## 五、当前能否进入真实对局验证

**还不能，差两个前置**：
1. cc 停摆未恢复——**批准受控重启（携带死锁修复）后即解决**
2. 游戏与 mod 桥未开——需要你开游戏+mod（或明确允许 STS2 自启试验，当前 pc_autonomy off）

两者就位后：欲望水位（base 1.59/appeal 0.88）足够她自行竞争到 STS2 活动；建议首局开 `play_session` 的 log 钩子做逐动作取证。

## 六、登记

- 死锁修复 diff 与测试已入工作区（未 commit、未部署）；`backups/p531_preflight/` 12 项快照在位
- 生产 17308 仍停摆中（未触碰）——**每次确认都在推迟恢复，建议尽快批准受控重启**
- py-spy 采样留痕：本次 dump 文本已录入本报告（栈原文在 §一）

**完成。停止，等待确认。**
