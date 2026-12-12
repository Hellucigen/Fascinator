# FAS_AUTONOMY_EXPANSION_20261110.md
## 持续项目跟进能力（track 闭环）交付报告

**日期**：2026-11-10/11　**范围**：projects.py + activities.py（仅集成调用）+ 测试
**生产状态**：FAS/Charon 停止（未启动、未部署），SnowLuma 运行中未触碰；全部验证离线完成

---

## 一、盘点结论：缺的不是能力，是"跨拍记忆"

现有系统已有发现（feed/digest）、深读（_api_deep_read）、持久化（KG + activities_state），
但晨报每跑一次都是**孤立摘要**：昨天读过的项目今天再来新闻，她只会再写一条平级体验，
没有"这是老项目的第 N 条进展"的概念，也没有"待深读"的存量消化机制。缺的是
**归属 → 记账 → 续跑** 这一段。本交付只补这一段，不新建子系统。

## 二、交付的闭环

```
digest（发现，每日）─── feed 全量 ──→ track_record 登记队列
        │                                │ 相关性判断：兴趣锚点匹配
        │                                │ （interest.level≥0.25 的 semantic 可见节点，
        │                                │   按激活排序取前 12——零标题特例表）
        │                                ▼
        │                     projects[锚点].items 去重入队
        │                     （digest 已深读的带正文=已记录；其余=待深读/待核实）
        ▼
track（跟进，有存量才上台，每拍≤2 条深读）
        │  待深读 → _api_deep_read → 已记录（excerpt=证据）
        │  失败×2 → 静默出局；无 url → 待核实（零网络）
        ▼
_note_experience（KG 持久）：一条 low 档体验，concept=项目归属
        └─ 经既有"有据表达→语义审查"链路自然可被引用/汇报，无强制发言
```

### 关键设计决定

1. **图谱=持久证据，state=运营队列**（§三.1 的职责切分）：归属到的条目在**深读完成、
   拿到正文时**才写 KG（`Activity_activity_track_*` 节点，concept 边连到项目节点）——
   没内容的登记不产生节点，杜绝孤立摘要堆积。待深读队列存 activities_state.json
   （既有文件、既有 `_save_state`），这是调度性状态（browse `recent_seeds` 同例），
   丢了可重建，不与图谱双写认知内容。
2. **相关性=复用兴趣系统**：`_interest_anchors` 从 `extra_attrs.interest.level` 取锚点
   （note_interest 既有机制标记的"她关心的事"），过滤引擎零件（is_cognitive_visible）。
   新项目想被跟进，先得在她的图谱里有位置——无 if-else 特例。
3. **防骚扰**：登记零输出；深读完成才写体验且 value=low（进联想场可引用、不推社交
   显著）；失败静默出局；无匹配→空结果，`track_available` 无待办直接不上台。
4. **防无界**：项目≤8、每项目条目≤5、条目 72h TTL，GC 在每次登记/跟进时收敛。

## 三、新旧模块集成方式

- `digest_beat`：feed 循环后调用 `track_record(ctx, state, feeds)`（try 包裹，失败不影响
  晨报本体）；digest 已深读的条目以 `excerpt`+`已记录` 登记，避免二次网络。
- 调度：`ACTIVITY_SPECS` 追加 `("track", track_available, _track_appeal, track_beat)`，
  经 activities.py 既有 `ACTIVITIES += _projects.ACTIVITY_SPECS` 注册——无调度器改动。
- 预算：深读走既有 `_budget_ok/_spend`（ActivityLedger 日预算），预算尽→待办保留下次续跑。
- **未改动**（按任务边界）：continuous_cognition.py、expression_audit.py、app.py、Charon。

## 四、测试（tests/test_projects_sources.py，共 30/30 全过，其中新增 12 项）

| # | 场景 | 断言 |
|---|---|---|
| 7-0 | 锚点提取 | 来自 interest 系统、引擎零件被滤 |
| 7a | 归属 | 命中锚点入队（待深读/待核实分型）、未命中不入队 |
| 7b | 重复事件 | 同标题零新增 |
| 7c | 新进展 | 同项目不同标题追加为第二事件 |
| 7d | digest 集成 | 深读条目登记为已记录、excerpt 带正文、免二次网络 |
| 7e/7e0 | 跟进推进+重启续跑 | 经 `_save_state` 落盘后 available/beat 续跑；深读→已记录+体验入图 |
| 7f1/7f2 | 网络失败 | 一次失败→待核实不写体验；两次→静默出局 |
| 7g | 缺来源 | 永不网络调用 |
| 7h/7h0 | 空结果 | 无待办不上台；beat 空手零体验写入 |
| 7i | 无界增长 | GC 后项目≤8、条目≤5 |
| 7k | **autonomy off** | `pc_autonomy=off` 下正常消化存量；can_launch/launch 被 monkeypatch 为必炸——全程未被调用 |

测试全离线：mock HTTP/deep-read、TMP state（`_STATE_PATH_OVERRIDE` 注入点）、假 KG，
零真实网络、零 LLM、零服务入口。

## 五、实际数据结构与持久化位置

```
data/activities_state.json
  └─ track.projects[锚点名]
       ├─ last_ts
       └─ items[]: {title, url, src, ts, tries, status(待深读|待核实|已记录), excerpt}
KG（经 _note_experience，仅深读完成后）
  └─ Activity_activity_track_<concept>_<ts> 节点（text=正文摘要，concept 边→项目节点）
```

## 六、自治开关与边界验证

- `pc_autonomy.level=off` 保持不动（本次零修改 overlay）。track **代码里零处引用
  pc_autonomy**（grep=0）：它不做设备控制，只做预算内网络读，与 browse/digest 同级——
  活动系统在 off 档本来就运行（今日生产日志实证），autonomy 只管 launch/click。
  7k 用"必炸桩"证明 off 下不会触发任何设备控制。
- 部署方式：与其它活动一致——随 FAS 重启自动注册；无需新配置键
  （`activity_track` 默认开，可用 overlay 一键关）。

## 七、能力边界（未实现，如实列出）

1. 项目生命周期只有隐式 TTL 衰老，没有显式"完结/搁置"的用户语义标记。
2. 归属是**词面匹配**（锚点名 ⊆ 标题）——"任天堂 Switch"式的同义改写不会命中，
   需要语义级匹配（那要 LLM 或 embedding，属后续选项，本轮刻意不上）。
3. 跟进体验 value 固定 low——"重要新进展值得 medium/主动汇报"的升级判据未做。
4. n2/wiki 未接入 tracker（生词本是天然项目，后续可把 notebook 收割也走 track_record）。

## 八、最终回答（任务书六问）

- **新增了什么**：`track` 活动 + digest 归属登记——一个把"刷到的新闻"变成"她的项目的进展"的闭环。
- **跨活动跨周期**：是。digest 每日发现登记，track 每拍消化存量，state 文件跨重启续跑（7e/7j 验证）。
- **复用图谱**：是。归属锚点=图谱兴趣节点，持久证据=图谱 Activity 节点，零平行数据库。
- **来源证据**：是。url/src/ts/excerpt 全存；未核实不写成事实（无 excerpt 的条目永远停在待核实）。
- **off 时是否完全执行**：设备控制零调用（7k 必炸桩证明）；网络读在预算闸内，与既有活动同级。
- **如何安全启用**：下次 FAS 重启即生效（注册已完成）；如需观察期，overlay 加
  `"activity_track": false` 即一键关闭；生产数据零预写，首次登记只会在重启后的真实 feed 发生。

**完成。未启动任何服务、未触碰生产数据、零 commit。等待指令。**
