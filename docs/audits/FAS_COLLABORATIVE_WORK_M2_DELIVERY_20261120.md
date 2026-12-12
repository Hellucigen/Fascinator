# FAS_COLLABORATIVE_WORK_M2_DELIVERY_20261120.md
## Experience-Informed Proposals（R-协作 M2）

**日期**：2026-11-20　**前置**：M0/M0.5/M1/Pilot 全部完成
**新增**：`tests/test_collab_experience_informed.py`（25 断言全绿）+ `collab_eval.py` 扩展（recall/merge 两函数 ~120 行）+ `taskloop_host.py` 两处一行级接入

---

## 1. 修改前的真实调用链（源码核对）

- `propose_goal`（taskloop_host.py:430）调用点：app.py:9471（外部提案队列）/ 9546（生活循环调研→归档）/ scripts/e2e_goal_loop.py。**Haru 自主提案全部经此单点**
- 用户祈使路径：`handle → _start_new_task`（taskloop_host.py:274）——expected 从未登记（M1 缺口）
- `collab_experience` 节点：只有写入（app.py:_tl_on_terminal + experience_fields），**检索机制为零**（grep 确认）——M1 F4 负对照结论复核成立
- expected 数据流：propose_goal 的 expected 参数 → idx[tid]["expected"] → 终态 `_tl_on_terminal` 读 index 评价。TaskLoop/台账不存 expected（单点真源纪律保持）

## 2. 接入位置选择

**两个入口各一行调用，检索逻辑单点**（`collab_eval.recall_collab_experience`）：
- `propose_goal`：expected 未传时自动 recall（Haru 自主提案）
- `_start_new_task`：agent 域起步时自动 recall（用户祈使，origin=user）
- 调用方显式传 expected 时不覆盖（显式优先，M1 F 场景兼容）
- 不在多个调用方重复实现检索 ✓；检索失败/无相关 → 原行为零改动 ✓

## 3. 检索机制与筛选规则

| 项 | 实现 |
|---|---|
| 相关性 | 目标文本与经验 goal/finding/understanding/why 的**中文 2-gram Jaccard**（可解释、零依赖、零向量库） |
| 阈值/上限 | min_relevance=0.10、limit=2 条、每条注入句 ≤120 字 finding（常量集中在函数签名，可解释） |
| 同主题去重 | goal 的 bigram 与目标交集非空视为同主题 → 只保留最新 created（旧经验被修正/覆盖后不再注入——G1） |
| 失败容错 | 整体 try/except → 空召回（I 场景）；created 时间戳字符串/浮点双格式容错 |

## 4. 认识论分级（verdict → 措辞）

| verdict | 注入措辞 | approach 注入 |
|---|---|---|
| success | "已完成（台账核验通过）…基于当时状态，本次需重新确认" | ✓ 优先检查历史发现 |
| partial | "仅部分完成…未完成部分仍然待办"（含 unmet） | ✓ |
| failed | "执行失败…不必然重演，建议先确认同类风险" | **✗**（不泛化为方案） |
| unverified | "未验证声明…仅为待验证线索，不作已确认事实" | **✗** |
| 过时 | 同主题只取最新 + 每条带"经验时点 YYYY-MM-DD"标注 | — |

Agent 声明不入 expected（experience_fields 的 finding 来自台账核验语义）；检索到不提升可信等级。

## 5. expected 注入前后差异（端到端实测）

正对照（propose_goal("为模块X补齐单元测试并检查覆盖")，**不传 expected**）：
- 注入前：expected 不存在
- 注入后：`{understanding: "本目标与历史工作「检查模块X的函数测试覆盖」相关——先确认历史结论是否仍然成立", limits: "历史协作经验：此前相关工作仅部分完成：模块X 有 2 个函数无单元测试——未完成部分仍然待办（经验时点 2026-11-19）", approach: "优先检查历史发现：模块X 有 2 个函数无单元测试", origin: "haru"}`
- **字段级变化记录**：`recalled_changes=[{field: limits, injected: …, source: Collab_m2_x1, verdict: partial}, {field: approach,…}, {field: understanding,…}]`——随 propose 返回体透出，可追溯对应经验

## 6. A-J 场景测试结果（25/25）

| 场景 | 结果 |
|---|---|
| A 相关命中+字段级注入 | ✓ ×5（命中/limits/approach/时点标注） |
| B 无关不命中 | ✓ |
| C 无历史零改动 | ✓ |
| D unverified=线索不作事实 | ✓ ×3（finding 不进 approach） |
| E failed 提醒不泛化 | ✓ ×2 |
| F partial 保留未完成 | ✓ |
| G 同主题取最新+时效标注 | ✓ ×2 |
| H 重复提案 dupe+无累积 | ✓ ×2 |
| I 检索失败不阻断 | ✓ ×2 |
| J 双来源 | ✓ ×2 |
| **E2E 正对照** | ✓ ×3（自动触发/finding 进 limits/recalled_changes 可追溯） |
| **E2E 负对照** | ✓（无关目标不注入模块X经验） |

## 7. 回归结果

collab_pilot 30/30、collab_work_m1 24/24、collab_bridge 31/31、agent_env 18/18、taskloop_loop 52/52、thought_lifecycle_sim 11/11、exception_observability 14/14——**全绿**（M2 接线后 pilot 全链复验通过）。

## 8. 生产隔离确认

- 测试全程 tmp index/ledger + 内存图；**零生产 data 读写**（grep 验证）
- `taskloop.enabled` 保持默认关；无 LLM 调用；无新依赖（recall 用 re/time 标准库）
- 修复过程中发现并补齐：**collab_eval.py 缺失整个 import 区**（M1 写入时遗漏 `logging/re/time`——recall 首跑即暴露，NameError 被容错吞掉后由诊断脚本捕获）

## 9. 能力边界（诚实声明）

1. 相关性为 2-gram 词面近似——"关键词相同≠语义相同"（任务书 §7 提醒成立）；阈值 0.10 偏保守（宁漏勿误注入）
2. 过时判断仅"同主题取最新+时点标注"——**无推翻/版本管理机制**（图中无相反证据结构，如实记录）
3. Agent 声明仍不可核验——unverified 经验的注入只作线索
4. 端到端的 expected 注入经 propose_goal 单点；TaskLoop 台账/恢复协议零改动

## 10. 后续最小建议

1. M2.1：终态评价（collab_eval）把 verdict 变化（如 partial→success）写回**旧经验节点**（finding 更新）——让经验自身演进（现只新增不更新）
2. M2.2：expected 注入量/相关性阈值接入 config（当前为模块常量）
3. 真实 OpenHands 端到端（前置条件不变）

## 11. M2 验收回答

- **自动回忆**：✓ 已实现（propose_goal/_start_new_task 两入口自动触发，25 断言含端到端）
- **改变事前判断**：✓ 字段级可观察（limits/approach/understanding 三字段注入 + recalled_changes 可追溯；F 场景"limits 携带第一次发现"由被测代码真实执行产生，非预写）
- **可追溯证据**：✓（recalled_changes 带经验 node_id/verdict；experience 节点 epistemic 三分）
- **不确定性与时效保留**：✓（verdict 分级措辞 + 经验时点标注 + unverified 线索化）
- **污染防护**：✓（无关不命中 B/负对照 E2E-、同主题取最新 G1、无累积 H2、失败不泛化 E2）
