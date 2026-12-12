# HARU_CONFIDENCE_LEDGER_UNIFICATION_20261112.md
## 双置信账本统一（最大交付）

**日期**：2026-11-12　**性质**：源码统一 + 幂等迁移函数 + 回归（全离线，零 LLM/零生产写入）
**生产图迁移**：**无需执行**——实测现存 `extra_attrs["conf"]` 节点 = **0**（详见 §4）

---

## 1. 原独立置信度读写路径（全量审计结果）

| 路径 | 原字段 | 说明 |
|---|---|---|
| `knowledge_intake.govern_one` 合并投票 | `extra_attrs["conf"]` | **唯一第二账本**（基线 0.5 + 每独立来源 0.15，cap 0.85） |
| `knowledge_intake.govern_one` 新建 | 双写（confidence=0.5 + extra conf=0.5） | 出生证双写 |
| `_auto_consolidate`（app 漏斗） | 节点 `confidence` | 权威路径（0.75×w_scale 出生、+0.05 观察） |
| `bump_src_vote`（browse_memory） | 节点 `confidence` | 独立来源投票（+0.05） |
| `_upsert_entity` | 节点 `confidence`=0.4 | browse 对齐新建 |
| sediment/self_model/self_graph/graph_model | 节点 `confidence` | 权威路径/系统层 |

第二账本仅 knowledge_intake 一处；其余全部已是权威字段。

## 2. 权威字段与理由

**节点 `confidence`**（graph 核心字段）：L2 引用账本、证据链、表达资格、
自我模型全部读它——第二账本 `extra_attrs["conf"]` 只有一个写入方、零
读取方（纯写不读的死账）。保留原投票语义数值（基线 0.5/步长 0.15/
封顶 0.85），只统一字段。

## 3. 修改文件

| 文件 | 改动 |
|---|---|
| `knowledge_intake.py` | ①合并投票改写 `cn.confidence`（语义数值原样）②新建出生证去掉 extra conf 双写 ③新增 `migrate_conf_ledger(kg)` 幂等迁移 ④`intake_beat` 开头挂迁移 |
| `tests/test_knowledge_intake.py` | 三处断言从第二账本迁到权威字段（数值不变） |
| `tests/test_conf_unification.py`（新） | 7 断言：三形态迁移/冲突保守/幂等/治理批权威写入/触发挂点 |

## 4. 现存数据迁移

- **实测现存 `extra conf` 节点 = 0**（生产图全量扫描；夜间批修复前未在
  生产跑过带账数据）→ 零节点需要迁移、零冲突。
- `migrate_conf_ledger` 仍已实现并挂夜间批开头（幂等）：兜底备份/旧快
  照恢复场景。规则：仅旧账→权威接管；双账冲突→**保守取低**+原值记
  `conf_migrated_from` 追溯；无 conf 键零操作。

## 5. 兼容读取与绕过检查

- 旧字段兼容读取：仅迁移函数内的 `pop("conf")`（追溯语义），无任何
  业务路径再读它 ✓
- 绕过统一入口的写入：**零**——全仓 `"conf"]` 写入只剩迁移函数自身
  ✓（grep 实证）
- `thought_fermentation` 的 `snap["conf"]` 是**快照读权威字段后的字典
  键名**，非第二账本（勿混淆）

## 6. 测试

- test_conf_unification（新）**7/7**
- test_knowledge_intake 11/11（断言迁移后数值语义不变）
- 全套 15 套件回归全绿（治理/表达/发酵/时间桶/锁序 ≈214 断言）
- 编译全过、pyflakes 零未定义

## 7. 状态

- **已实现+已测试**：代码统一 + 迁移函数（幂等）。
- **生产图**：无需迁移（现存 0）；已部署运行的 FAS 在下次重启后加载
  统一代码——生产数据层面零变更、零风险。
- 部署窗口协调不变（B 完成、C2 可跑、A/发酵/E4 等待同一窗口）。
