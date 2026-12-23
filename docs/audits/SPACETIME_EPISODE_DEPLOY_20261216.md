# 时空经历图化 + 表达可信 + 接口化拆分 部署报告（2026-12-16）

## 范围

按用户指令：第一组全做（5 项）、第二组全做（2 项）、第三组只做第 9 项；
先断生产、复制独立副本 + 图谱快照做测试，测透后进生产。

- 生产进程：先停旧 PID 15220，测试通过后重启为新 PID 11296（启动命令
  `E:\Miniforge.envs\Fascinator\python.exe -X utf8 app.py`，5000 端口 LISTENING）。
- 测试副本：`data/backups/spacetime_20261216/`（含代码 + 13507 节点图谱快照）。
- 部署前备份：`data/backups/pre_deploy_20261216/`（6 文件，字节级校验一致，可回滚）。

## 改动清单（6 部署 + 1 新增）

| 文件 | 改动 | 对应项 |
|---|---|---|
| `FAS-Cognitive/episode_graph.py` | **新增**：经历图化核心（索引锚点 / 属性→值边 / 地点节点 / 序列边），默认无副作用 | 第一组 1-4 |
| `activities.py` | `_note_experience` 接入 `decorate_experience`；英文摘要放行（拉丁字母占比阈值） | 第一组 1-4 / 第二组 7 |
| `projects.py` | 补 `_track_subject`，汇总体验保留真实标题主体（替代 `p[:16]` 丢主体） | 第二组 7 |
| `FAS-Cognitive/episodic_buffer.py` | 新增 `note_replay(node_ids)`：焦点重播时给经历 +1 访问计数，**只计数不晋升** | 第一组 5 |
| `FAS-Cognitive/continuous_cognition.py` | `_pulse` 内焦点稳定时低频节流调用 `note_replay`（纯观测，不碰任何闸） | 第一组 5 |
| `app.py` | 抽 `assemble_cognitive_state_slice()`：认知切片组装接口化，原位调用，行为等价 | 第三组 9 |

**未触碰**：证据闸 / 复读闸 / 同 basis 抑制 / NO_SPEAK / 模型 / Token / 频率 / 冷却。
12-15 的日期相对关系修复（citation_ledger / temporal_awareness / continuous_cognition 既有部分）完整保留。

## 测试结论（隔离沙箱加载副本改动版）

| 测试 | 结果 | 对比生产基线 |
|---|---|---|
| 第一二组定向回放 `test_spacetime.py` | 21/21 PASS | 新测试 |
| experience / focus / episodic 核心（pytest 式） | 14 PASS + 4 FAIL | 4 FAIL 与生产基线逐项一致（time_chain.py:59 Windows `timestamp()` OSError），无新增失败 |
| script 式 episodic_revisit / experience_chain | 13/13、13/13 PASS | 无退化 |
| digest 摘要 | 7/10 | 与生产基线同为 7/10（B2/B4/B5 既有失败），无退化 |
| expression_audit / bridge / digestion | 14/14、19/19、13/13 PASS | 无退化 |
| express_grounding（pytest 式） | PASS | 无退化 |
| expression_feedback | 收集错误 | 生产基线同样 FileNotFoundError（测试自身路径假设问题） |

副本所有改动文件 `py_compile` 通过；`app.py` 接口化做 AST 等价性校验
（render 调用参数一致 / 内联调用已移除 / 新接线唯一）。

## 部署后生产核验

- GET `/` → HTTP 200；5000 端口 LISTENING（PID 11296，后被第五项补充部署的 PID 17044 取代）。
- `/api/topk` 返回活跃认知前沿；`/api/buffer` 正常（新 buffer 方法已加载）。
- `logs/cognition.jsonl` 持续写入 cycle_start / cycle_end，认知循环推进中。
- 生产文件与副本字节级一致（6 文件全部 DEPLOYED_OK）。

## 回滚

将 `data/backups/pre_deploy_20261216/` 下 6 文件覆盖回生产并删除
`FAS-Cognitive/episode_graph.py`，重启进程即可恢复到部署前状态。

## 补充部署：第一组第 5 项完整闭环（同日 15:03）

用户澄清"没说不碰闸"，第 5 项从"只计数"补全为"重播→自动巩固"闭环。

**发现的问题**：首轮 `note_replay` 只传 `activity_experience` 节点 id，而 buffer
经历的 nodes 是断言抽取的概念节点 id（如"用户""杀戮尖塔2"），两者几乎不相交
→ 计数恒 0，闭环空转。

**修正与接通**：
- `episodic_buffer.note_replay(node_ids, min_overlap=2, return_ready=True)`：
  改为按"至少 2 个节点同时被点亮"判定整幕重播（单看"用户"等枢纽会全量误触发），
  返回本次被计数且已达晋升条件的经历；已晋升的不再计数。默认 min_overlap=1
  兼容旧调用契约。
- `continuous_cognition`：`__init__` 加 `self._consolidate_fn = None`（注入槽，
  未注入退化为纯计数、测试零副作用）；重播块取 `engine.get_topk(k=12)` 前沿
  节点 id，达标经历交给注入回调，每轮至多巩固 3 条防风暴。
- `app.py`：注入 `cc._consolidate_fn = _replay_consolidate`，后者复用
  `_auto_consolidate_curiosity_knowledge` 幂等写图（已存在节点只 bump/touch、
  边只 observe）+ 末尾 `promote_to_long_term` 标记晋升；来源单列
  `replay_consolidate` 便于审计。

**测试**：第五项闭环定向 14/14；首轮第一二组 21/21 回归仍全过；沙箱核心回归
13/13 + 脚本式 5 套全过；三文件编译通过。

**部署**：备份 `data/backups/pre_deploy_replay_20261216/`，三文件字节级部署 OK，
重启后新 PID 17044、HTTP 200、认知循环推进中、无 ReplayConsolidate 异常。

## 补充部署 3：架构债 — process_nlp 物理拆分（2026-12-16 15:26）

**目标**：把 `app.py` 的 `process_nlp`（3399 行）做行为等价的物理拆分，消除"单体装配锁死"的架构债。

**做法（最保守抽取）**：抽出 4 个自洽的能力动作块为模块级函数，参数沿用原变量名、函数体逐字复制、结果由返回值解包，保证行为严格等价：

| 新函数 | 来源行 | 返回值 | 职责 |
|---|---|---|---|
| `_run_web_action()` | 126 行 | `_web_query, _web_results` | 网络搜索触发判定 + 执行 |
| `_run_file_action()` | 80 行 | `_file_result` | 文件操作 + 阅读闭环台账 |
| `_run_qq_action()` | 28 行 | `_qq_result` | QQ 动作意图 + 留痕 |
| `_run_speak_action()` | 60 行 | `_speak_result` | 语音朗读回指 + 出声 |

`process_nlp`：3399 → 3110 行（减 289 行）；四个函数置于 `assemble_cognitive_state_slice()` 之后。

**验证**：
- AST 逐语句比对：4 个函数体与原块 **IDENTICAL**（排除 docstring/return 后 `ast.dump` 完全一致）。
- 自由变量分析：`kg/engine/nlp/config/cc/logger/voice_pipeline/qq_channel/_json/os/describe_intent/get_chat_log` 均为模块级可见；全局名遮蔽检查 **4 函数全部 none**；本次 `runtime.log` 无 NameError/UnboundLocalError。
- 编译通过；沙箱认知核心 13/13 + 脚本式 6 套，与生产基线一致（digest 7/10 为既有基线失败）。
- 生产 HTTP 冒烟：`/api/nlp`(is_test) 返回完整 JSON；`GET /` → 200；认知日志持续推进。

**部署**：备份 `data/backups/pre_deploy_split_20261216/app.py`，字节级部署 OK，新 PID 29448。

## 补充部署 4：Steam 陪伴念头游戏名根因修复（2026-12-16 16:00）

**根因**（只读诊断坐实）：写入侧 `app.py` 构造 Steam 节点 id 为
`Steam_{kind}_{ts}`，游戏名始终存在 `extra_attrs.game`（图谱 203/203 全有）；
读取侧 `digestion.py:274`（12-12 新增）却按想象格式
`Steam_game_started_<游戏名>_<ts>` 从 id 剥名字，剥出时间戳当游戏名。
测试用带名字的理想化假 id，长期掩盖该 bug。

**修复（根治，非补丁、非回退）**：
- `digestion.py::_steam_companion`：持有节点时读 `extra_attrs.game`，随
  `(ct, nid, game)` 一起收集；正文直取该字段，缺失则降级「游戏」，
  **彻底移除从 id 剥名字的逻辑**。
- `tests/test_supply_expansion.py`：假节点改为生产真实形态（id 只有时间戳、
  game 在属性里），新增 ③c 反例锁死"绝不念时间戳"，并附旧逻辑对照。

**验证**：
- 定向测试 10/10（含"旧逻辑在此数据上必然产出时间戳"对照项）。
- 测试有效性：同一份测试在生产旧代码上 ③a/③c 精准失败（5/7），改动版 7/7。
- 沙箱 supply 7/7、认知核心 13/13、脚本式 5 套通过；digest 7/10 为既有基线。
- `test_digestion.py` 偶发 12/13：生产原目录跑 10 次复现 3 次同样失败，
  且沙箱该测试硬编码加载生产模块——与本次改动无关。

**部署**：备份 `data/backups/pre_deploy_steam_name_20261216/`，字节级 OK、
编译通过。生产 PID 27248，HTTP 200，认知循环推进。
运行时实证：修复前 15:25:33「最新一次是『1797335968960』」→
修复后 15:59:55「最新一次是『Palworld』」。

## 遗留（供后续）

- 12-15 三文件（citation_ledger / continuous_cognition / temporal_awareness）仍未 commit；
  本次累计新增 activities / app / projects / episodic_buffer / episode_graph 改动，工作树改动扩大。
- `process_nlp` 已减至 3110 行，仍是超大函数；本次抽出的是 4 个能力动作块，认知决策主干未再拆（耦合更紧、风险更高）。


## 补充部署 5：四连复读根因修复（2026-12-16 23:35）

**用户指令**：「修 修完测试没问题直接部署生产」+ 追问「每天一条是什么东西」。

**根因（只读日志+图谱坐实，非事项指纹单点问题）**：
16:00–16:21 四句（Steam离线/帕鲁玩上了/快通关了/你快通关了）对应 4 个不同 CI
（两个 Steam 陪伴 + 两个 SocialSeed），全部 `success=false`（主通道 say 失败）
但 `mirrors.qq.ok=true`（QQ 已送达 OneBot）。三处叠加缺陷架空整套去重：
1. **盖戳失效**：`note_delivery` 仅在 `success` 真时调 `_stamp_shared`，QQ 送达
   不算 → 所有 basis 节点 `last_shared_ts` 全空（图谱实证）→ "讲过了"账空白。
2. **枢纽污染**：`_has_new_evidence`/`_is_duplicate_recent` 未排除身份枢纽"用户"，
   四句 basis 全含它 → 无戳=新料逃逸门恒开。
3. **主动表达不入环**：`_ring_data` 定义后从未赋值，只有 note_spoken 的被动
   回复进语义环 → 主动表达之间永不互相判重。

**修复（全在 `FAS-Cognitive/continuous_cognition.py`，治本非补丁）**：
- `note_delivery`：盖戳条件改为 `_user_saw = success or qq_mirror.ok`（任一送达
  用户的通道到了就盖），status/success 仍按主通道诚实记账；`_ring_data` 补赋值，
  主动表达入环并附事项指纹。
- 新增 `_matter_source` / `_matter_fingerprint`：衍生节点（陪伴CI/SocialSeed）
  穿透到 source_act，剥时间戳尾缀收敛事项锚；`_semantic_repeat_hit` 加第三路
  事项指纹判据（阈值 `semantic_matter_sim=0.5`，默认保守）。
- `_has_new_evidence` / `_is_duplicate_recent`：排除身份枢纽；衍生节点自身无戳
  时穿透源事项判新旧；`last_shared_basis` 重叠判定同步过滤枢纽（保持口径一致）。
- 全部新增调用用 `getattr` 防御，旧测试桩/最小宿主无这些方法时行为逐字不变。

**测试**：定向 `test_matter_repeat_20261216.py` 17/17（事项收敛/枢纽过滤/换皮判重/
不误杀/端到端四句序列/QQ送达盖戳/主动入环）；回归 15 套零 FAIL 零 Traceback
（lifecycle 29/29、experience 13/13、expression_audit 14/14、bridge 19/19、
digestion 13/13、supply 7/7、express_pipeline 25/25、quality_gates 24/24、
failure_replay 32/32、attribution 14/14、user_echo 5/5、browse 5/5、social 15/15）。
`proactive_delivery` 8 项失败经原始备份对照为基线既有（charon 通道缺席），无新增。

**部署**：备份 `data/backups/pre_deploy_matter_20261216/`（三文件）。改动为纯 Python
文件，直接落生产路径。用户此前明确"不重启"，当前无 app.py 进程运行，未启动进程——
文件改动在下次启动时生效。
