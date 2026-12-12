# FAS 全面性能审计报告（Full-System Performance Audit）

**日期**：2026-11-29　**性质**：全系统性能审计（只读审计 + 生产数据挖掘 + 独立基准测试，未改动任何生产代码/数据/参数）

**审计对象与代码态声明**：生产真实运行代码 = `E:\Project\Repositories\Fascinator` 工作树（含 312 项未提交修改与大量未跟踪新模块，如 `knowledge_grow.py`、`digestion.py`、`expression_audit.py` 等），而非 git HEAD（29244f6）。本报告全部 file:line 均指该工作树。

**运行实例状态**：生产实例已于 2026-11-28 02:55 停止（logs 最后写入），当前无 FAS 相关进程。故活体延迟无法测量，基线以生产数据/日志挖掘 + 主仓生产代码静态审计 + 合成数据独立基准三方互证。未重启任何生产实例，未删除/修改任何生产数据。

---

## 一、当前真实运行架构

单进程 Python 应用（`app.py`，Flask dev server，threaded 每连接一线程）承载陪伴层与 FAS-Cognitive 认知核（in-process import，依赖单向）。外围：Charon 桌面壳（Go/Wails，桥接 127.0.0.1:17734，审计窗口内未运行）、QQ 通道（封存）、MC bot（node bot.js 子进程，按需）。持久化无数据库——全部为 JSON 文件 + FAISS 索引 + JSONL 日志。

**认知循环结构**：cc（ContinuousCognition）tick 2.5s/拍 → 场签名变化即触发 pulse（实测 P50 间隔 3.2s，`pulse_every_ticks=4` 为死配置）→ 扩散/表达评估/自由思考/反思。图谱保存走独立 `graph-save-writer` 线程（但 cc 线程 force 时同步等待，见 P0-2）。

**生产数据规模（2026-11-28 停机时点）**：

| 项 | 规模 | 备注 |
|---|---|---|
| 知识图谱 | **93,932 节点 / 194,035 边**（runtime_graph.json=177MiB） | 3 小时前快照仅 61MB——爆炸增长（P0-1） |
| 边关系分布 | "涉及" 173,076 条（**89.2%**） | 归纳污染特征 |
| 节点 label | declarative-semantic 84,872（90.4%） | 同上 |
| FAISS 索引 | 862MB（≈42 万向量 × 512 维 float32，IndexFlatIP+IDMap2） | 一个月 101MB→862MB（×8.5） |
| 图快照 | data/graph_snapshots 959MB（keep=12，单张 60-185MB） | 随图线性增长 |
| experience_timeline | 2.3MB（环形上限 4000 事件） | 有界，健康 |
| chat_log | 上限 10,000 条 | 有界 |
| usage_ledger | 5.7MB / 24,369 行（append-only 无轮转） | 每次 LLM 调用全量重读（P1） |
| 日志 | logs/ 310MB（12 个文件，10MB×5 轮转） | 异步队列写入，设计合格 |
| 进程 RSS | 2.1 → 2.84GB（单晚），线程数恒定 **213-215** | 构成见 §3.6 |

## 二、资源基线（实测汇总）

| 指标 | 实测值 | 来源 |
|---|---|---|
| CPU（活体） | 不可测（实例已停） | — |
| 认知脉冲 | 间隔 P50=3.2s；周期 P50=0.07s / P95=0.93s / max=63.4s；窗口 41,202 次累计 213.9min | cognition.jsonl/runtime.log 挖掘 |
| 图保存 | **P50=10s / P95=226s / max=274s**；间隔 P50=8.2min；67 次保存中 **57 次窗口内 cc 脉冲零启动** | runtime.log 保存窗口配对分析 |
| 响应速度 | 被动回合 ≈3 次串行云端调用：parse P50 1.1-2.4s + extract P50 4.08s(P95 15.1s) + answer P50 1.1-1.6s ≈ **6-8s 串行 + 本地计算**；LLM 等待占回合 >90% | llm.jsonl 按调用方分桶 |
| LLM 用量 | 24,369 次/账本窗口；proactive_expression 18,552 次（**76%**）；14,582 次 `cc._express` 共 42.5M token | llm.jsonl + usage_ledger.jsonl |
| LLM 错误 | 历史 4,036 次（4,03 次 403 AccessDenied 集中在 11-03/04；近期日均失败 <5） | llm.jsonl |
| 内存 | RSS 2.1→2.84GB（单晚，图增长期）；图本体 Python 常驻 ≈200MB（基准实测外推）；faiss ≈862MB 常驻 | 内置采样 `[Obs] rss= ` 47 样本 + 基准 |
| 磁盘 I/O | 推算稳态：faiss 全量重写 ≈26GB/h + 图三连写 7-22GB/h + timeline ≤5GB/h | 代码节流参数 × 文件大小 |
| GPU | RTX 4070 8GB；嵌入本地模型（bge-base/small 512-768 维）；批量编码有限流（批 256/线程帽 2/GPU 单查 8ms 自证） | 代码自证 + nvidia-smi |
| 线程 | 213-215 恒定（不随时间增长，非泄漏型） | 日志采样 |
| 时间链 | 100k 事件 append 12.2万/s；recent 查询亚毫秒 | 基准实测 |

## 三、各模块性能状况

### 3.1 认知核心（ContinuousCognition + DiffusionEngine）

**结论：单拍成本健康（P50 0.07s），但每脉冲 7-10 次持锁 O(N) 全图扫描在图增长时线性恶化，且与保存链共享 kg._lock 形成排队。**

每脉冲全图扫描点（全部 CONFIRMED-CODE，均在 kg._lock 影响范围内）：

| # | 位置 | 扫描内容 | 频率 |
|---|---|---|---|
| 1 | continuous_cognition.py:773 | INFRA 集合重建（label 决定的静态集合） | 每脉冲 |
| 2 | :739 | _world_signals 全节点激活遍历 | 每脉冲 |
| 3 | :856 | emotion 节点集合重建 | 每脉冲 |
| 4 | :1426 | _decay_intentions（还多一次 94k 元素 list 拷贝） | 每脉冲 |
| 5 | :1601 | dead CI 扫描 | 每脉冲 |
| 6 | :1626 | _prune_history 候选 | 每脉冲 |
| 7 | :5119 | _retry_pending_delivery | 每脉冲 |
| 8 | :1334+1381 | _active_cis + _expression_candidates（候选在场时×2-3） | 每脉冲/条件 |
| 9 | :4023 + :2686 | 主题抑制 + 去重检查 | 每候选×每脉冲 |
| 10 | :538-541 | 情绪全扫（独立于脉冲，**每 tick 2.5s**） | 24 次/分钟 |

静态估算：7×O(N) ≈ 50-90ms/脉冲 = 实测 P50 0.07s 的主体。这 7 个扫描互相独立、可合并为一次遍历，却串行执行且各自取锁。

**扩散引擎健康**：fire-once、decay 正确释放前沿、无每步全图重置；基准实测扩散对规模不敏感（4k→200k 节点均 ~10ms，小前沿）。但两个结构事实需警惕：
- `config.py:737` 将"涉及"设为 bidirectional，而 89% 边是"涉及" → 污染簇上扩散实际无向，前沿 F 上限≈整个连通片（~8.5 万节点）；当前靠 ×0.95 衰减收敛，但 F 大时每步 O(F×deg)。
- 每边每步 `_edge_w_eff` 被调 6 次（1142-1159 与反向 1181-1196 各 3 次）——常数因子 ~2-3×。

**其他**：
- `_reactivate_field`（:5259-5308）冷场全图评分 O(N+2E)，每节点对 last_access 字符串做 `strptime`；冷夜每 ~7.5s 一次——cc_pulse max=63.4s 的 LIKELY 候选成分。
- `_commitment_gate`（:2321-2340）有承诺时 O(C×N) 嵌套扫描，30s 一次。
- 无界内存三处：`engine._last_lit`（全文件无清除）、`engine.execution_log`（追加无 cap）、`cc._reactivated_recent`（写入无清除）。
- `_prune_history`（:1634-1636）直改 `kg.edges` 列表并 `del kg.nodes`，绕过 `remove_node` → `_out/_in/_pair_index` 残留死边、引擎回调不触发；MAX_CI_NODES=20 兜底频率低，但每次锁内 O(E)。
- pulse 节拍真源：`_pulse_gate`（:675-707）场签名变化即触发，无最小间隔；`pulse_every_ticks=4`（:290）死配置。
- cascade 模式（diffusion_engine.py:586）为 O(F×E) 且无 fire-once——主图未启用，但配置翻转为 cascade 即灾难（代码事实，触发条件 SPECULATIVE）。

### 3.2 知识图谱（graph_model）

- 三索引（`_out/_in/_pair`）完备：get_edge O(1)、get_out/in_edges O(deg)、rebuild O(N+E) 仅启动——查询层健康（基准：get_edge 0.46µs）。
- **保存链是图谱侧最大问题**（P0-2 详述）：`to_dict()` 全程持 `kg._lock`（:868-874）；save 的"意外缩小保险"每次保存完整 json.load 旧文件（:883-893，实测增加 ~1s + 临时 500MB 内存峰值）；json.dump（P5.34 已紧凑化，worktree 旧版 indent=2 已修复）+ fsync + os.replace。
- 图本体零自动收缩：节点删除仅手动 API（app.py:4081）。思考_N/记忆_N/搜索记录/规律间_*/时间节点持续累积 → 保存、快照、faiss、内存四项成本全部随图线性恶化（P1）。

### 3.3 记忆与持久化

Top3 持久化开销（全部 CONFIRMED-CODE + 生产数据佐证）：

| # | 路径 | 量级 |
|---|---|---|
| 1 | **faiss 全量重写**：embedding_manager.py:596-649，120s 节流（`embedding_cache_min_interval_s`）内合并脏位，但落盘永远 `faiss.write_index` 全量 862MB；执行在 **CC tick 线程**（continuous_cognition.py:581 每 tick 调 flush_pending） | 稳态 ≤30 次/h × 862MB ≈ **26GB/h**，每次写期间 tick 停摆数秒 |
| 2 | **图保存三连**：46 个触发点（10 处 force）+ 30s 节流；单次 = to_dict 持锁 + 缩小保险重读旧 185MB + dump 194MB + fsync；cc._save_fn=force（app.py:1752）**同步等待写完** | P50 10s / P95 226s；57/67 窗口脉冲停摆 |
| 3 | **快照链**：每次成功落盘后 1800s 时间闸 copy2 整份（app.py:3634-3644，save-writer 线程内），keep=12 | 稳态磁盘 12×当前图 ≈2.2GB 并随图增长 |

其他：timeline 活跃期每 ≥2s 全量原子写（4000 事件 ≈1-3MB/次，含 fsync，感知/动作线程承担）；CausalLearner 每归因窗关闭 deepcopy 全节 + force 落盘；chat_log 每轮全量重写（裸 open("w") 非原子，上限 10000 条 ≈2-6MB/次）；同一对话内容落盘 ≥7 处（chat_log/图节点/timeline/episodic/faiss/快照/graph.jsonl）；graph.jsonl 每笔结构变更 emit（风暴分钟 75,624 事件）。

**faiss 细节**：dim=512（bge-small，主仓注释显示 bge-base 768 维升级路径，bge-base 在场则 768）；增量编码已做（_sync_nodes 只编变更），删除已走 IDMap2 真删除（10-28 根修有效）；全量重建触发条件含漂移>35%，重建=本地重嵌入 ≈11min GPU / ~1h CPU（无 API 成本）。启动 read_index 862MB 已挪后台线程（app.py:11742）。

### 3.4 LLM / 语言层

- 单次调用 timeout=120s、SDK max_retries=0（旧根因已根除）；failover 最多换 2 家供应商且**供应商间零间隔、各自满血 120s** → 单次逻辑调用最坏 ≈8min，process 再翻倍。
- 应用层重试无退避：parse（nlp_processor.py:500-511）与抽取（:977-988）失败立即原样重发。
- 熔断只保护主动通道（llm_provider.py:201-217）——被动对话在供应商持续故障时每回合付完整超时链。
- 全链无流式（llm_provider.py:321 唯一出口无 stream）——思考模型（mimo-v2.6-flash）上 4096 token 回答为秒级~十秒级纯等待，用户全程白屏。
- 重复劳动：L1 失败/复读→整条 L2 重答（回合最多 3 次完整生成）；`compile_for_language` 在 L1/L2 各编译一次同一材料；`render_recent_dialogue` 对同一 chat_log 渲染两遍；timeline/chat_log 材料每类调用各组装一份，无回合级缓存。
- **usage_ledger.guard() 每次 LLM 调用前全量重读追加账本**（usage_ledger.py:65-78，5.7MB/24,369 行）——成本随历史线性涨、总成本平方级；无轮转。
- prompt_capture 每调用同步 open/write/close 全文落盘（请求线程内，未走 fas_log 异步队列；10MB×5 轮转封顶 ~60MB；`FAS_PROMPT_CAPTURE=0` 可关）。
- BudgetManager 只计次不计秒：balanced 8 次/分钟 × 单次最坏 8min = 最坏 64min 失败链（LOW）。
- 主动表达防烧闸齐全（材料指纹 600s 去重、失败退避、熔断、回声账本）——设计合格；近期日均 ~100 次调用，LLM 量本身不构成当前瓶颈。

### 3.5 感知层

| 模块 | 状态 |
|---|---|
| ear/ | 门控默认关，懒加载，关闭时近零——健康 |
| eye/screen_watch | 默认关（screen_observe_enabled=False），60s sleep 布尔检查≈零成本——健康 |
| vision/ | **例外：启动即无条件构造 VisionProcessor**（app.py:3005）→ SigLIP→DINOv2(torch.hub)→CLIP→ResNet 链尝试加载 + `import torch`/`import sam2`——vision_enabled=False 只挡处理路径，不挡启动加载与显存常驻 |
| 多模态云端 | 总闸默认关，读闸在任何媒体编码之前——零副作用，健康 |
| voice_io | voice_enabled=False；TTS warm 预载 kokoro；worker 1s 轮询空转；打断仅作废 epoch 不能取消在飞调用 |

### 3.6 管线与后台任务

**线程全景（全仓仅 15 个显式 spawn 点，已列全，全部 daemon 且大多门控良好）**：`continuous-cognition`(2.5s tick)、`channel-hub`(2s)、`graph-save-writer`(事件驱动、空闲零成本)、`charon-inbox`(300s)、`curiosity-web`(≥60s)、`voice-sync`(5s 无条件心跳)、`context-poller`(60s，门关时仍 3 文件读)、`living-loop`(≥60s)、`fas-log-summary`(300s) + 一次性 warm 线程与条件线程。MC 桥/LLM 均有熔断；charon_bridge 是唯一无熔断的外部通道（P1）。

**213-215 恒定线程的构成（谜底）**：
1. **~180-190 = Flask `threaded=True` 请求线程在 kg._lock 上的常态化积压**【机制 CONFIRMED-CODE，数量归因 LIKELY】。werkzeug 3.1.8 强制 Connection:close（无线程泄漏）；前端/Charon 以 12/20/30s 周期轮询，而 `/api/cognition/state`（cc.state() 全图 O(N) 扫描持锁，cc.py:5475-5489）、`/api/graph`（阈值过滤持锁，app.py:3957-3977）都必须拿 kg._lock——保存链持锁 10-226s + 风暴弄脏图使保存背靠背 → **锁饱和常态化 → 轮询请求在锁上排队，每个排队者=1 线程**；稳态线程数≈轮询速率×平均等待，与"恒定 213"自洽。线程栈保留（Windows 8MB reserve）也是 RSS 的一部分。
2. ~15 = 命名 daemon（CONFIRMED）。
3. ~20-50 = 原生线程池（torch OMP/faiss/onnxruntime；条数 SPECULATIVE）。

**被动回合管线**（app.py:4547→7917，3,370 行单函数，27 阶段）：LLM 3-6 次串行（解析→回答[→复读重答]→表达审计[→改写]）+ **≥5 次锁内 O(N)/O(E) 扫描**（_temporal_ground、commitment ready 每回合必跑 app.py:6659、**L2 度数计算全遍历 194,035 条边 app.py:6947-6952**、被动交付扫描、attention_context×2）+ chat_log 全量重写。LLM 之外的锁内本地成本 0.3-0.8s/回合，且全部在 kg._lock 上与保存链/cc tick/前端轮询互斥排队。

**其他确认**：
- **channel-hub 单线程同步跑回合**：`_channel_turn_runner` 在 hub 线程内 `test_client().post("/api/nlp")`——40-80s 回合阻塞 2s 轮询环，QQ 洪峰有丢消息窗口（hub._queue 上限 20 丢尾）。
- **self_updater 无锁扫图**（app.py:7700-7706）：持 engine._lock 直接遍历 kg.nodes，未持 kg._lock——正确性风险。
- `/api/graph?full=true` 在请求线程序列化 185MB（app.py:3936-3944）。
- 生活循环账本重复解析：ActivityLedger 每次构造全量 json.load living_ledger.json，一拍内构造 8-15 次；每拍整读 chat_log.json（绕过内存单例）；`cc._life_events` 每回合再读同一账本。
- **慢泄漏三处**：`engine.execution_log`（追加无裁剪，含 output 全文）、`nlp.logs`（每回合 +2 条永不裁剪）、`cc._queue`（Web 前端不在线时每条表达净 +1，≤1 条/分钟）。
- 活动系统节拍制良好（sediment 4 批/天+1h 门控）；autonomy 每 10s 且断连时走熔断零开销；knowledge_intake/cross_integrate 为每日批——均无高频风险。

### 3.7 资源生命周期

- 无经典内存泄漏：线程数恒定、扩散前沿正确释放、timeline/chat_log/episodic 均有界。
- 三处无界结构缓慢增长（见 3.1）；图本身无界是 RSS 2.1→2.84GB 的主因（JSON→Python 对象展开 ~10-15×）。
- episodic_buffer `_forgotten/_promotion_log`、living_ledger experiences append 无裁剪——随天数线性。

## 四、问题登记册

严重程度定义：P0=已导致严重卡顿/阻塞/资源耗尽或核心功能受损；P1=显著影响整体性能或长期稳定性；P2=明确效率浪费；P3=轻微或未来风险。

### P0

| 编号 | 模块 | 问题 | 证据 | 根因 | 发生条件 | 优化方案 | 预期收益 | 风险 |
|---|---|---|---|---|---|---|---|---|
| P0-1 | knowledge_grow | **归纳风暴：单次调用创建 40,960 个 meta 节点**，图谱 3h 61MB→185MB（93,932 节点/194,035 边，89% 污染边） | 日志 `01:49:03 [Proj] 归纳批: {'meta_links': 40960,...}` + graph.jsonl 单分钟 75,624 事件 + runtime_graph.json 实测解析 | 双缺陷：① link_abstractions 的 `if created >= max_new: break` 位于双层循环内层，只跳 j 循环，外层继续，max_new=1 上限完全失效；② meta 节点自身 `type="abstraction"` 进入下轮归纳池，O(A²) 二次方自馈 | induction_batch 每次运行（sediment 批后；图越大每次创建越多） | ① break 改为跳出双层（flag/else 分支）；② 归纳池排除 subtype=="meta_link"；③ **存量清理需单独授权**（5.3 万规律间节点建议"隔离不删除"：标记 superseded/外迁归档分区，保留可回溯性——见 §10 授权项） | 保存回到秒级、faiss 停止膨胀、RSS 降 ~800MB | 清理动作触碰图内容，必须授权 |
| P0-2 | 保存链/认知核 | **认知心跳被保存阻塞**：67 次保存 57 次窗口 cc 脉冲零启动；保存 P50=10s/P95=226s | runtime.log 保存窗口×cycle_start 配对；锁竞争基准（to_dict 持锁 595ms，竞争下 100% 脉冲超 100ms） | ① cc._save_fn=force（app.py:1752）在 cc 线程同步等待写完（app.py:3686 `while _save_again or _save_busy: wait()`）；② to_dict 全程持 kg._lock（graph_model.py:868）；③ 缩小保险每次完整 json.load 旧 185MB（:883-893） | 每次保存（P50 间隔 8.2min） | ① 缩小保险改为读文件头流式数节点/缓存上次基数（或对 to_dict 长度断言），删掉全量 json.load；② to_dict 改为锁内浅拷贝引用、锁外深转换（或 COW/增量序列化）；③ cc 的 force 改为投递后不等（信任 writer 线程+30s 节流） | 保存窗口脉冲停摆从 10-226s → 亚秒级；P95 保存 ≤5s | 序列化一致性需保证（浅拷贝期间图被并发改——需 epoch/版本戳校验） |
| P0-3 | embedding | **faiss 862MB 每 ~2 分钟全量重写**，CC tick 线程承担，≈26GB/h 磁写，每次写 tick 停摆数秒 | embedding_manager.py:596-649（write_index 全量）+ continuous_cognition.py:581 每 tick flush + 120s 节流；磁盘增速与 faiss.index mtime | 落盘永远全量 write_index，无增量格式 | 图活跃增长期（每 120s 窗口内有新向量即触发） | ① 写盘挪出 cc tick 线程（独立 flush 线程，cc 只标脏）；② 拉长节流（120s→600s+）或改增量索引格式（IVF 分片/按段 write）；③ 快照式落盘（write_index 到 tmp+rename 已有，保留） | 26GB/h → ~1-2GB/h；tick 消除秒级停顿 | 崩溃窗口内向量丢失增多（有 meta 重建兜底） |

### P1

| 编号 | 模块 | 问题 | 证据 | 根因 | 优化方案 | 预期收益 |
|---|---|---|---|---|---|---|
| P1-1 | 认知核 | 每脉冲 7-10 次持锁 O(N) 全扫（cc_pulse P50 主成分） | §3.1 表（file:line 全列） | 多个独立集合每拍重建 | 合并为单次遍历构建 INFRA/emotion/dead/delivery 增量视图 + 静态集合缓存 | 脉冲 P50 0.07s→~0.02s；锁获取次数 ÷7 |
| P1-2 | 认知核 | experience_replay 每批 ≤9 次全边扫描（19.4 万边），持 kg._lock，空闲每 ≥20s | experience_replay.py:314/337/376/396-409；实测 P50=204ms P95=2886ms | _reach 用 O(E) 重建邻接 dict（cap 在建完才生效）、_watch_edges 全扫 | 改用 kg._out_index 有界 BFS；cap 前置 | 每批 204ms→<20ms；锁占用 ÷10 |
| P1-3 | LLM | 被动回合 3 次串行阻塞调用、无流式，LLM 占回合 >90% | llm.jsonl 分桶（parse 1.1-2.4s + extract 4.08s + answer 1.1-1.6s） | 同步问答设计 | 回答链路加 stream=True；解析与回答间材料已就绪的部分并行化 | 用户感知延迟降 30-50%（流式首 token） |
| P1-4 | LLM | usage_ledger 每次 LLM 调用前全量重读（5.7MB/2.4 万行，append-only 无轮转） | usage_ledger.py:65-78 + llm_provider.py:260-267 | guard 无缓存 | 月度行缓存 + mtime 失效校验；账本按月分文件 | 每次 LLM 调用省 15-30ms 且不再随历史恶化 |
| P1-5 | 图谱整体 | 图无自动收缩：保存/快照/faiss/内存四项成本随图线性恶化，faiss 月增 ×8.5 | graph_snapshots 959MB、faiss 862MB、runtime_graph.json 177MiB、RSS 2.8GB | 只有手动删除 API | 事件类/思考类节点滚动归档（外迁分区+图内保留桩节点）；快照 keep 随图大小自适应 | 四项成本解耦于图增长 |
| P1-6 | LLM | failover 无总预算（各候选满血 120s、零间隔）+ parse/extract 重试无退避；熔断不覆盖被动通道 | llm_provider.py:352-415、nlp_processor.py:500/977、:201-217 | 逐候选独立超时 | failover 递减超时（120→45→45s）+ 被动通道接入熔断 + 重试退避 | 最坏单调用 8min→≤3.5min；故障期回合不被拖死 |
| P1-7 | 认知核 | _reactivate_field 冷场全图评分 O(N+2E)+逐节点 strptime，冷夜每 ~7.5s | continuous_cognition.py:5259-5308, 5182-5184 | 全量候选+字符串时间解析 | 候选从索引子集/抽样取；last_access 预解析缓存 | cc_pulse max 尾部（63s）显著收敛 |
| P1-8 | 回合管线 | 被动回合 ≥5 次锁内 O(N)/O(E) 扫描（含每回合必跑 19.4 万边全遍历），彼此无数据依赖却串行共锁 | app.py:4482/6659/6947-6952/7126；cognition_modes.py:265-275 | 扫描散布、无单遍历合并、无缓存 | 回合级合并单遍历 + 度数走 _pair_index/缓存 | 回合锁内成本 0.3-0.8s→<0.1s；锁竞争压力显著下降 |
| P1-9 | 桥接 | charon_bridge 无熔断无退避（MC 桥/LLM 均有）——Charon 死时表达突发 2-5 条/2-4s 连续失败 | charon_bridge.py:64-93；日志 02:10:52→02:11:01 连续 4 条 | 唯一未接熔断的外部通道 | 补 MC 桥同款 3 连败→300s 熔断 | 消除死端口突发重试 |
| P1-10 | 通道 | channel-hub 单线程同步跑 40-80s LLM 回合，阻塞 2s 轮询环；hub._queue 上限 20 丢尾 | app.py:2601-2612；conversation_channel.py:50,354-366 | 回合执行内嵌轮询线程 | 回合改投递工作线程池；或 test_client 调用异步化 | 消息不再因回合长尾被丢弃 |
| P1-11 | 正确性 | self_updater 持 engine._lock 无 kg._lock 遍历 kg.nodes——竞态 | app.py:7700-7706 | 锁纪律缺口 | 补 kg._lock（或读快照） | 消除并发读图竞态 |

### P2（摘要）

| 编号 | 一句话 | 位置 |
|---|---|---|
| P2-1 | "涉及"双向+89% 占比→扩散前沿可达集=语义簇，F 上限 O(N) | config.py:737；diffusion_engine.py:1121 |
| P2-2 | 每边每步 6 次 `_edge_w_eff` 冗余调用 | diffusion_engine.py:1142-1196 |
| P2-3 | timeline 活跃期每 ≥2s 全量原子写 1-3MB（含 fsync） | experience.py:266-329 |
| P2-4 | chat_log 每轮全量重写且非原子 | chat_log.py:70-77 |
| P2-5 | 同一对话内容落盘 ≥7 处 | B 组全景表 |
| P2-6 | L1→L2/复读重复生成 + 上下文重复编译（回合最多 3 次完整生成） | app.py:6638-6833 |
| P2-7 | VisionProcessor 启动无条件加载 torch/模型链（vision_enabled=False 不挡） | app.py:3005；object_detector.py:47-75 |
| P2-8 | prompt_capture 调用线程同步全量落盘（可 FAS_PROMPT_CAPTURE=0） | nlp_processor.py:48-92 |
| P2-9 | autonomy 每 10s 2-4 次 O(N)、temporal_awareness 每分钟 ~120ms O(E) 扫边 | autonomy.py:2593-2754；temporal_awareness.py:141-351 |
| P2-10 | 无界内存三处：engine._last_lit / execution_log / cc._reactivated_recent | diffusion_engine.py:228,1620-1712；cc:5322 |
| P2-11 | _prune_history 绕过 remove_node → 索引残留死边 | continuous_cognition.py:1634-1636 |
| P2-12 | graph.jsonl 每笔结构变更三份日志同发（风暴分钟 75,624 行） | graph_model.py:820-854 |
| P2-13 | 快照 keep=12 随图增长（现 959MB→随图 2.2GB） | graph_rotation.py:49-70 |
| P2-14 | CausalLearner 每归因窗关闭 deepcopy 全节+force 落盘（感知/动作线程） | experience.py:396-402,691 |
| P2-15 | 46 个保存触发点散布、无图脏标记（改没改都全量写）；force 无节流——每条主动表达/charon 入图/living 保存都触发全量序列化 | B+C 组清单；cc.py:4882-4884 |
| P2-16 | 慢泄漏三处：engine.execution_log（含 output 全文无裁剪）/ nlp.logs（每回合+2 永不裁）/ cc._queue（前端不在线时净+1） | diffusion_engine.py:183,1620-1712；nlp_processor.py:275；cc.py:403 |
| P2-17 | /api/graph?full=true 请求线程序列化 185MB；/api/cognition/state 轮询端点内嵌全图扫描 | app.py:3936-3944,11070；cc.py:5475-5489 |
| P2-18 | 账本重复解析：ActivityLedger 一拍内构造 8-15 次每次全量 json.load；每拍整读 chat_log.json 绕过内存单例；_life_events 每回合再读同一账本 | living_loop.py:104-119；app.py:1828-1832；cc.py:3109-3112 |
| P2-19 | voice-sync 无条件 5s 心跳、context-poller 门关时仍 3 文件读/分钟 | app.py:1973-1982,9482 |
| P2-20 | episodic _forgotten/_promotion_log、taskloop_living_proposed.json 只增不减 | episodic_buffer.py:65-66；app.py:9555-9560 |

### P3（摘要）

lit 遥测为 lifetime 累计口径（误导性，非 bug）；pulse_every_ticks 死配置；cascade 模式潜在灾难开关（未启用）；_caller_hint 每调用爬 14 帧栈；BudgetManager 只计次不计秒；extract 调用无 purpose 标注；episodic `_forgotten/_promotion_log` 与 living_ledger experiences 无上限；TTS edge 兜底同步阻塞；vision OCR 单屏耗时无实测数字。

## 五、性能瓶颈排序（当前最贵 → 最便宜）

1. **faiss 862MB 全量重写（~26GB/h，CC tick 线程承担）** — 单点最大 I/O
2. **图保存链阻塞认知（P50 10s/P95 226s × 保存间隔 8.2min + to_dict 持锁）** — 最大延迟源
3. **归纳风暴（P0-1）** — 一切规模的根因放大器（不加治理则 1/2/内存全部按日恶化）
4. 每脉冲 7-10 次 O(N) 持锁扫描群
5. experience_replay 9×O(E)/批（持锁）
6. 被动回合 3×串行 LLM（用户感知延迟主导，但多为外部等待）
7. 冷场 _reactivate_field / commitment_gate / autonomy 周期扫
8. timeline/chat_log 全量重写、prompt_capture 同步落盘、usage_ledger 重读
9. 常数因子类（_edge_w_eff×6、get_topk 重建、INFRA 重建）

## 六、长期运行退化风险

- **已证实的退化**：图 61→185MB（3h）；faiss 101→862MB（1 个月）；保存 10s→226s（随图）；RSS 1.1→2.84GB（单晚）。若 P0-1 不修，以上曲线按当前斜率继续。
- **规模崩溃顺序**（基准+静态外推）：faiss 重写 → 保存链 → 每脉冲扫描群+锁排队 → replay → _reactivate_field → 前沿可达集（若污染持续，F→连通片规模）→ RSS（100 万节点估 10-20GB 对象展开，31.7GB 物理内存下进入交换）。
- **有界不受影响**：timeline(4000)、chat_log(10000)、episodic(100)、evolution_log(10000)、扩散前沿（衰减收敛）。
- 无线程/句柄/连接泄漏证据（线程恒定 213-215；文件句柄均 with；无数据库连接）。

## 七、跨模块性能问题

1. **污染→保存→faiss→锁的连锁放大**：P0-1 制造节点 → to_dict/快照/faiss 全部变大 → 全部共享 kg._lock/engine 路径 → 扩散/搜索/HTTP 图接口与保存互斥排队（57/67 零脉冲）→ 用户感知为"随机卡死数分钟"。修 P0-1+P0-2 即同时解除。
2. **cc 线程身兼四职**：脉冲计算 + faiss flush + force 保存等待 + 表达评估——任何一个慢环节（写盘/LLM）都冻结认知心跳。拆分后心跳与其他工作解耦。
3. **同一份数据多重持久化**（对话 7 处、图变更三份日志、graph+faiss+快照）——磁盘放大器，且每处都有独立锁/线程语义。
4. **LLM 失败链 × 预算计次**：failover 无总预算 × 重试无退避 × 熔断不覆盖被动 → 供应商故障期回合级雪崩（历史 403 期间 3,962 次失败为实证）。
5. 感知/动作线程上的同步重 I/O（timeline force、CausalLearner deepcopy 落盘）与 cc 的锁需求交叉。

## 八、已完成的性能测试及原始数据

| 测试 | 环境 | 关键结果 |
|---|---|---|
| 生产图 JSON 解析（185MB 真实文件） | 本机只读 | json.load 1.66s；json.dumps 全量 1.15s/194MB；Python 常驻 494MB(peak 1294MB)；93,932/194,035；"涉及" 89.2% |
| 图规模基准（主仓生产代码，合成数据 N=4k/40k/200k，avg_deg 2.07） | 沙盒 | 建图 2.9万节点/s；diffuse_round 9-10ms（规模不敏感）；to_dict 0.02/0.18/1.24s；save 0.09/0.94/4.88s（紧凑格式）；缩小保险开销 +1.03s@200k；load 0.05/0.72/3.68s；内存 424MB@200k → 生产 94k≈200MB |
| 锁竞争模拟（94k 节点，后台 to_dict 每 2s + 并发脉冲） | 沙盒 | to_dict 持锁 P50=595ms/max 806ms；竞争下脉冲 P50 491→822ms、max 1.5s；>100ms 脉冲 100%；（基线为持续激活压力场景，生产脉冲间有衰减，P50=0.07s） |
| 时间链基准（100k 事件） | 沙盒 | append 12.2万/s；recent(n=40/2000) 0.01-0.25ms；events_since 0.30ms |
| 生产日志挖掘 | 只读 | 保存窗口配对 67 组；脉冲间隔/时长分布（41,202 样本）；replay 成本分布（11 样本）；LLM 按调用方延迟分桶（17 类，24k+ 调用）；RSS/线程 47 采样；graph.jsonl 写入速率归因 |
| 未执行：活体压力测试（高频输入/长时运行/外部服务不可用） | — | 生产实例已停，按任务边界不重启生产；替代方式=上述合成基准+日志证据。待实例重启后可按 §12 方案补测 |

## 九、优化方案及收益预测（汇总）

| 优化 | 类型 | 收益 | 成本 | 回归风险 | 需重启 | 认知影响 |
|---|---|---|---|---|---|---|
| O1 修 link_abstractions break 缺陷 + meta 池排除 | 纯 bug 修复 | 阻断规模失控（一切收益之母） | ~5 行 | 极低 | 是 | 归纳机制行为回归设计意图（max_new=1 本来就是设计值） |
| O2 缩小保险去全量重读（流式数节点/基数缓存） | 纯性能 | 保存 -1s、临时内存 -500MB 峰值 | ~20 行 | 低 | 是 | 无 |
| O3 to_dict 锁外深转换/快照一致性 | 并发改造 | 保存持锁 595ms→<50ms | 中 | 中（需 epoch 校验） | 是 | 无 |
| O4 cc force-save 改异步投递 | 调度 | 脉冲停摆 10-226s→0 | ~10 行 | 低 | 是 | 无（writer 线程+节流仍在） |
| O5 faiss 落盘挪独立线程 + 节流拉长/增量格式 | I/O 架构 | 26GB/h→1-2GB/h；tick 停顿消除 | 中 | 中（崩溃窗口丢向量，有重建兜底） | 是 | 无 |
| O6 脉冲扫描群合并单遍历+静态集合缓存 | 算法 | 脉冲 P50 ÷3-5；锁获取 ÷7 | 中 | 中（遗漏扫描点需回归） | 是 | 无（输出等价） |
| O7 replay 改索引 BFS | 算法 | 每批 204ms→<20ms | 小 | 低 | 是 | 无（reach 语义等价，cap 前置需确认上限行为） |
| O8 回答链路流式 + failover 递减超时 + 被动熔断 | 体验/韧性 | 首 token 延迟大降；故障期不被拖死 | 中 | 中 | 是 | 无（仅传输与超时策略） |
| O9 usage_ledger 缓存/分月 | I/O | 每次 LLM 调用 -15-30ms 且不随历史恶化 | 小 | 低 | 是 | 无 |
| O10 图归档机制（事件/思考节点外迁分区） | 存储架构 | 四项成本与图增长解耦 | 大 | 中（检索语义需保桩节点） | 是 | 低（可召回性设计保留） |
| O11 脉冲节拍最小间隔（复活 pulse_every_ticks） | 调度 | 空闲期 CPU -50%+ | 小 | 低（签名触发语义保留兜底） | 是 | 极低（兜底 25s 仍在） |
| O12 VisionProcessor 惰性构造 | 加载 | 启动省秒级+显存常驻消除 | 小 | 低 | 是 | 无 |

## 十、优化优先级

**立即（P0 三连，互为放大器，建议同一窗口内完成）**：O1 → O2+O4 → O5。完成后保存 P95 226s→≤5s、磁盘 26GB/h→个位数 GB/h、脉冲停摆归零。
**第二优先**：O6+O7（认知核自重）→ O9 → O12。
**第三优先**：O3（并发改造，需测试护栏）→ O8 → O11。
**需要单独授权的项**：
- **存量污染清理**（5.3 万规律间节点 + 17.3 万涉及边）：属图内容变更，任务边界禁止未授权执行。建议方案为"隔离不删除"（标记 superseded + 外迁归档文件 + 图内保留桩），完整保留回溯性；批准后另行设计执行与验证步骤。
- O10 图归档机制涉及长期记忆形态，建议与认知负责人共同评审设计后再实施。
**不建议做**：为吞吐降低表达频率/关闭自主模块/压缩知识图谱认知部分（与任务原则冲突，且数据显示自主表达 LLM 量近期已回落到 ~100 次/日，非瓶颈）。

## 十一、尚未验证的问题

| # | 问题 | 现状 | 验证路径 |
|---|---|---|---|
| 1 | 213-215 线程的确切构成 | **已解**：~180-190 为 Flask threaded 请求线程在 kg._lock 上的常态化积压（机制 CONFIRMED，数量归因 LIKELY）；~15 命名 daemon；~20-50 原生池（SPECULATIVE） | 如需精确归因：活体 py-spy dump 一次 |
| 2 | 活体 P95/P99 响应延迟与 /api/nlp 回合墙钟 | 无活实例，仅静态估算 6-8s | 重启后低侵入计时中间件（临时） |
| 3 | faiss write_index 实际触发频率与单次墙钟 | 代码推算 ≤30 次/h×862MB；无直接计时日志 | embedding_manager 加一行耗时日志（临时） |
| 4 | _reactivate_field 在 cc_pulse max=63.4s 中的占比 | LIKELY 候选成分 | 冷场夜采样 cc 分段计时 |
| 5 | RapidOCR 单屏耗时 | 代码无数字 | 门控开启时单次实测 |
| 6 | cascade 模式若被误启用的主图行为 | 代码事实 O(F×E)，未启用 | 加配置断言/启动警告即可 |
| 7 | 100 万节点场景的 RSS 与锁排队 | 基准外推 LIKELY | 沙盒 1M 节点合成压测（预计 30-60min） |

## 十二、下一阶段建议

1. **执行 P0 三连修复**（O1/O2/O4/O5）——全部有开关或低风险，建议在下次计划内重启窗口一次完成；修复后回放本报告基准脚本（fas_perf_bench/）验证收益。
2. **审批存量清理方案**（隔离式，非删除）。
3. **加三类临时低侵入观测**（faiss 写耗时、/api/nlp 回合墙钟、cc 分段计时），重启后采集一周活体数据验证 §十一 各项。
4. **把"断言覆盖矩阵"方法论复制到性能**：新增任何持久化路径必须先回答"单次成本×频率×规模敏感度"，图类后台任务默认走独立线程+节流+增量落盘三件套。
5. 线程全景表（C 组）交付后，若 214 线程中存在可合并的常驻群，列入第二优先。

---

## 附：证据与工具

- 生产数据挖掘脚本与基准：`E:\Z\ZStorage\.zcode\worktrees\ad80\fas_perf_bench\`（mine_graph.py / mine_logs2.py / bench_graph.py / bench_timeline.py / bench_lock.py，均可重跑复现）
- 关键日志行示例：`01:49:03 [Proj] 归纳批: {'meta_links': 40960}`；`01:49:03 [Obs] rss=2101MB threads=214`；`[SAVE] 正在保存图谱…/图谱保存完成`（P50 10s / max 274s）
- 四路模块审计明细：认知核心（§3.1）/记忆持久化（§3.3）/管线后台（§3.6，含线程全景表）/LLM 感知（§3.4-3.5）——各组的完整 file:line 清单已并入对应章节
- 附注：B 组曾报告 save 使用 indent=2（worktree 旧版）；生产主仓已是紧凑格式（P5.34 修复，graph_model.py:932），本报告保存耗时以生产实测为准
