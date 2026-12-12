# FAS_EXPERIENCE_TO_EXPRESSION_REPORT.md

**日期**：2026-11-11　**性质**：活动经验→主动表达链路修复（自主任务）
**生产**：FAS/Charon 停止（零启动），SnowLuma 运行中零触碰，零 commit，零生产数据写入

---

## 1. 链路图（修复前实际状态，全部源码实证）

```
活动执行（digest/n2/wiki/browse）
  └→ _note_experience(ctx,text,kind,value,concept)          [activities.py:1667]
       ├→ Node(Activity_*，episodic，activation 按 value 档)   ✓ 入图
       ├→ 用户-[相关]->nid 边（high/medium）                  ✓ 社交可达
       ├→ mark_active → 活跃前沿 → CI 形成 basis 可含它       ✓ 一次性素材
       ├→ concept 只存 attrs，**不建语义边**                  ✗ 断点C
       ├→ text 硬截 180（digest 560 字摘要被砍）              ✗ 断点B
       └→ URL 只落 md 文件，图里无锚                          ✗ 断点D
  └→ 表达生成：build_proactive_user + citation_ledger
       └→ collect_items(kg, life_lines, chat_rows)            [citation_ledger.py:98]
            只收 4 类：life_lines(标题级行)/eye_text/Steam_*/用户消息
            **Activity_* 体验节点完全不在收集范围**            ✗ 断点A（核心）
  └→ 审计：_led_text 为空 → 审计整段跳过（and _led_text 条件）
       → 19:02"折纸飞机标题挺正经——"只能说到标题，正文转述无据
```

## 2. 真实断点（源码证据）

| # | 断点 | 证据 | 后果 |
|---|---|---|---|
| A | **活动体验不进证据清单** | collect_items 只收 4 类（citation_ledger.py:98-143），无 Activity_* 分支 | 表达层引用不到自己刚做的活动的**内容**；正文转述必被判无据或整段审计跳过 |
| B | **text 硬截 180** | _note_experience `"text": text[:180]` | digest 正文摘要（560）只剩标题级 |
| C | **concept 无语义边** | _note_experience 只写 `attrs["concept"]`，无 Edge | 扩散从概念出发永远到不了体验节点 → 激活几拍熄灭 → 一次性素材 |
| D | **URL 不入图** | digest 的 links 只写 md | 无可验证出处引用 |
| E | **去重窗口 [-400:]** | projects.py digest `_seen` 拼接截尾 | 历史活动一多，早前标题滑出窗口 → 幂等弱化 |

## 3. 最小修复（全部复用现有机制，零新框架）

1. **citation_ledger.collect_items**：新增收集 24h 内 `value∈{high,medium}` 的 `activity_experience` 节点（≤3 条，text[:120]+URL[:64]）；kind=act（trust=observed，是她自己的经历记录，非伪装外部事实）。**build_ledger act 行 120→200**（URL 段此前被截掉，②b 实锤）。
2. **activities._note_experience**：新增可选参数 `source_refs=()`（URL→attrs.urls，≤3 条）与 `text_limit=180`（默认维持旧行为，既有调用方零变化）；**concept 语义边**：concept 节点存在且非身份枢纽时双向建边（concept-[关联]->nid + nid-[基于]->concept；词表外谓词按 schema 既有设计归一化为"关联"，原始谓词进边属性）。
3. **projects.digest_beat**：text_limit=600 + source_refs=links；concept 从 feed 标题命中图内**已存在的**高激活语义节点（不造新概念）；_seen 全量去重。

## 4. 新经验的证据结构

```
Node(Activity_activity_digest_<概念>_<ts>, episodic, act=1.3, weight=0.5)
  attrs: type=activity_experience | text(≤600, 正文摘要) | concept
         value=medium | source=activities | trust=observed
         urls=["https://store.steampowered.com/news/77"]   ← 新增
  边: 用户-[相关]->nid(0.5) + 概念-[关联]->nid(0.5) + nid-[基于]->概念(0.5)  ← 双向新增
      + 时点/时段边（既有）
E 条目（表达时可引用）: "- E3[我做过] 刚刚逛到…「杀戮尖塔2 补丁 0.113」：
   开发者日志：新遗物时之沙…（来源 https://…）"
```

## 5. 消费路径（修复后闭环）

活动深读 → 体验节点带正文+URL 入图 + concept 双向边 → 扩散从"杀戮尖塔"等概念**可反复点亮**经验 → CI 形成时 basis 可含它 → 表达生成时 collect_items 把正文+URL 编进 E 清单 → 她能转述**具体内容**并带出处 → 审计层对正文转述可判 grounded（在 E 清单内），对编造细节仍 veto → 无据内容防线不变（P5.36/P5.38 均未动）。

## 6. 测试

| 套件 | 结果 | 说明 |
|---|---|---|
| test_experience_chain.py（新，闭环 13 断言） | **13/13** | 写回/出处/concept 边/E 条目/扩散可达/幂等/枢纽不破/不造概念/封闭 id |
| test_projects_sources | 37/37 | 并行分支扩容后全过 |
| test_core_repair | 11/11 | **语义更新**：分享饱已被并行审查 C-1 撤销（会砍身份枢纽），护栏断言改为"表达不改写激活"防复发 |
| test_expression_audit / defer_backoff / self_ref / reply_audit | 11/11、6/6、4/4、6/6 | P5.36/P5.37/self_ref/P5.38 全部无回归 |
| pyflakes undefined / py_compile | 0 / OK | |

## 7. 并行冲突检查

- `projects.py` 含并行分支的 `track_record`（feed→跟进队列）——**未触碰**，我的三处修改（_seen 全量：162 区 / note 调用：260-282 区）独立叠加。
- `activities.py` 并行改动（C-1 撤销注释等）——我的修改仅 `_note_experience` 签名/attrs/边三块（1667-1730 区）。
- `continuous_cognition.py` 本任务零修改（494 行 diff 全为既有未提交改动）。

## 8. 未解决问题

1. E 清单条目上限 8（build_ledger max_items）——活动体验 + eye + steam + 用户消息竞争槽位，高峰期体验可能被挤掉；观察后再调。
2. concept 命中只扫 activation≥1.0 的 semantic 节点——低激活但相关的概念（如刚出生的 N2 考试）可能漏锚；保守取值，避免误连，登记。
3. v1 资格闸的 rich 判定（activities 体验不在 basis 时）与本链路无交互——不影响。

## 9. 端到端闭环判定

**已形成**：活动读取→深读正文→写图（正文/URL/concept 边）→扩散可达→CI 可含→E 清单可引用→审计有据可判。验收标准达成方式：**不强制她说话**——经验以真实价值（medium 档、真实正文、真实出处）进入她的认知，说不说仍由既有资格/score/去重/审计全链裁决；这次改变的是"她想说的时候，有真东西可说、有出处可引"。

**完成。停止，不启动生产，等待指令。**
