# FAS / Haru · 批量修复交付报告（2026-12-08）

## 零、边界与状态

| 项 | 内容 |
|---|---|
| 用户指令 | 「全修吧」（对清单 §7 遗留项） |
| 本轮实际范围 | 前三项代码修复：G1 独立副本实现 + B1/B2；全局 12h 种子间隔解耦；材料侧候选 |
| **生产状态** | **未改生产源码、未改配置、未写生产图谱、未部署、未重启生产** |
| 工作区位置 | `data/backups/g1_independent_20261208/`（97 个 FAS-Cognitive 模块的独立副本） |
| 生产哈希（复核未变） | `continuous_cognition.py` = `1d16399a…`；`expression_feedback.py` = `4eb70757…`；`personality_seed.py` = `7178d5ec…` |
| 第四项 | 恢复生产 + 完整 4h 观察 + 真人双向验证 —— **未执行**，需单独授权 |

> 所有改动只在独立副本。部署是独立决策，未获明确指令前不动生产。

---

## 一、G1：主动表达持久事件（已完成，B1/B2 通过）

### 1.1 修改点（仅副本）

| 文件 | 函数 | 改动 |
|---|---|---|
| `expression_feedback.py` | 新增 `_write_expression_node(..., attach_edges)` | 把 `record_expression` 原有的「节点 + 三类边」内联块逐字段等价搬移；`topics_field=True` 在锁内回填 `ea["topics"]=in_graph[:8]` |
| `expression_feedback.py` | 新增 `create_expression_event(...)` | 主动表达窄写入：**只写节点、零边、activation=0、不 mark_active、不设 `_反馈注视`、不写 buffer**；按 `ci_id` 幂等（重试用同一 `expression_id`，只更新回执，不改 final_text/created_at） |
| `expression_feedback.py` | `record_expression` | 内部节点+边块替换为调用 `_write_expression_node(topics_field=True)`；#2 激活锚、#3 注视、#4 buffer **逐字段原样保留** |
| `continuous_cognition.py` | `note_delivery` | 在 `with kg._lock` 块外、拿到 `hit` 之后调用 `create_expression_event`；异常只 debug、不阻塞回执 |

### 1.2 关键发现（相对第三轮设计的修订）

**第三轮设计假设「activation=0 即扩散中立」是错的。** B1 实测：事件节点虽自身 activation=0，但 `Haru -[经历]-> 事件` 这条**双向** `episodic_relation` 会把能量吸进事件节点；事件节点属 `NON_EMITTING_TYPES`，能量进去后不外发，等于从场里漏掉——`Minecraft` 从 0.6 掉到 0.553，事件节点以 0.047 进入 top-k。

**修订**：G1 写**纯节点、零边**（溯源完全靠节点内字段 `ci_id / topic_key / basis_snapshot / delivery_receipt`）。加边是有行为后果的独立改动，延后到 G4 与状态分离一起做。

### 1.3 验证结果

| 测试 | 结果 |
|---|---|
| `test_g1_b1b2.py`：B2 回复路径字段级等价（正常 + 3 种失败注入） | 6/6 PASS |
| `test_g1_b1b2.py`：B1 扩散中立性 18 场景 A/B 逐拍比对 | 18/18 PASS |
| `test_g1_b1b2.py`：B1-extra（零激活/无注视/无 buffer/幂等） | 5/5 PASS |
| `test_g1_e2e.py`：回执 → 事件端到端（含重复回执、重试幂等） | 16/16 PASS |
| 连续三次复跑 B1/B2 | 29/29 ×3 稳定 |

---

## 二、全局 12h 种子间隔解耦（已完成，独立副本）

### 2.1 修改点

`continuous_cognition.py::_social_seed_candidates()`：

- **活动分支前移到全局间隔之前**：既有活动体验材料且 `social_activity_seed_gap_s`（6h）到期时，直接走 `_activity_seed_candidates(now)`；
- topic/interest 仍受 `social_seed_gap_s`（12h）约束；
- 活动存活种子仍阻止重复物化，活动独立 6h 节流保留；
- 活动写入**不覆盖** `_last_social_seed_ts`。

### 2.2 验证

`test_seed_gap_fix.py` 7/7 PASS：全局戳刚写仍能物化活动、存活种子不重复、6h 节流生效、topic 仍被 12h 拦、无活动材料不绕过。

---

## 三、材料侧四候选（② 完成，①③ 已由前序工作完成，④ 未实施）

| # | 候选 | 结论 | 证据 |
|---|---|---|---|
| ① | 认识论标注只标真争议节 | **已由 12-01 子图修复完成，无需再改** | `classify_header` 已识别 `subgraph`/`edges`/`haru_said`，连线节不再整节 unavailable |
| ② | 音色种子去「安静/不说话」例句 | **本次完成** | 副本 `personality_seed.py` 替换两条 exemplars：「这样安安静静的，也挺好的。」→「说慢一点也没关系，我听着呢。」；「就陪你待一会儿，不说话也行。」→「你先忙，我把刚看到的记下来。」；音色组数与例句数不变，`STANCE_SEEDS` 未动 |
| ③ | `_recent_spoken` 用户话单列 | **已由 12-02 M1 归属修复完成** | `_said_recent()` 传 `include_user=False`；主动 prompt 用 `said_recent=self._said_recent()`；用户话在对话段以 `用户说过：` 单列 |
| ④ | 提高 browse 抓取成功率 | **未实施** | `living_loop.read_page` 是单次 `urlopen`、无重试；近期日志无可用的失败样本分布。属网络层改动，需真实失败证据后单独评估，不猜着改 |

`test_material_candidates.py` 10/10 PASS（含 ①③ 回归锁定与 ④ 现状记录）。

---

## 四、全量回归（副本模块）

| 测试 | 结果 |
|---|---|
| M1 `test_social_expression_20261202` | 15/15 |
| M2.1 `test_social_m21_20261202` | 12/12 |
| M2.2 `test_social_m22_20261202` | 15/15 |
| M2.3 `test_social_m23_20261203` | 15/15 |
| M2.3.1 `test_social_m231_20261203` | 18/18 |
| 子图 `test_focus_subgraph_20261201` | 12/12 |
| **汇总** | **ALL PASS**（通过 `run_regression.py` 强制加载副本模块） |

---

## 五、剩余未知与阻塞

| 项 | 状态 |
|---|---|
| 三项改动**尚未进入生产** | 需要你明确批准部署（备份 → 哈希核对 → 部署 → 观察） |
| 第四项：恢复生产 + M2.3.1 完整 4h 观察 + 真人双向验证 | 未执行；此前你要求不部署/不重启/不启动长期观察，须重新授权 |
| ④ browse 抓取成功率 | 未实施；需真实网络失败样本 |
| 第三轮 G1 原设计的「节点+三类边」 | 已因 B1 实测改为零边；加边需与 G4 状态分离一起评估 |

---

## 六、下一步（等你批准）

1. **部署**：把副本的三个改动文件同步到生产工作区（先备份、核对哈希），不重启；或按你的节奏一并重启。
2. **恢复生产 + 观察**：若批准，重启后跑 M2.3.1 完整 4h 观察，并验证真人输入双向交流。
3. **④**：如要修，先采集 3–7 天 browse 失败原因分布，再定网络层改法。

**本轮未改生产、未部署、未重启。等待批准。**
