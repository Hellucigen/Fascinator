# HARU_GRAPH_ATOMICITY_20261111.md
## 图谱节点原子化拆分（审计+安全执行+验证）

**日期**：2026-11-12 00:4x　**手术窗口**：FAS 停机执行→重启验证 ✓

---

## 1. 审计全表（语义空间非原子候选 50）

| 处置 | 数量 | 代表 |
|---|---|---|
| keep_compound | 23 | 官方作品名冒号（塞尔达传说：王国之泪/黑神话：钟馗/明日方舟：终末地 ×含前缀变体）+ 系统命名（变化:/操作:/obs:）——**冒号是命名惯例，拆分=语义错误** |
| rename | 7 | 前缀污染：概念:愤怒→愤怒、概念:打击+/防御/易伤/好勇斗狠/武装+ |
| split | 12 | 事件式有主体（发布GTR视频→GTR—发布→视频；欧洲巨人小镇VLOG）+ 复合名（只狗：路边一条、二十国混战：速通复盘）+ 超长标题（卡皮巴拉×2 → 水豚）+ 属性复合（甲烷 CAS#） |
| insufficient | 8 | 无主体事件（新版本发布/发布会总结视频/音效/节奏）——fail-safe 保留原状 |

**apply 前自检拦下 4 例错误拆分**：泛词主体黑名单（发布会/音效/节奏/视频）+作品名白名单改包含匹配（《明日方舟：终末地》过场动画 变体）。apply 后二次自检回滚 2 例差产物（"未 模型"、"甲烷 CAS#"垃圾原子删除，原节点回滚 insufficient 标记）；"时间"查实为图内原有概念正确复用。

## 2. 拆分明细（机制）

- **rename**：graph_model.rename_node 安全序列（nodes 键迁移+out/in 索引重挂），alias 记原名，split_from=原名（幂等标记）
- **split**：原子概念新建（evidence 随迁+split_from 出处）→ 复合记录降级（atomic_alias+split_from）→ 可达边（记录→原子"涉及"）→ **涉及/相关类入边重挂到主原子**（remove_edge+_ensure_edge，weight 保留）→ 事件式补 动词关系边（GTR—发布→视频）
- **幂等**：split_from/atomic_review 双标记，二跑零变更（实测：终态审计仅剩 8 insufficient）

## 3. 前后对比

```
节点 12,687 → 12,697（原子新建+12，垃圾清理-2）
边   33,976 → 33,996（重挂/新增）
备份 data/backups/runtime_graph_20261112_004650.json（19,123 KB，可回滚）
终态审计：候选 8（全部 insufficient=正确保留）
```

## 4. 测试（test_graph_atomicity.py 12/12）

分类四类各就位 / rename 边守恒（in+out 不变端点迁移）/ alias+幂等标记 / 证据随迁 / 入边重挂 / **真实生产图副本端到端**（首轮生效处置 ≥5 + 二跑零变更）。调试中抓到并修复 3 个实现 bug（_extract_core_entity 自匹配、remove_edge 签名、load classmethod 丢返回值）+1 个 stub 契约问题（前轮）。

## 5. 环境确认

FAS 停机→手术→重启：graph 200 ✓、脉冲推进 ✓、单实例 ✓。Charon/SnowLuma 未动。零 Git 操作。时点_*/PTCG 零触碰。projects.py 权威块核验：单定义五项（digest/n2/wiki/track/intake）✓。

## 6. 遗留

- 8 个 insufficient 事件节点（新版本发布类）：信息不足保留，若未来语境补全主体可人工补拆
- PTCG 存量迁移（另一工包）与时间桶聚合继续挂账
