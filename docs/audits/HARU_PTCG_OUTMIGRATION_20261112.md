# HARU_PTCG_OUTMIGRATION_20261112.md
## PTCG 出库 C1（并发安全版：只读导出+延迟删除）

**日期**：2026-11-12　**并发契约**：与任务 B（节点原子化拆分）并行——本任务全程对 runtime_graph.json **零写入**；C2 收尾脚本已就绪但**未执行**（B 未完成）。

---

## 1. C1 导出统计

| 项 | 值 |
|---|---|
| 导出文件 | `data/ptcg_store.json`（4.2MB，节点+边完整 extra_attrs/weight/relation/category） |
| PTCG 节点 | **3,246**（招式 1755 / 卡 1431 / 类型 19 / 标签 14 / 策略 12 / 角色 10） |
| 双端 PTCG 内部边 | **12,796**（占当前图 33,976 边的 38%） |
| 导出时图 digest | `65bc17e8…`（18MB，11-12 00:43 版） |
| 删除清单 | `data/ptcg_deletion_manifest.json`（node_ids 全列、digest、执行前提注记） |

**注**：节点数与早期审计（8,100）不同——B 会话已把图压到 12,684 节点/33,976 边，PTCG 家族本身未被动（B 遵守分工：脚本明确"绝不触碰 时点_*/PTCG"）。

## 2. 读取路径改造清单（C1-4）

**结论：零改造**。全仓 grep（宽松+严格两轮）证实：除 B 的 graph_atomicity 脚本外，**没有任何代码消费图内 PTCG 节点**——卡知识的实际读取一直走 `sts2_sim/` 的 JSON（cards_enemies.json 等），图内 3,246 节点是纯死重（91% 死激活+FAISS 污染的主体）。before/after 说明：before=无消费点，after=卡知识走 `ptcg_store.py` 按需查询（策略/属性/枚举/抽卡），图谱不再承载卡库。

## 3. 新增交付物

| 文件 | 内容 |
|---|---|
| `ptcg_store.py`（新） | 查询接口：get_by_id/get_attr/search（id+text+name_en 三通道子串）/by_family/by_type_tag（类型节点反查成员）/random_card/stats；进程级懒加载单例；加载失败空库降级 |
| `scripts/apply_ptcg_removal.py`（新） | C2 收尾脚本（**未执行**）：三重硬校验（B 报告在场 / FAS 停止 / digest 一致）→ 备份 → 按精确 id 删节点+两端边 → 幂等（已在清单外自动跳）→ missing 报告不猜测 |
| `tests/test_ptcg_store.py`（新） | 11/11：清单-store 一致性、digest 与当前图一致（**B 未再动图，C2 可直接执行**）、抽 5 张真实卡属性完整、英文名搜索、类型反查（能量-草 335 成员）、策略可检索 |

## 4. 状态分级（严格区分）

- **已实现+已测试（C1 完成）**：导出、清单、store 接口、全部测试、C2 脚本（含拒跑演练——B 报告缺席时正确拒绝 ✓）
- **C2 待执行**：条件=B 的 `HARU_GRAPH_ATOMICITY_*.md` 出现在 docs/audits/ + FAS 停止；digest 已确认一致（B 完成后若图再变须回 C1 刷新清单——脚本自检会拒绝陈旧清单）
- **执行后自动收益**：图 -25%（3,246 节点）/ 边 -38%；FAISS refresh 既有机制自动清死向量（无需手写）

## 5. C2 执行记录（2026-11-12 01:06-01:10）

**第一次执行被脚本自己拒绝并暴露真问题**（这正是硬校验的价值）：
1. 首跑：B 报告在场 ✓、FAS 停止 ✓，但 **digest 不一致被拒**——B 完成时改写了图，陈旧清单正确拦截；
2. C1 重导出后执行：3,246/3,246 删除（备份 `runtime_graph_pre_ptcg_removal_20261112_005414.json`）；
3. **删除被回滚**——FAS-A（00:48 启动的旧进程）从未死透，其 15 秒节奏的自动保存把内存含 PTCG 版整体覆盖回去（[SAVE] 01:04:59/01:05:14 实锤）。且 C2 的进程校验是 fail-open（查询异常静默放行）——**两处修复**：①校验改 fail-closed（无法确认为 0 一律拒绝）②按正确顺序重做（停 A → 重导出 → C2 → 单实例启动）；
4. **最终成功**：3,246/3,246 删除（备份 `_010617`）→ 重启 → **图 9,459 节点、PTCG 残留 0**、**FAISS 向量 56,694→41,021**（refresh 既有机制自动重建，mtime 01:10）、node_added PTCG=0、store 测试 12/12。

**教训固化**：图级删除必须"确认唯一写者死亡 → 删 → 单写者重启"，任何 fail-open 的前置校验在多写者环境都是漏洞。

## 6. 边界遵守

C1 全程 runtime_graph.json 零写入（只读+md5）；未动 时点_*/expression_audit/browse_memory/knowledge_intake；projects.py 确认 ACTIVITY_SPECS 单定义（B 已加 track/intake，权威块唯一 ✓）；零 Git 操作、零 LLM、零网络。
