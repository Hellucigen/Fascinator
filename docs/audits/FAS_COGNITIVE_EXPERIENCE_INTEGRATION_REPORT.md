# FAS_COGNITIVE_EXPERIENCE_INTEGRATION_REPORT.md

**日期**：2026-11-11　**性质**：认知经验整合与自主表达端到端交付
**生产**：FAS/Charon 停止（零启动零部署），SnowLuma 零触碰，零 commit，零生产数据写入

---

## 1. 经验进入认知图谱的完整路径（本轮加固后）

```
活动执行（digest feed→深读）
  └→ projects.digest_beat
       ├→ URL 幂等闸（历史体验 urls 属性全图索引）——转载/重发不建节点、不叠加激活  【本轮新增】
       ├→ concept 锚定（图内已有高激活语义节点，命中比较去空格）                  【本轮修空格bug】
       └→ _note_experience(..., source_refs, text_limit=600)
            ├→ Node(episodic, act=1.3, text≤600, urls, trust=observed)
            ├→ 用户-[相关]->nid + 概念-[关联]->nid + nid-[基于]->概念            【上轮+本轮验证】
            └→ mark_active → 引擎活跃前沿
  └→ 同概念级联：新体验-[进展(归一化"关联")->最近旧体验（仅一条，防边膨胀）      【本轮新增】
  └→ track_record（并行分支）：state 队列登记归属/TTL，不写图——与 digest 无重复写入
```

## 2. 经验如何长期参与认知（E2E 实证，真 DiffusionEngine）

| 行为目标 | 图谱/引擎机制 | E2E 验证 |
|---|---|---|
| 经验长期可达 | concept 双向边 + 扩散 get_out/in_edges 双向收集（diffusion_engine:659-664） | ③ 概念激活→旧经验重新点亮 ✓ |
| 新进展联系旧经历 | [进展] 级联边（新→旧，仅最近一条） | ④⑤ 新节点激活 1 步传导至旧节点 ✓ |
| 激活不失控 | 引擎硬上限 5.0（E2E 实测 step 后 1.3→2.0 有界） | ② ✓（真实语义=传播升温，非虚构衰减曲线） |
| 重复不叠加 | URL 幂等（同事件转载跨天重发均不重建） | ⑥⑫ ✓ |
| 不一致新证据 | 保留独立节点（不做确定性不可判的合并） | ⑦ 三节点并存 ✓ |
| 沉默周期 | no_topics 盖 last_day，不空转不产节点 | ⑪ ✓ |
| 双项目隔离 | concept 边只连锚定概念 | ⑩ N2 与尖塔零交叉边 ✓ |
| 有据表达 | collect_items（混排后）正文+URL 进 E 清单 → 裁判 grounded/veto | ⑧⑨ 转述正文 pass / 编造细节 veto ✓ |

## 3. 本轮修改与行为变化

| 文件 | 修改 | 行为变化 |
|---|---|---|
| citation_ledger.py | ①**交错混排**：按 act/exp/obs/evt/user_report 类别轮转重排（组内保新近序），max_items=8 不变；②**排序崩溃修复**：体验条目排序键只用 ct（此前 (ct,Node) 元组在 ct 相同时 TypeError——同拍多条体验必崩，E2E 抓到的生产级隐患）；③ act 行 200 上限配合 URL 段 | **证据清单不再单一化**——行为行/屏幕行此前会整体挤掉体验与用户消息；现在 8 条里各类都有代表 |
| projects.py | ①URL 幂等闸；②同概念级联边；③concept 匹配去空格（"N2考试" vs "N2 考试"） | 转载不重复建节点；新进展联动旧经验；概念锚定不再因空格丢失 |
| tests/test_projects_sources.py | 修复并行分支的变量引用 bug（467 行 `_fake_note` 是早期 patch 的 lambda，应为 88 行保存的 `_REAL_NOTE`） | 9f/9g 恢复通过（44/44） |
| tests/test_e2e_experience_integration.py（新） | 12 断言跨周期端到端 | — |

**未重复实现（并行成果核对确认）**：C-1 分享饱撤销（护栏测试锁定）、C-3 suppress 冷却（cc:2211 同构 defer）、track_record 四层归属（锚点白名单关系边+枢纽守卫，与 digest 分工清晰）、P5.37/self_ref/P5.38/P5.31 全部复跑验证未回退。

## 4. 测试结果

| 套件 | 结果 |
|---|---|
| test_e2e_experience_integration（新，跨周期 12 断言） | **12/12** |
| test_experience_chain / test_projects_sources / test_core_repair | 13/13、44/44、11/11 |
| test_expression_audit / test_defer_backoff / test_self_ref_eligibility / test_reply_audit | 11/11、6/6、4/4、6/6 |
| pyflakes undefined | 0 |

## 5. 反向审查结论

- 混排对 `led_map` 语义无破坏（E 编号=kind 映射，审计不依赖顺序）✓
- URL 索引每拍全图扫一次（千级节点，毫秒级）✓；级联只连最近一条，无边膨胀 ✓
- 去空格匹配的短概念误连风险：图内 1 字概念被枢纽名单挡住大部分，登记不修
- **E2E 抓到并修复的生产级隐患**：collect_items 排序 TypeError（同拍多条体验必崩）——单点测试永远触发不了，跨周期模拟的价值实证

## 6. 未实现与生产验证风险

1. "与旧认知不一致"的语义判断需要 LLM——本轮按任务书保留独立证据不合并；若未来要"更新判断"，应走既有 research/假设通道而非 digest。
2. E 条目 8 槽在超活跃日（screen+steam+体验+对话全满）仍可能挤掉部分体验——混排保证代表性而非全保，观察后再调。
3. 级联边 relation"进展"经 schema 归一化为"关联"（原始谓词在边属性可审计）——语义检索按"关联"权重处理，如需专用传播规则需 schema 侧登记（超边界，未动）。
4. **仅生产实测可验**：真引擎 24h 连跑的遗忘曲线、真 LLM 裁判对 obs/exp 类证据的判定稳定性、QQ 真实流量下她引用经验的方式。

## 7. 部署判定

**值得进入下一次部署候选集**。验收标准达成方式：同一段真实经历在多个认知周期中持续可达（③⑤）、新进展自动联动旧经验（④⑤）、转载与沉默周期行为正确（⑥⑪⑫）、表达时有据可引有出处可查（⑧⑨）——她能说什么、为什么说，靠的是真实经验在统一图谱中的持续在场，而不是新增加的播报机制。

**完成。停止，不启动服务、不部署，等待指令。**
