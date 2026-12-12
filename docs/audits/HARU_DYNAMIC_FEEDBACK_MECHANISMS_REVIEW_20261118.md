# HARU_DYNAMIC_FEEDBACK_MECHANISMS_REVIEW_20261118.md
## 动态改造机制审查：运行中取得反馈并影响 FAS 运行的全部模块

**日期**：2026-11-18　**性质**：只读审查（源码级写回点盘点），零修改零启动
**核心问题**：哪些反馈闭环是"安全学习"，哪些具备"自修改"风险？

---

## 一、总图：反馈→影响的全部通道（按层级）

```
运行反馈（用户反应/游戏结果/共激活/时间）
   │
   ├─【A 图谱内学习层】——写节点/边/属性，全部可逆、有界
   ├─【B 状态层】——进程+持久状态文件，控制调度行为
   ├─【C 调制层】——需求/激素/张力，clamp 有界
   ├─【D 配置层】——PUT /api/config 热改运行参数 ⚠ 风险集中地
   └─【E 进程门状态】——重启清零
```

## 二、A 图谱内学习层（安全学习——全保留）

| 机制 | 反馈来源 | 写什么 | 影响什么 | 可逆性 |
|---|---|---|---|---|
| Hebbian response_edges | 共激活 | 边 weight（0.7-2.0 实测） | 扩散强度/关联 | 衰减自然回退 ✓ |
| reward RPE → 偏好边 | 游戏胜负/任务结果 | 喜欢/回避边 weight 微调 | 活动欲望读数 | 边衰减回退 ✓ |
| epistemic conf | 多源证据/冲突 | 节点 confidence ±0.03-0.05 | reasoning 判定 | 反证可再修 ✓ |
| viewpoint_ts/观点发展 | 阅读消化 | CI 戳 | duplicate 豁免（M1） | 随 CI 生命周期 ✓ |
| thought_fermentation | 图谱邻域 delta | ferm 状态机+hold 续命 | 念头存续/衰减半衰期 | hold 过期自然出局 ✓ |
| self_model beliefs/preferences | 对话/经历 | belief/preference 节点+反证 | 自我认知 | remove_belief/remove ✓ |
| expression_feedback | 用户回应共激活 | **只派生 social 标签，不回写权重**（纯观察设计） | 社交显著性 | 只增节点 ✓ |
| digestion/别名/发酵 | 阅读经历 | 消化 CI+digested_ts | 供给（本轮） | 幂等标记 ✓ |

**判定：这一层是"经验学习"，全部落在图内/可逆/有界——健康，全保留。**

## 三、B 状态层（调度行为自调整——低风险，需留意静默吞错）

| 状态 | 反馈来源 | 影响什么 | 护栏 |
|---|---|---|---|
| novelty_discount | 逛到旧货 | browse 欲望 | 地板 0.25 + 授权在场回升通道 ✓ |
| unwanted_streak/launch_fails | 玩了没意思/启动失败 | sts2 收桌/指数退避 | 双拍确认+指数冷却 ✓ |
| ferment（TF）hold_until | 认知增量 | 念头续命 | hold 过期自然出局 ✓ |
| veto_fp/eval_shortcut | 审计弃权 | 同材料 30min 不重烧 | last_change_ts 解除 ✓ |
| P1 命题账/ told | 表达历史 | 命题级判重 | 组合配方可区分 ✓ |

⚠ **本轮教训（已修）**：这类状态模块的异常曾被**静默吞错**（发酵器 sort 的 `n.get()` 每次运行零产出）——纪律：**状态层任何 except 至少 log.error 留痕**。

## 四、C 调制层（clamp 有界——安全）

需求/激素（cortisol/serotonin/dopamine/oxytocin）→ 派生 level=clamp(baseline+receptor)；modulator 事件幅度有界（±0.15/0.25 显著性调制）；drive 张力 → `_drive_scale` 只乘不改阈值——**全部乘性/有界，无失控路径**。

## 五、D 配置层（⚠ 风险集中地——写面清单）

| 端点 | 能力 | 守卫现状 | 风险 |
|---|---|---|---|
| PUT /api/config | **热改一切配置键**并落盘 overlay | config_store 类型安全；绑定 127.0.0.1 | **本机任意进程可改**：autonomy level、`allow_api_execution_write`（写动作代码开关，默认 False）、`skill_plugins_enabled`（技能插件，默认关）、companion_charon_enabled |
| /api/buffer/clear、/api/chat/log/clear | 一键清记忆/对话账 | 无确认 | 中低（误触/误用即丢上下文） |
| /api/cognition/call | 白名单调用认知组件 | **白名单只读为主**（state/poll/summary/gaps/clock）+ goal_planner.attach（唯一写=挂目标） | 低 |
| /api/self/preference·emotion·goal | POST 写自我模型 | 有（前端/Charon 入口） | 低（人工语义） |

**关键边界确认（全部为设计事实）**：
- **她自己（LLM 输出）没有 HTTP 自调通道**——她的"行动"走 action_system 白名单，`allow_api_execution_write` 默认 False（写动作代码需人工 PUT 打开）
- **personality_seed 只读**（designer seed，无运行时写人格路径）；prompt 模板静态无运行时改写
- 插件系统默认关；服务绑定 127.0.0.1（LAN 不可达）
- **没有发现任何"运行中改写自己代码/自己的 prompt/自己的人格"的路径**——动态改造全部收敛在"图内学习+状态+调制参数"

## 六、风险分级与建议

| # | 风险 | 级别 | 建议 |
|---|---|---|---|
| 1 | PUT /api/config 无鉴权（本机进程可热改 autonomy/执行写开关） | 中 | 敏感键子集（autonomy/execution_write/skill_plugins）加 token 或人工确认；普通键（表达参数）放开 |
| 2 | /api/chat/log/clear、/api/buffer/clear 无确认一键清账 | 中低 | 加确认参数或归档后清 |
| 3 | 状态层静默吞错（发酵器 sort 案） | 中低 | 已修一处；全仓 except-pass 审一遍留痕 |
| 4 | M1 类"豁免收紧误伤"（反馈豁免的收紧用资格级判定） | 低（已回退） | 教训：豁免调整用内容级判定 |
| 5 | C-1 类无差别衰减的复辟风险 | 低 | 已撤销并有测试锁 |

## 七、结论

**FAS 的动态改造机制整体处于安全带内**：所有"获得反馈→改变行为"的闭环都落在图谱学习（可逆）、状态调度（有界）、调制参数（clamp）三层——**没有任何运行中修改代码、prompt 或人格的路径**。真正需要管理的只有一层：**PUT /api/config 的配置写面**（它是唯一能越过"学习"直接改变运行策略的入口）。建议下一轮只做一件事：给 D 层敏感键加鉴权子集——其余机制保留原样。

**审查完成。零源码修改、零启动、零写入。**
