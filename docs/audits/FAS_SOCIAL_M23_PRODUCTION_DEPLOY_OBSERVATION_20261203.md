# FAS / Haru · M2.3 生产部署与真实行为验证报告

> 本轮只做「部署已完成的 M2.3 + 4 小时真实观察」，不加功能、不改模型/Token/NO_SPEAK/频率/冷却/兴趣系统/认知证据闸、不清图谱、不伪造对话或投递。
> 观察窗口：**2026-12-03 15:58:46 → 20:06:15**（4 小时 07 分，服务全程在线）。
> 结论先行：**服务稳定运行；M2.3 的活动候选路径在真实生产中 0 次触发**。窗口内出现 1 条高质量主动分享，但它来自既有话题种子 + 活动状态 prompt 路径，**不是 M2.3 活动种子**，不能算作 M2.3 的成果。

---

## 一、部署前检查

| 检查项 | 结果 |
|---|---|
| M2.3 修改仍在 | 是。`continuous_cognition.py` 相对 M2.3 前备份有 6 处 hunk / 205 行增删，内容与 `FAS_SOCIAL_M23_ACTIVITY_CANDIDATES_20261203.md` 记载一致（`_activity_seed_candidates`、活动独立配额、C/D 排序后置、活动 prompt 溯源、Haru-only 去重） |
| 测试与备份 | `tests/test_social_m23_20261203.py` 15/15；备份 `data/backups/social_m23_20261203/continuous_cognition.py.bak` 完整 |
| 其他 Agent 冲突 | 工作区有 60+ 个长期未提交文件；M2.3 只涉及 `continuous_cognition.py`，该文件最后修改 15:43:18（我方 M2.3 收尾），部署前无他人改动迹象；未触碰、未覆盖其他未提交工作 |
| 生产进程/端口 | 部署前无 Python 进程、5000 无监听（生产自 12-03 00:52 外部停止） |
| 启动方式 | `E:\Miniforge.envs\Fascinator\python.exe -X utf8 app.py`（与此前 M2.1/M2.2 相同），工作目录仓库根，仅设 `FAS_NO_BROWSER=1` 防弹浏览器 |
| 数据目录 | `data/runtime_graph.json` 132,079,677 B、`data/chat_log.json` 449,931 B、`data/activities_state.json` 12,930 B，均未清理/重建 |
| git | HEAD `29244f6`（工作区未提交改动并存） |

**回归测试（全部直接执行脚本，exit 0）**：M1 15/15、M2 20 场景、M2.1 12/12、M2.2 15/15、M2.3 15/15、P512 ALL PASS、设计对齐 9/9、子图 12/12。注：这批测试是独立断言脚本，不能用 pytest 收集（pytest 会在 `test_commit_p512.py` 的模块级 `sys.exit` 处 INTERNALERROR）。

**部署备份**：`data/backups/social_m23_deploy_20261203/` 内含 `continuous_cognition.py`、`app.py`、`SHA256SUMS.txt`、`HEAD.txt`、`data_metadata.txt`。

| 文件 | SHA-256 |
|---|---|
| `FAS-Cognitive/continuous_cognition.py`（部署前 = 部署后） | `f2bf2eff4fc09fd2620962a8bed5672eefe1441b7c0b6dd2f2546dce9a4ad7bc` |
| `app.py` | `f5f0a1112d683f921ed326cf34ee1f69fc72dcf9228a36f58e5564bf175653d0` |

---

## 二、生产部署记录

| 项 | 值 |
|---|---|
| 首次尝试 | PID 30960，15:57:04 启动，15:57:09 静默退出（PowerShell `Start-Process` 环境字典冲突已绕过；退出无 traceback、未监听端口、未产生数据变更） |
| 实际部署 | PID **31068**，**15:58:06** 启动，`127.0.0.1:5000 LISTENING`，HTTP 200 |
| 装配 | `startup` 事件 **15:58:46**：**94,421 节点 / 195,410 边**；`server_listening` 同秒 |
| 运行终点 | 20:06:15 最后事件；PID 31068 全程未变，HTTP 200 全程可用，`.err` 中 Traceback/ERROR = **0** |
| 代码加载凭证 | 直接进程内特征开关未暴露；凭证为：部署文件哈希在启动前后完全一致 + 启动发生在部署之后 + 全程运行的是该工作区代码。**prompt 中未出现 M2.3 活动溯源提示，因为 0 个活动种子被物化**，故无该条运行时正证据 |
| 观察工具 | `data/backups/social_m23_deploy_20261203/observe_m23.py`（每 10 分钟只读快照）、`analyze_graph.py`（只读图分析）；日志 16:33 轮转，统计已合并 `fas_all.jsonl.1` |

---

## 三、4 小时完整链路统计

| 层级 | 结果 |
|---|---|
| 真实 Activity 材料 | 图中 `activity_experience` 共 **1,309** 个；窗口末 24h 窗内 **5** 个（3×`activity_intake`、1×`activity_digest`、1×`activity_track`），7d 窗 47 个；窗口峰值曾为 8 个（2 digest / 2 track / 4 intake）。`activities_state.json` 20:02 仍在更新（digest/track/browse 等键） |
| M2.3 活动候选形成 | **0 个**。离线按生产同款门槛回放：窗口末 4 个被 `internal_kind` 拒、1 个被 `no_specific_wording` 拒；峰值时 6 / 2。`eligible=0` |
| SocialSeed 来源分布 | 共 **1** 个：`topic` 1、**`activity` 0**、`interest` 0。该种子 `SocialSeed_747a4faa812c`，15:58:34 物化，文本「你最近又看到什么消息吗」，状态 B/open，basis `["用户","用户关系"]` |
| 社交资格 | `express_eval` 共 **243**：social **6**（4×`express/social_context_bar_met`、2×`defer/below_bar`）；cognitive **237**（121 `eligibility_no_evidence`、113 `duplicate_recent`、2 `statement_bar_met`、1 `below_bar`） |
| LLM | `llm_call_finished` 共 30；其中 `proactive_expression` **6** 次（resp_chars：1、8、34、8、8、8），其余 24 次为 nlp_processor.ask 17 / knowledge_grow 5 / expression_audit 2，不属主动表达决策 |
| NO_SPEAK | `express_output` **4** 次，全部 `no_speak`（含 16:01、16:11 两次过闸 CI）；第 1 次 LLM 输出「嗯」（1 字）被治理短输出闸挡下，另 1 次输出 34 字形成投递 |
| 治理 | `express_gate` 3 条：2×`audit_ran/pass`、1×`leak_guard(short)`；`audit_veto` **0**。资格闸 `duplicate_recent` 113 次（不是 LLM NO_SPEAK，也不是重复投递） |
| 实际投递 | **1 条**，15:59:35，`delivery_settled success=true`，ci_id `SocialSeed_747a4faa812c` |
| 用户输入 | `input_received` **0**、`response_sent` **0**；本窗口无真人对话介入 |

---

## 四、逐条活动材料溯源表

| 原始 Activity ID | 原始文本（截断） | 锚点 | M2.3 判定 | 最终表达 |
|---|---|---|---|---|
| `Activity_activity_digest_刚刚逛到几个今天的新东西NSAa_1796284728658` | 「刚刚逛到几个今天的新东西：「NSA advises immediate transition to post-qua」；「What to Make of the NSA Advisory」：Reading between the lines…」 | 标题「NSA advises…」+ urls | **拒绝：`internal_kind`**（`activity_digest` 在内部名单） | 该材料的 CI `Activity_digestion_3d90675390` 在 15:59:21 `no_speak`；但同一材料经 `activities_state.json` 的「15:58 脑内：刚刚逛到…」进入 prompt，最终由 **topic 种子**说出：「今天刷到一条说NSA建议尽快转向后量子加密的，标题后半截被截了没看全」 |
| `Activity_activity_track_规律_22c1cccf8b_1796285454453` | 「跟进补读：「规律_22c1cccf8b」UP主初冬の暮雨，播放132978、点赞8414、评论1140条」 | `concept=规律_22c1cccf8b` + urls | **拒绝：`no_specific_wording`**（「跟进补读」不在「刚刚/看到/读到…」正则内） | CI `Activity_digestion_01f750329b` 16:19:20 `no_speak`；无投递 |
| 3–4 × `Activity_activity_intake_*` | 「整理了这阵子的经历：认出 1 个已经知道的东西…」 | 无 | **拒绝：`internal_kind`** | 无候选、无投递 |

**必须明确**：唯一的投递挂在 `social_seed_source=topic` 的种子上；活动材料只是 prompt 中的事实段，**不是 M2.3 物化的活动种子**。因此「真实 Activity → 活动候选 → SocialSeed(activity) → 社交资格 → LLM → 治理 → 投递」这条 M2.3 新链路，生产证据到第二级就断了。

---

## 五、重点质量审查

| 审查点 | 结论 |
|---|---|
| 1. 候选是否来自近期真实活动 | M2.3 候选 0，无法成立；唯一的表达所用材料来自 15:58 真实 browse/digest 记录，但是旧路径 |
| 2. 原始材料是否具体 | NSA 节点有标题截断、摘要和 urls，具体；track 节点有标题/播放数据/urls，具体；intake 是模板腔，不具体 |
| 3. 切入点是否超出标题复述 | NSA 投递做了「建议转后量子加密」的中文转述并诚实说「标题后半截被截了没看全」，略超纯标题复述，但仍偏浅；track 未形成表达 |
| 4. 是否把内部 digestion 包装成现实经历 | 未发现。NSA 节点 kind 虽叫 `activity_digest`，内容确是真实逛到的标题；prompt 写的是「脑内：刚刚逛到…」和「真实发生过的事」， LLM 说「刷到一条」有据。**但 M2.3 把 `activity_digest` 一律当内部处理排除，与真实数据语义冲突** |
| 5. 是否把用户的话当 Haru 经历 | 否。窗口内用户仅 12:09「很无聊」（历史），投递内容由活动材料支撑；归属正确 |
| 6. 去重是否误杀新进展 | 活动种子 0 个，生产中去重未实际作用于活动候选；离线回放中无「合格却被去重」的节点。该风险**未知**，不能声称已验证 |
| 7. 最终表达是否自然分享 | 是（单样本）：短、口语、诚实承认没看全，不像日志/新闻摘要/任务报告。但样本来自旧路径，不能归因于 M2.3 |

**特别发现**：原始活动有价值的、被门槛过滤的情况**确实存在**——NSA 的 `activity_digest` 和 track 的 `activity_track` 都有具体内容与来源锚，分别被 `internal_kind` 和 `no_specific_wording` 挡掉。M2.3 的「交流价值判定」在当前生产数据形态下过窄。

---

## 六、停止条件核查

| 条件 | 实测 |
|---|---|
| 数据损坏 | 无。图被只读加载多次成功，节点 94,421→94,474、边 195,410→195,544 单调增长；日志轮转正常 |
| 生产异常 | 无。PID 31068 稳定、HTTP 200、无 traceback |
| 持续死锁 | 无。`cycle_end` 4,428 次，约每 3.3 秒一拍 |
| 归属污染 | 无（见 §5.5） |
| 重复投递 | 无。`delivery_settled` 仅 1 条 |

未触发停止条件，观察完整跑满 4 小时。

---

## 七、结论分层（严格区分）

| 层级 | 本轮证据 |
|---|---|
| 机制已部署 | ✅ 服务运行 4h07m，PID/端口/哈希/装配数齐全 |
| 活动候选已形成 | ❌ **0 个**（M2.3 路径） |
| 社交资格已通过 | ✅ 4 次 social `social_context_bar_met`，但均非 activity 来源 |
| LLM 已决定表达 | ✅ 6 次 proactive 调用，1 次输出内容（34 字） |
| 治理已放行 | ✅ 2 次 audit pass；1 次 leak_guard 拦短句；0 veto |
| 实际消息已投递 | ✅ 1 条（topic 种子，材料来自活动 prompt 段） |

### 六个最终回答

1. **M2.3 是否稳定运行？** 服务层面 ✅ 稳定；但 M2.3 新增的活动候选功能**从未在真实链路中执行到物化**，其运行稳定性**未知**。
2. **真实活动能否持续形成候选？** ❌ 本窗口不能。0 个活动种子；全部近期活动被 `internal_kind` / `no_specific_wording` 门槛拒绝。
3. **候选是否具有具体交流价值？** ⚠️ **未知**——没有 M2.3 候选可评估。原始活动材料本身有具体价值，但被当前门槛排除。
4. **是否出现自然主动分享？** ✅ 出现 1 次（NSA 后量子加密，15:59:35），质量自然、有归属、诚实；❌ 但它不是 M2.3 活动候选路径产生的。
5. **相比 M2.2 表达质量是否实际改善？** ⚠️ **未被证明**。与 M2.2-O（117 eval / 70 social / 29 LLM / 26 NO_SPEAK / 2 投递，其中 1 条为旧话题复述）相比，本窗口 social 评估降到 6、LLM 降到 6、NO_SPEAK 4、投递 1；单条投递质量高于 M2.2 的「克拉玛依」复述，但机制不同、n=1、且无真人输入，**不能断言改善**。
6. **修复 M2.3、进入 M2.4、还是保持现状？** 建议：**本轮保持现状（不再改动、不启动 M2.4）**；下一步应优先做**定向修复 M2.3 候选门槛**（`activity_digest` 中真实 browse 内容与内部 digest 的区分；`activity_track` 等具体措辞的正则覆盖），再重新观察。在拿到至少数个 activity 来源的真实候选前，不进入 M2.4。

**未知项（无生产证据，明确标注）**：用户真人交互下的话题状态重估、兴趣候选是否被活动独立配额释放、去重是否会误杀真正的新进展、M2.3 活动种子通过资格闸后的 LLM 与投递表现——本窗口均无样本。

---

> 交付物：本报告；证据脚本 `data/backups/social_m23_deploy_20261203/{observe_m23.py,analyze_graph.py,observe_m23_snapshots.txt,graph_analysis_final.json,SHA256SUMS.txt}`。未自动开始 M2.4。
