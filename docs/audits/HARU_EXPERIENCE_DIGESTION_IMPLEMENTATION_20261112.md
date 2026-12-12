# HARU_EXPERIENCE_DIGESTION_IMPLEMENTATION_20261112.md
## 经历发酵器与新认知形成机制 · 实施报告

**日期**：2026-11-13　**性质**：最大交付实施（审计 P0 项落地），零真实 LLM、零生产图写入（测试全隔离）、部署至生产 FAS

---

## 一、核心交付：经历发酵器（digestion.py，新模块 ~200 行）

**机制**（确定性，零 LLM——观点的成文交给她的表达生成层，审计层保证推论纪律）：
1. **扫描**：24h 内 high/medium 价值、未消化的 Activity 体验节点（digest/深读真实正文——标题/摘要级不冒充）
2. **增量分类**（`classify_increment`，三类确定性判定）：
   - **question**：材料踩在图谱"未知标记"上（她真的不知道的东西→疑问念头）
   - **link**：材料把两个此前**无边关联**的语义概念放到一起（联系发现）
   - **observe/none**：单概念沉淀/无增量 → 标记跳过（不成话）
3. **发酵 CI**：READY 的 communication intention，`extra_attrs` 带完整来源链（`source_act` 材料 id / `source_urls` / `digestion_type` / `epistemic: "inference"` / `increment_note`）+ **TF.ensure 发酵账**（thought_fermentation 状态机接管后续发展/保护/衰减）
4. **防洗白**：epistemic=inference 注入生成 prompt 推论纪律（"推论必须用'我推测/我感觉/可能'框定，只把材料里明确写着的当事实"）——推论句无据会被审计判 factual 逼成 inner 观点，**结构上不可能冒充原文事实**

## 二、M1 修复（近窗对延伸的误杀）

`_is_duplicate_recent` 近窗段新增豁免：**basis 含从未分享的材料节点 → 跳过同族近窗**（新发现 30min 内可说）。防滥用边界：换配方伪造由 all_told 材料身份段把守；P1 命题级、材料身份判重、机械复读拦截**全部原样保留**。另：**M1 的观点发展豁免（viewpoint_ts）已由并行会话先行实现**（近窗 `_vp > _max_shared` 放行），本轮补的是"首次表达的新料延伸"这半个缺口。

## 三、调度接入（零新框架，零 SPECS 变动）

| 接入点 | 时机 |
|---|---|
| `projects.digest_beat` 尾部 | 晨报正文刚入图 → **立即消化**（失败不拦晨报） |
| `cc.tick_once` 兜底 | 每 10 分钟扫漏网（browse 深读等路径） |

并行会话协调：ACTIVITY_SPECS 权威块未动（B 已加 track/intake，单定义保持 ✓）；thought_fermentation/third-party 代码未触碰。

## 四、测试（全部隔离，零 LLM 零网络）

| 套件 | 结果 | 覆盖任务书场景 |
|---|---|---|
| **test_digestion.py**（新） | **13/13** | ①②③④⑥⑦⑧⑨⑩⑪⑫⑬⑭ 全覆盖（问题型/联系型/幂等/独立增量/推论纪律注入/READY 池/TF 账/无界受控/M1 豁免） |
| test_full_audit_scenarios | 6/6 | 场景 1/2/4/5 |
| test_metarumination_hotgap / selfcitation / lifecycle / c1 / rewrite | 8/8、8/8、20/20、5/5、3/3 | 防回归 |
| test_projects_sources | **44/44** | 并行会话改动兼容确认 |
| pipeline / defer / suppress | 24、6/6、12/12 | 全绿 |
| pyflakes | 0 undefined | （修正了一处 `kg` 未定义真 bug）|

## 五、状态分级（严格区分）

- **已实现+已测试（隔离）**：发酵器全部、M1 豁免、epistemic 注入、双接入点
- **已部署**：FAS 重启加载新代码（graph 200），三件套在线（SnowLuma QQ 实例需 WebUI 点启）
- **尚未生产验证**：发酵 CI 的真实生成与表达（需自然流量：下次晨报/browse 深读后观察 `[Digestion]` 日志与她的主动表达内容）；epistemic 注入对真实生成质量的改善程度

## 六、诚实记录

- 测试三轮自我纠错（断言对象/观测管道接错实例/chat_log 缺失致 ledger 空）——全是测试侧错误，源码零放宽
- M1 的"观点发展豁免"部分由并行会话先行实现——本轮只补"首次表达新料延伸"缺口，未重复造轮子
- 消化 CI 出生即 READY（可表达）——**不强制表达**：v2 的时机/判重/限速闸决定何时说， fermentation 状态机决定它如何发展
