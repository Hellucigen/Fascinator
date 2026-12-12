# HARU_COGNITIVE_TO_EXPRESSION_BRIDGE_P1_20261112.md
## 认知发展与自主表达闭环集成（P1 桥）

**日期**：2026-11-12/13　**性质**：链路追踪 + 最小桥接实现 + 十二场景闭环验证（全离线）
**边界**：未启动生产服务、未写生产记忆、零真实 LLM、零 Git。**未部署**（与 B/C2/A 同窗口协调）

---

## 1. 链路追踪结论（真实调用链，区分"存在"与"生效"）

| 环节 | 真实状态 |
|---|---|
| 思想产生→intention | ✓ CI 形成管线（form_threshold+枢纽过滤） |
| 发酵推进 | ✓ P0 已接（轮转 1/4，快照对照）——**但 EXPRESSED 被跳过**（本次修复） |
| formed/revised 产生 | ✓ 状态机（P0） |
| 影响表达候选 | **✗ P0 时未接**——`_active_cis` 只收 FORMING/READY，EXPRESSED 永久出局（桥接主目标） |
| v2 评估 | ✓ 含资格/抑制/判重 |
| `_express` | ✓ 全门链 |
| 送达回执→shared | ✓ `_stamp_shared` **仅由 note_delivery 回执调用**（结构上 S11 已满足） |
| shared 后重获资格 | **✗ 双重封锁**：status=EXPRESSED 出局 + 材料级 shared 戳判重（本次修复） |

**重大发现：并行会话已建半座桥**（11-11 表达重构）：`viewpoint_ts` 机制——
新 CI 与近 3h 已表达意图 basis 重叠≥0.5 → 标"已分享主题的新想法" →
`_is_duplicate_recent` 与 `_cg_allows`（P1）**双豁免**。本任务的桥接与其
完全互补：viewpoint_ts 管"新 CI 谈已分享主题"，本桥管"同一 CI 持续发展
后重入候选"。

## 2. 桥接实现（三处最小修改）

### ① EXPRESSED 参与发酵轮转（cc `_decay_intentions`）
状态过滤从跳过 (EXPRESSED, DISCARDED) 改为只跳 DISCARDED——送达不是认知
终点；发酵 tick 对 EXPRESSED 思想照常推进。EXPRESSED 同时跳过后续的
stale/衰减/丢弃（已表达=图上终态，只发酵不衰减）。

### ② reopen：真发展 → 重入候选池（TF.tick）
活跃发酵态（developing/formed/revised）+ 真发展（meaningful）+ status=
EXPRESSED → **status 回 READY** + `viewpoint_ts=now`（复用 11-11 豁免：
观点_ts 晚于全部材料分享戳 → P1/判重判为"同材料上的新结论"）+
`reopen_count` 记账。**防无限重表达**：重表达后材料分享戳=表达时刻 >
viewpoint_ts → 豁免自动失效，需下一次真发展才能再 reopen——每次重表达
都必须有真实认知变化垫底。

### ③ faded 退出候选池（v2 过滤）
faded（发酵估值出局）的意图在 v2 候选循环跳过——知识与历史保留，日后
邻域真发展时发酵层推离 faded 自然回归。

## 3. 十二场景闭环验证（19 断言全过，真实链驱动）

| 场景 | 结果 | 关键断言 |
|---|---|---|
| S1 新思想形成进候选 | ✓ | READY + 在 `_expression_candidates` |
| S2 无表达机会保留 | ✓ | stale ×4=7200 未超 + hold 托底 |
| S3 已分享→新关联→重评估 | ✓ | shared→reopen→v2 再获判定（全真实链） |
| S4 修正→新候选 | ✓ | revised+reopen（经真实 _express 门链） |
| S5 旧命题不阻修正 | ✓ | viewpoint_ts>分享戳 → P1 放行 |
| S6 无变化不重复表达 | ✓ | 不 reopen、零伪增量、status 保持 expressed |
| S7 两观点不合并 | ✓ | 两 CI 发酵账独立 |
| S7b 同主题独立判定 | ✓ | 主题相同≠观点重复 |
| S8 多思想 argmax | ✓ | 按价值选时机 |
| S9 热对话不插话 | ✓ | 真实静默闸 `(None,0.0)` |
| S10 无可分享→沉默 | ✓ | 空候选 (None,0) |
| S11 失败不盖 shared | ✓ | 表达失败状态不变；回执失败无戳 |
| S12 送达更新+未来发展 | ✓ | EXPRESSED+shared→reopen 重入（闭环不锁死） |

**模拟侧四次工艺纠错（如实，均非源码缺陷）**：评估入口无参（虚拟时钟经
模块 patch 生效）、语义节点需 act≥1.2 过资格闸、add_edge 端点缺失静默
丢弃（L1-CON-3，须先建端点节点）、**回声闸正确拦截句式近似复用**（stub
草稿逐次换句式——这本身就是被验证的表达克制机制）。

## 4. 副作用审查（§七逐项）

| 检查 | 结论 |
|---|---|
| LLM 调用增加 | **零**——reopen/豁免全是图状态操作，无新 LLM 调用点 |
| 新增图节点 | **零**——reopen 复用原 CI，不建新节点 |
| 重复 intention | 无——reopen 复用原节点；新 CI 走 viewpoint_ts 既有机制 |
| 承诺机制影响 | **零**——commitment inf 保护与 owed 通道原样（代码路径未触碰） |
| 回复通道行为 | **零**——reply 审计/回复路径未触碰 |
| 锁序风险 | **零新增**——tick 在既有 kg._lock 内、兴趣事件锁外发射（P5.31 纪律保持） |
| 持久化影响 | 无——ferm/viewpoint_ts 均在 extra_attrs 随图持久化 |
| 候选池膨胀 | 受控——reopen 后立即受 v2 全闸（资格/判重/抑制/限速）约束；faded 主动退池 |
| 无限重表达 | **不可能**——重表达后豁免自动失效（表达时刻>viewpoint_ts），再次 reopen 需真发展 |

## 5. 测试与回归

test_cognitive_expression_bridge（新）19/19；全套 16 套件 ≈248 断言全绿
（发酵 19、生命周期 11、治理 15+11+10+44、表达链 5+12+6+4+11+10+24、
browse_memory 17、锁序 3、时间桶 14、external 13/hub 5）。编译全过、
pyflakes 零未定义。

## 6. 状态分级

- **已实现+已测试+已验证调用链**：reopen 重入、viewpoint_ts 豁免链、faded
  退池、shared 回执同步——全部经真实 `_evaluate_expression`/`_express`/
  `_stamp_shared` 链路验证。
- **未部署**：FAS 运行中；B 进行中、C2 待其收尾。发酵+桥+A（事实沉淀）
  等全部工作区改动随下次受控重启一并生效。
- **生产部署后才能观察**：自然流量下 reopen 的触发频率（预期低频——真
  发展才触发）、与夜间治理批/晨报的节奏叠加效果。

## 7. 验收标准对照（§十）

1. 形成自己的思想 ✓（发酵+formed）2. 继续发展已形成的 ✓（S9/S12b）
3. 修正过去的观点 ✓（S4/S5）4. 判断哪些值得分享 ✓（meaningful 门槛+
   v2 全闸）5. 新认知转化为新表达 ✓（S3e reopen→重获判定）
6. 无可分享时保持沉默 ✓（S10+S6+热对话 S9）。

**最终目标达成：认知发展不再止步于内部记忆——而 reopen 的每一扇门都
只对"真实认知变化"打开。**
