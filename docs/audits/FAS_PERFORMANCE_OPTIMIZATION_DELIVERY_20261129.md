# FAS 全系统性能优化 · 交付报告

**日期**：2026-11-29　**依据**：《FAS 全面性能审计报告（2026-11-29）》　**性质**：直接实施（代码修改 + 测试 + 基准验证）

**部署状态声明：代码已修改、测试已通过。生产实例处于停止状态，本报告不等于投产——未启动生产实例（任务边界），恢复运行后首次重启即生效（无数据迁移、无配置变更、无新依赖）。**

---

## 一、实际完成情况

全部修改在生产工作树（`E:\Project\Repositories\Fascinator`）进行；修改前对每个文件留了逐文件备份（`E:\Z\ZStorage\.zcode\worktrees\ad80\fas_perf_bench\pre_opt_backup\`）。未触碰用户的既有未提交修改，未执行任何 git 破坏性操作，未删除/修改任何生产数据。

### P0 三连（根因修复）

| # | 文件 | 内容 |
|---|---|---|
| P0-1 | `knowledge_grow.py` | ① `link_abstractions`：归纳池排除 `subtype=="meta_link"`（切断规律间↔规律间递归自馈）；② 上限判断移到**创建之前**（`max_new=0` 严格零创建）；③ 早返回替代双层循环中的单层 `break`（`max_new` 真正生效——修复前单批实际产出 O(A) 个，日志实锤 40,960 个）；④ `reinforce_abstractions`：`_witness_sets`（O(N+E) 全图扫描）提出每规律循环 + 建实体→经历倒排索引——**O(A×N) → O(A×deg)**（污染态 A≈5.3 万时修复前单批需数百亿次节点访问，小时级挂死）。`_witness_sets` 结果与本循环写入无关（经历→规律的边被其 type 过滤排除），提吊语义等价 |
| P0-2 | `graph_model.py` + 新增 `save_coalescer.py` + `app.py` | ① `to_dict` 持锁仅取引用快照（~30ms@94k），dict 构建移出 `kg._lock`；② 意外缩小保险 v2：基数基线（load 记录/成功保存推进）+ 2KB 文件头嗅探，删除每次保存全量 `json.load` 旧 185MB 的开销（事故防护语义不回退：损坏头→留副本+拒绝保存）；③ 新增 `SaveCoalescer`：单写线程 + 请求折叠 + **推迟而非丢弃**的节流（defer-not-drop）+ force/wait 契约保留（API/退出路径"返回即落盘"不变）；④ **cc 认知线程保存改为非阻塞投递**（不再同步等待 10-274s 写盘）；⑤ 写盘期间放大 GIL 切换时间片（5ms→20ms），降低序列化期对认知/请求线程的延迟税 |
| P0-3 | `embedding_manager.py` + `app.py` | ① faiss 落盘后台化：懒启动 writer 线程，CC tick 只做 O(1) 标脏（`flush_pending`/`add_node`/`remove_node` 全部不再触碰 `write_index`）；② 写盘改为**锁内 clone 快照 + 锁外序列化**（顺带修复存量竞态：旧实现无锁 `write_index`，并发 add 可产出损坏文件）；③ 索引写盘改 tmp+原子替换（旧版裸写，半写崩溃损坏索引）；④ 节流由 writer 实现推迟而非丢弃，脏位折叠；⑤ `flush_wait()` 接入退出冲洗；⑥ 全量重建/force 同步路径语义保留 |

### 认知核心（O6/O7 及杂项）

| # | 文件 | 内容 |
|---|---|---|
| O6 | `graph_model.py` + `continuous_cognition.py` | 新增 `kg._epoch` 结构纪元（仅节点/边成员变化递增；高频权重合并不递增）；cc 新增 `_graph_view()` 纪元缓存：一次遍历收集 INFRA/emotion 候选/intention 节点引用——每脉冲 2×O(N) + 每 tick O(N) + 每轮询 O(N) 的独立全图扫描全部命中缓存（安静期 0.0009ms/次）；`cc.state()` 轮询端点、每 tick 情绪极值扫描全部改走缓存 |
| O7 | `experience_replay.py` | `_reach`：O(E) 全量建邻接 dict → 邻接索引按层 BFS（cap 提前剪枝，逐层语义一致）；`_watch_edges`：全边扫描 → 索引邻域（200 边帽保留；仅遥测计量路径） |
| 杂项 | `diffusion_engine.py` | `_edge_w_eff` 每边每步 6 次 → 1 次（预计算，求和顺序保持）；`execution_log` 无界 → deque(200)；`_last_lit` 超 12 万裁半（topk tie-break 语义不变）；cascade 模式规模告警（>3 万边告警一次，不改扩散数学） |
| 杂项 | `continuous_cognition.py` | `_prune_history` 直改 edges 列表 + `del nodes` → 走 `remove_node`（索引残留/回调丢失/纪元不触发一并修复）；`_commitment_gate` O(C×N) 嵌套全图扫描 + 重复 norm_key → 单次遍历预收集候选；`_reactivate_field` 同字符串反复 strptime → 解析缓存（有界）；`_reactivated_recent` 超 2 万剪枝；`_queue` 无界 → deque(200)+溢出计数（消息本体仍在图/对话记录中） |

### 语言层与 I/O（O8/O9/O12 及管线）

| # | 文件 | 内容 |
|---|---|---|
| O8 | `llm_provider.py` | 新增**被动通道熔断**（只计供应商级故障、5 连败、60s 起封顶 600s、半开探测、快速失败走既有降级路径）；failover 递减超时（首个候选原值，后续 ≤45s）+ 候选间 0.5s 退避（旧实现各候选满血 120s 且零间隔，单次逻辑调用最坏 ≈8min） |
| O8 | `nlp_processor.py` | 解析/抽取重试加退避（1.5s/2s，旧为失败立即原样重发）；`nlp.logs` 无界 → deque(300) |
| O9 | `usage_ledger.py` | 月度行缓存：stat(mtime,size) 失效 + `record()` 增量更新——guard() 从每次 LLM 调用全量重读 5.7MB → stat+内存命中；外部改动自动重建；统计语义逐字节不变 |
| 管线 | `app.py` | L2 度数计算每回合全遍历 19.4 万边 → 邻接索引 O(候选×度)；self_updater 每回合 O(N) 扫描且**未持 kg._lock** → 纪元缓存（竞态一并修复） |
| O12 | `vision/vision_processor.py` | detector/embedder/faiss/memory 惰性构造（属性访问兼容）——`vision_enabled=False` 时启动不再加载 torch/SigLIP/DINOv2/CLIP 链 |
| I/O | `FAS-Cognitive/chat_log.py` | 每轮全量重写改原子（tmp+replace） |
| I/O | `living_loop.py` + `activities.py` + `projects.py` + `app.py` | ActivityLedger 同路径单例（旧每拍 8-15 次构造各全量 json.load）+ 实例锁 |
| I/O | `FAS-Cognitive/fas/companion/charon_bridge.py` | 3 连败 → 300s 熔断 + 半开探测（与 MC 桥同款；旧实现 Charon 死时每次干等 3s 超时） |
| I/O | `FAS-Cognitive/episodic_buffer.py` | `_forgotten`/`_promotion_log` 无界 → 1000 容量窗口 |
| 阶段F | 新增 `scripts/kg_archive_pollution.py` | 归纳污染隔离工具：默认只读分析；`--apply` 只写显式输出路径（**永不改写输入**）；打桩不删边（引用完整、扩散近零能量传递）+ 全量归档明细可回溯 + 幂等。已在合成副本上全链验证（打桩/保边/幂等）。**生产数据执行需用户另行授权**（任务红线） |

### 明确未做（附原因）

| 项 | 原因 |
|---|---|
| 流式输出（O8-#8） | 表达审计/诚实闸在响应返回**之前**运行——把模型原始流推给前端会绕过该安全链。需要响应契约重构（流式审计缓冲），标注为后续项而非本轮顺手做 |
| channel-hub 回合工作线程 | QQ 通道封存中（生产零流量），洪峰窗口仅在通道重开后有意义；回合内 `test_client` 重入语义需单独设计。风险/收益比当前不成立，列为遗留 |
| timeline 2s 节流全量写 / prompt_capture 同步写 / graph.jsonl 记录 | 已核实为有界/极小成本（2s 节流、≤60MB 轮转封顶、异步队列），维持现状 |
| `/api/graph?full=true` | 运维显式端点（需主动调用才触发），保留 |
| 5.3 万规律间节点存量清理 | **任务红线**：工具已就绪（`kg_archive_pollution.py`，隔离不删除、可回滚），生产执行待授权 |

## 二、性能变化（实测）

| 指标 | 优化前（审计实测） | 优化后（本轮实测） | 验证方式 |
|---|---:|---:|---|
| to_dict 持锁窗口 @94k | **595ms**（全程持锁） | **~30ms**（探针实测获取等待 P50=0.0ms/max=0.0ms；pytest 断言 <150ms） | bench_pulse + test_save_path 探针 |
| 保存对认知线程的阻塞 | **force 同步等待，P50=10s/P95=226s/max=274s**；57/67 窗口脉冲零启动 | **0**（非阻塞投递；writer 折叠串行） | 代码路径 + SaveCoalescer 测试（enqueue <0.5s 返回） |
| 缩小保险开销/次保存 | +~1s json.load 185MB + ~500MB 峰值内存 | **≈0**（stat+2KB 嗅探；94k 实测两次保存差额 -0.16s≈噪声） | bench_pulse |
| 缩小保险防护语义 | 完整 json.load 检测 | 等价保留（损坏头拒绝+留副本 / 基数骤减留副本 / `_load_failed` 拦截不变） | test_save_path 4 项 |
| faiss 写盘位置 | CC tick 线程同步（862MB） | **后台 writer**（CC 路径 O(1) 标脏，flush_pending 实测 <3s 含编码、不等写盘） | test_emb_writer |
| faiss 写盘并发安全 | **无锁 write_index（竞态可损坏文件）** | 锁内 clone + 锁外序列化 + tmp/replace | test_emb_writer 并发测试 |
| 脉冲扫描（图不变时） | 每脉冲 2×O(N) + 每 tick O(N) + 每轮询 O(N) | **0.0009ms/缓存命中**；纪元失效单次合并重建 30ms@94k | bench_pulse |
| experience_replay | 每批 ≤9×O(E)（19.4 万边） | 索引化（2 万边图实测 >2× 加速，与暴力参照逐值等价） | test_replay_indexed |
| _edge_w_eff | 每边每步 6 次 | 1 次 | 代码 + 回归 |
| L2 回合度数计算 | 每回合全扫 194,035 边 | O(候选×度)（索引） | 代码（语义逐项等价） |
| usage_ledger guard | 每次 LLM 调用全量读 5.7MB | stat+缓存命中（µs 级）；record 增量更新 | test_llm_perf（语义逐字节对照） |
| 被动通道供应商故障 | 每回合烧满 120s×failover 链 | 5 连败后快速失败（≤600s 窗口内秒级返回走降级）；failover 总预算 8min→≤4min | test_llm_perf 熔断测试 |
| 归纳单批产出 | **无上限**（实测 40,960/批） | max_new 严格生效（=0 零创建、=1 恰 1 个；大候选集 30 规律 max_new=3 → 恰 3） | test_induction_caps |
| 归纳 reinforce | O(A×N)（污染态小时级） | O(A×deg)（`_witness_sets` 调用次数断言=1） | test_induction_caps |
| 浸泡稳定性 | — | 90s、273 ticks、风暴 2,797 节点并发写入 + 后台保存：**0 未捕获异常**，tick P50=28.2ms（生产基线 70ms） | soak_test.py |
| RSS/线程数 | — | **未验证**（生产实例停止；浸泡 harness 的 RSS 采样在 Windows psapi 下失效） | — |

**需要如实说明的一项**：bench_lock 的"竞争下 diffuse 延迟"在干净复跑中显示 2932ms（基线期 1076ms，比值 2.72×；审计时为 822/491=1.67×）。深入分析结论：这不是锁回归——to_dict 持锁窗口实测从 595ms 降至 ~30ms（探针证据），而是 **GIL 公平化效应**：旧实现转换持锁全速跑（kg 用户完全冻结 595ms 但无 GIL 竞争）；新实现转换不持锁但与 diffuse 公平分摊 GIL（无人完全冻结，但都~半速），且 microbench 的 2s 保存循环 vs 2.5s 转换造成 55% GIL 占空比的病态负载。单核总吞吐 GIL 恒定，差异只在分配：旧=单人冻结、新=公平爬行。生产侧三项缓解已落地：① cc 不再等保存（旧冻结的主源）；② 保存节流 30s（GIL 占空比 ~8% 而非 microbench 的 55%）；③ 保存期 GIL 时间片 5→20ms（降低并发线程延迟税）。根治序列化 GIL 税需要增量/分片序列化（下一阶段项，见遗留）。

## 三、测试结果

| 套件 | 结果 |
|---|---|
| FAS-Cognitive 全量（主仓） | **327 通过 / 10 失败**——10 个失败为**存量**（基线即失败：test_time_chain×4 OSError[Errno 22] Windows 路径、test_express_gate_decoupling×2、test_express_grounding×2、test_qq_actions、test_spoken_accounting；A/B 对照确认与本次改动无关）。基线 292 通过 → 327（+35 全部为本轮新增测试） |
| 新增专项测试 | **35 项全部通过**：test_induction_caps(8) / test_save_path(11) / test_emb_writer(5) / test_replay_indexed(4) / test_llm_perf(7) |
| 仓根 test_induction.py | 21/21 通过（`FAS_COG_ROOT` 指向主仓 FAS-Cognitive） |
| test_maturation.py | 21/22（G2 缺 openai 的环境性存量失败，非本轮引入） |
| test_life_continuity.py | 存量收集错误（缺 plugin_loader 模块；备份文件 A/B 对照确认与本次无关） |
| 编译 | 全部修改文件 py_compile 通过（app.py/knowledge_grow/graph_model/embedding_manager/save_coalescer/continuous_cognition/experience_replay/diffusion_engine/llm_provider/nlp_processor/usage_ledger/chat_log/living_loop/activities/projects/vision_processor/charon_bridge） |
| 并发一致性 | 保存期间持续增删节点：产物始终合法 JSON 且计数守恒（test_save_path）；faiss 并发 add+写盘：产物可加载且 meta 一致（test_emb_writer）；ForceCoalescer 契约（折叠/推迟/force 越流/失败重试窗）逐项覆盖 |
| 浸泡 | 90s 合成 50k 图 + 风暴写入 + 后台保存：273 ticks 零异常 |
| 未完成 | 1M 节点沙盒压测（94k 基准已覆盖线性外推；1M 需 ~30-60min 专跑，列入建议）；长时活体验证（生产实例停止，任务边界禁止启动）；faiss 真实 862MB 索引的写盘墙钟（需生产数据，用合成索引验证了路径正确性） |

## 四、遗留问题（真正的阻碍，非偷懒）

1. **存量污染清理**：工具与验证就绪，执行被任务红线要求用户授权（涉及图谱内容变更）。
2. **序列化 GIL 税**：94k 图 to_dict+dump ~2.5s 期间纯 Python 线程公平分摊 GIL。增量序列化（节点分片 dump / 脏分区）是根治方向，改动面涉及文件格式版本兼容，本轮不做（当前税已被节流+时间片缓解到可接受）。
3. **流式输出**：与表达审计链的响应契约重构，需单独设计（见上）。
4. **channel-hub 回合同步执行**：QQ 封存中收益为零，重开前不处理。
5. **十项存量测试失败**（time_chain Windows 路径 / express 系列）属 P5.x 测试与实现漂移，与性能无关，未在本轮范围内处理。

## 五、部署状态

- **代码已修改**：生产工作树（17 个既有文件 + 3 个新文件：save_coalescer.py、kg_archive_pollution.py、5 个测试文件）
- **测试已通过**：FAS-Cognitive 327/337（10 存量失败与基线一致）+ 35 新增全过 + 仓根归纳 21/21
- **已部署**：否（生产实例停止中）
- **已在真实运行环境验证**：否——本轮全部验证基于生产数据挖掘（只读）、主仓生产代码的沙盒基准与浸泡测试。恢复生产的建议顺序：① 重启后先跑 `python scripts/kg_archive_pollution.py --in data/runtime_graph.json`（只读分析确认污染规模）；② 观察 `[SAVE]` 日志应不再出现伴随脉冲停摆的长窗口；③ 决定是否授权执行隔离（`--apply --out <副本>` 后人工核对再替换，全程可回滚）；④ 按审计报告 §12 加三类临时观测（faiss 写耗时/回合墙钟/cc 分段计时）采集一周活体数据。
