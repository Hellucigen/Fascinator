# FAS_PROJECT_AUTONOMOUS_FOLLOWING_REPORT.md
## 持续项目关注与自主表达——端到端能力交付报告

**日期**：2026-11-11　**生产状态**：FAS/Charon 停止未启动、SnowLuma 未触碰、零生产写入、零 commit
**测试**：tests/test_projects_sources.py **44/44 全过**（原 37 + 新增第 9 节端到端 7 项）

---

## 1. 原来完整链路在哪里断开（阶段一真读源码的结论）

先说**已经通的**（真读源码核实，非沿用旧报告）：`_note_experience` 已被并行增强——
体验节点 `graph_space="episodic"`（表达资格闸天然认可）、concept **双向语义边**（扩散可达）、
`source_refs`→节点 attrs.urls（证据锚）、medium 档进社交池但"说不说仍由全闸裁决"。
cc 侧资格（self_ref/episodic）、退避、审计链前几轮已修复。

**真实断点在 track 内部的三个"不"**：

| # | 断点 | 后果 |
|---|---|---|
| A | **不比较历史**：track_beat 深读后从不管项目已有证据，每条新闻写一条平级 low 体验 | 无法区分重复/补充/新变化；同义报道无限堆节点 |
| B | **不抑制重复**：track_record 只挡同 title[:20]，换标题同内容的重复报道畅通 | 重复深读耗预算 + 节点/激活膨胀（任务书 §三点名的"重复信息造成激活膨胀"） |
| C | **证据 URL 缺失**：track_beat 写体验不传 source_refs（digest 传了） | track 类表达引用时审计 E 条目无出处锚 |
| D | **重要性无依据分级**：体验固定 low | 长期项目的实质新进展与随手过手同权重 |
| E | **兴趣无联动**：跟进完成不给项目任何兴趣信号 | "持续关注"对认知场零反馈——信息进不了后续行为 |

## 2. 这次真正增加了哪些能力

1. **进展理解**（`_classify_progress`，确定性零 LLM）：新深读正文与项目历史证据
   （state 已记录条目 + KG 内本项目 track 体验节点）做 2-gram 重叠比对 →
   `repeat`（≥0.6 同义重复）/ `extension`（0.25-0.6 补充）/ `new`（<0.25 新变化）。
   **矛盾检测需要语义能力，保守不做、不伪造**（任务边界明示）。
2. **重复抑制双闸**：登记口（标题级重叠 ≥0.6 不入队，省深读预算）+ 消化口
   （正文级 repeat 不写体验/不建节点/不抬兴趣，只记 `repeat_count`）——
   "重复报道无限增加激活"的两个入口都关死。
3. **重要性分级**（区分信息重要性与表达紧迫性）：`new` 且距上次进展 >24h（或首次）
   → value=medium（长期关注的实质新料，认知权重上调；medium 只进社交池"偶发
   一提"，发言与否仍由资格/去重/限速/审计全闸裁决）；其余 low。
4. **证据闭环补全**：track 体验写入带 `source_refs=[原文URL]` → 节点 attrs.urls →
   表达引用时审计 E 条目可验证出处。
5. **兴趣联动**：深读完成即 `note_interest(项目, "searched")`——跟进=一次探索行动
   （只抬下限至 0.5，**不通胀**，与 sated 衰减共存）→ 认知场持续反馈。
6. **全链路验证打通**（见 §4）：体验节点 episodic 空间被表达资格闸认作证据。

## 3. 改动的模块与文件

| 文件 | 改动 |
|---|---|
| `projects.py` | 新增 `_frags/_frag_overlap/_project_history/_classify_progress`；track_beat 深读完成分支重写（分类/分级/source_refs/note_interest）；track_record 加标题级重复闸；新增常量 3 个；清理 1 处 unused import |
| `tests/test_projects_sources.py` | 新增第 9 节跨周期端到端模拟 7 断言；`_REAL_NOTE` 真函数引用保存；note_interest patch 恢复（反向审查补） |

**未改动**：continuous_cognition.py、expression_audit.py、app.py、activities.py、
Charon、生产 state/图谱/overlay——断点全部在 track 内部，核心链路经真读确认已通，
无需越界。

## 4. 完整模拟中系统的实际表现（第 9 节，全部 PASS）

同一项目（杀戮尖塔，经 STS2 关系桥归属）跨 4 个周期：

| 周期 | 输入 | 系统行为（实测断言） |
|---|---|---|
| 1 首报 | "STS2 补丁 0.116 发布"（词面不含锚点） | 层3 桥归属 ✓ 深读 → class=new、**value=medium**、体验带 `source_refs=["https://s/v116"]`、note_interest(searched) 被调 |
| 2 同义重复 | 换标题同内容 | **登记口止住**（不入队、不耗深读预算）、repeat_count=1、体验数不变 |
| 3 补充 | "官方回应沙漏强度争议"（部分重叠） | class=extension、**value=low**（普通更新不抬权重） |
| 4 长期后新变化 | 拨 last_progress_ts 回 25h 前 + 全新正文 | class=new、**value=medium**（认知权重上调） |
| 链路级 | 真实 `_note_experience` 产出节点 | graph_space=episodic + attrs.urls 带出处；`_basis_evidence([节点])` → **episodic=True**（表达资格闸认作证据——"信息→认知→表达候选"链路级打通） |

多项目隔离（7/8 节）、重启续跑（7e 经 state 文件）、TTL/GC（7i）、失败静默出局
（7f）、预算闸（7e/9 预算耗尽路径）、autonomy off 必炸桩（7k）——全部无回归。

## 5. 测试通过/失败情况

**44/44 全过，零失败**。测试文件为直跑式（`python tests/...py`），另经 pyflakes 清洁
（本轮清掉 1 处 unused import）、py_compile 全过。测试过程中修过两处**测试自身**的
问题（fake 捕获的是被 patch 后的函数 → 保存真函数引用；CRLF 行尾导致 anchor 匹配
失败 → 改行级定位），均为测试基建问题，非实现缺陷。

## 6. 尚未解决的重要风险（不夸大）

1. **进展分类是词面重叠**（2-gram）——同义改写度高的重复报道（重叠<0.6）会漏判为
   extension；真正的语义矛盾检测不做。这是保守选择，不是完整理解。
2. **value=medium 的判据是时间间隔+新颖性**，不是真实的"重要性"——语义级重要性
   判断需要 LLM，本轮刻意不上。medium 只影响认知权重（社交池偶发一提），不产生
   强制表达，最坏情况=她偶尔多提一句。
3. **生产尚未验证**：repeat 抑制率、medium 频率、searched 联动对表达频率的实际影响，
   全部需要自然流量观察（离线模拟只能证明机制正确，不能证明分布合理）。
4. 层 3 归属在当前生产图增益=0（上一轮红队结论），随图生长兑现——继续观察。

## 7. 是否具备进入下一次部署的条件

**具备**。依据：①44/44 回归全过、pyflakes 清洁；②改动封闭在 track 内部，state
新增键（repeat_count/last_progress_ts/class/overlap）全部向后兼容（旧 state 缺键
按安全默认值走，7e/7i 用旧形状 state 验证过）；③不触碰 cc/审计/调度，原有扩散、
限速、审计机制零改动；④回滚 = 删 track_beat 的分类调用（或 overlay 关
`activity_track`），主跟进功能不受影响。

**证据分级**：已实现+离线测试通过 = 本报告全部断言；生产验证 = 待重启后自然流量
（建议观察窗关注 repeat_count 与 medium 频率分布）；理论能力 = 矛盾检测、语义级
重要性（明确未做）。

**完成。未启动任何服务、零生产写入、零 commit。停止，等待指令。**
