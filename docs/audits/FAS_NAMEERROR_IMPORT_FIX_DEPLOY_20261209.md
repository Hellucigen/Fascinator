# FAS · 调研产物进图 NameError 修复与部署（2026-12-09）

## 一、问题：为什么还是没动静

用户反馈"还是没动静"。三层排查结论：

| 层 | 现象 | 结论 |
|---|---|---|
| 进程 / 退场修复 | 生产正常，陈旧 ready 退场规则 0 次触发 | 上一轮修复已生效，非当前沉默原因 |
| 主动表达 | 21:50 起 15 次 `express_output` 全 `no_speak` | LLM 被调用，但材料里只有 7 条重复的"搞清楚元认知"+屏幕时间戳碎片，无具体新经历 |
| 被动回复 | 21:08 用户问"你这半天又在干嘛吗"，无回复 | LLM 两次生成"刚把『元认知』那个词给捋顺了"，与 18:15 投递逐字相同 → L2 复读检测丢弃 → `answered:false` |

## 二、根因（材料侧 bug）

`activities.py` 中 6 处写成：

```python
from living_loop import ActivityLedger        # 导入了 A
...
led = shared_activity_ledger(...)             # 却调用了 B → NameError
```

异常被 `except Exception` 吞成 `[Act] 调研产物进图失败（忽略）: NameError(...)`。后果链：

```
调研查到的资料进不了图 → 没有真实新经历 → 只剩"元认知"反复讲
→ 全部被复读闸拦下 → 完美静默
```

命中既有准则：**沉默优先从材料侧修，不放宽闸**。直接凶手是 `_harvest_research`（1690/1752）与 `_web_budget_left`（1898/1901，被 `_note_experience`:523 调用）。

## 三、修复

独立副本 `data/backups/nameerror_import_20261209/`，唯一改动：

```python
from living_loop import ActivityLedger, shared_activity_ledger
```

6 处统一补齐（529 行的 `ActivityLedger as _AL` 用途不同，未误改）。**未碰**模型 / Token / NO_SPEAK / 频率 / 冷却 / 认知证据闸 / 复读闸。

## 四、验证

### 定向测试（7/7）
- ① 生产版复现 `NameError`（日志捕获）
- ② 副本版无 NameError
- ③ 副本真实写出 `Activity_research_found_*` + 时点/标题/活动类型等属性节点
- ④ 生产版预算读取走异常回退（值=1）
- ⑤ 副本版读取真实账本（值=40）
- ⑥⑦ 源码形状：无裸导入残留、6 处已补

### 既有回归（副本 = 生产基线，无差异）
| 测试 | 结果 |
|---|---|
| test_activities | 16/17（A8a 音乐急停计时，生产基线同样失败，既有问题） |
| test_new_activities | 5/5 |
| test_sts2_activity | 45/45 |
| test_living_quality_gates | 23/23 |
| test_suppress_cooldown | 12/12 |
| test_citation_strip | 4/4 |

## 五、部署

- 生产哈希：`b4359de9 → 1faf2315`（与副本逐字节一致）
- 回滚备份：`data/backups/rollback_20261209_nameerror/`
- py_compile 通过；生产路径冒烟 6/6
- 旧 PID 17800 → 新 PID 32316（00:51:47 装配，94713 节点 / 196195 边）
- HTTP 200，5000 端口监听

## 六、观察点与如实说明

1. 重启后 `shared_activity_ledger` / 调研失败日志 **0 条**，NameError 已消失。
2. 但 12-09 仍有 8 次 `no_speak`。这是预期的：调研活动需要时间跑，新产物进图后才可能有新话题；`no_speak` 是 LLM 对当前材料的判断。本修复只保证"新经历能进图"，不保证马上有投递。
3. 用真实账本首轮跑 `_harvest_research` 写入 0 条，是 `seen` 表防重（已完成的活动不重复写），属正常机制，非 bug。
4. 21:08 那条未回复是复读闸正确拦截逐字重复，本修复不碰复读闸。
