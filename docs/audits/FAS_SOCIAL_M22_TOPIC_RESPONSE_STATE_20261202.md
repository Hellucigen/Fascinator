# FAS / Haru · Social Expression M2.2：话题回应状态与交流空间识别 — 交付报告

日期：2026-12-02　版本基线：`29244f6` + 工作区 M2.2 改动（未提交）
备份：`data/backups/social_m22_20261202/continuous_cognition.py.bak`

---

## 一、原有回应状态机制的真实情况（审计，先于修改）

**1. 能否通过现有数据判断 Haru 是否回应过某个话题？——能，但 M2.1 没用。**
`chat_log` 每条记录的 `user_input` + `system_response` 是同轮配对；M1 的 `_raw_dialog()`（`continuous_cognition.py:3198`）已据此渲染"用户说 / 我回答过"，归属正确。但 M2.1 的 `_topic_candidates()` 只读 `user_input`，从不读 `system_response`——"这条话题已经回应过"的事实根本没进入候选打分。这是重复物化的根，不是数据缺失。

**2. 能否判断回应之后用户是否继续交流？——能（后续 user_input 轮次），M2.1 只用了"下一句是否 ack"这一极弱信号。**

**3. comm_state 四态与 90 分钟。**
`comm_state.py` 的四态 `told / acknowledged / shared / disputed` 是**命题级**账（挂在承载文本节点的 `extra_attrs.cg`），回答"某条事实我告诉过用户没有、用户反应如何"。90 分钟（5400s）是 `associate()` 里 probe/ack 这类浅层回应只对"最近一次 told 表达"生效的时间窗；restate/known/disputed 不受限（内容匹配即可）。它回答的是"话题里某条事实"的状态，**不是**"某个话题聊过没"——话题级状态是 M2.1 才引入的新粒度，两者不能混用。可复用其 `classify_reaction/anchors/norm` 词表，但不把四态直接套到话题上。

**4. 同一话题为什么在 Prompt 中出现四次？——M2.1 的跨通道双路注入。**
真实捕获 `logs/prompt_capture.jsonl` 行 100（20:06:36）：「克拉玛依」出现 4 次。
- L29 `_raw_dialog` → ctx 的"用户说：我在克拉玛依上学"
- L30 `_raw_dialog` → ctx 的"我回答过：'哦，克拉玛依啊…'"（引用同一话题）
- L47 `build_proactive_user` 社交段的"最近聊到的"（来自 `_social_context.topics` ← `_topic_candidates`）
- L50 同段的"想起一句对方早先说过的话"（来自 `SocialSeed.social_seed_text`，与 L47 同一个 `_topic_candidates` text）
后两处来自同一数据源经两条路径注入，且 `_topic_candidates` 内部 `ui[:24]` 去重只在本列表生效，跨段无去重。真实对话序列（12-01 12:07–12:09）是"问在哪上学→答克拉玛依→Haru 追问→用户'很无聊'→Haru 收束"，属于**已回应+自然收束（C/D）**，本不该再物化种子。

**5. 可复用字段**：chat_log 同轮配对、`dialogue_signals.is_topic_control`（叫停）、`comm_state.classify_reaction/anchors/norm`、`_topic_fresh_progress`（抑制闸的新进展解锁）、`_spoken_ledger`、`epistemic_annotate` 的 `social_context` 节。**无关键字段缺失**，不需要新建话题状态系统。

---

## 二～五、本阶段实际修改的逻辑

仅改 `FAS-Cognitive/continuous_cognition.py`（约 300 行 diff，含注释），新增三个私有方法 + 三处接入：

| 位置 | 改动 |
|---|---|
| `_topic_response_state(rows, idx)` 新增 | 用真实同轮配对判 A/B/C/D；零新存储、零新数据库 |
| `_topic_has_new_info()` 新增 | 同话题重提只有带新锚点/明显补充才算重开 |
| `_norm_topic_key()` 新增 | 复用 `comm_state.norm` 做规范化去重 key |
| `_topic_candidates()` | 接入状态：A×1.15、B 保留、C×0.30、D-stop 剔除、D-closed×0.5；同 key 保留最新并标 `state/state_sub` |
| `_social_seed_candidates()` | 排除 C/D 与 `haru_asked_awaiting_reply`（避免自己刚问过又物化重复追问）；种子带 `social_seed_response_state/state_sub` |
| `build_proactive_user()` 社交段 | **候选汇总阶段**跨段去重：raw_dialog 的"用户说"与 `sc.topics`/`social_seed_text` 按规范 key 合并，同一话题一次 prompt 只注入一次 |

**四态判定（全部基于真实数据，不用时间接近/相似度猜"已回应"）**：
- **A 未回应**：本轮 `system_response` 空 / NO_SPEAK / 纯寒暄 → 加权进候选。
- **B 已回应仍有空间**：Haru 回应后用户追问 / 新观点 / 实质补充；或 Haru 刚追问、正等回答（`haru_asked_awaiting_reply`）→ 允许候选，但后者不物化种子（避免重复追问）。
- **C 已回应暂无空间**：只有简短附和（"很无聊"/"还行"）、无后续、或换了不相干话题 → ×0.30 强降权，不永久封禁。
- **D 结束/叫停**：`is_topic_control` 命中 → 直接剔除（用户叫停优先级最高）；后续只剩 ack/寒暄 → ×0.5 自然收束降权。

**新交流空间识别**：只认三类真实信号——新问题（含 `comm_state.classify_reaction=probe`）、新实质内容（≥5 规范字且非附和词表）、带新锚点的重提（`_topic_has_new_info`）。简短情绪附和不算新空间；旧事实不包装成新发现；话题级判据与命题级证据闸分离，兴趣仍只提供动机不伪造经历。

**兴趣独立性**：`_social_seed_candidates` 的纯兴趣分支（level≥0.4 + 有邻接边）完全未改；话题状态只作用于 topic 候选，不触碰 interest 来源；去重只合并 topic 来源，兴趣/活动独立标识保留。

---

## 六、测试结果（独立副本，真实生产方法，实际执行）

新增 `tests/test_social_m22_20261202.py`：**15/15 ALL PASS**。逐项：
1 未回应(A) ✅｜2 回应后追问(B) ✅｜3 回应后补新事实(B) ✅｜4 自然收束(D-closed) ✅｜5 已回应无新内容(C)不物化 ✅｜6 重提旧话题无新信息(C) ✅｜7 新切入点重开(B) ✅｜8 叫停剔除(D-stop) ✅｜9 同话题 prompt 只留一次 ✅｜10 不同话题不误并 ✅｜11 纯兴趣独立候选 ✅｜12 兴趣不伪造经历 ✅｜13 认知闸不变（eligibility_no_evidence）✅｜14 归属正确 ✅｜15 typing 挂起 ✅。

**全量回归**：M1 `test_social_expression` 15/15、M2 `test_social_m2` 20 场景、M2.1 `test_social_m21` 12/12（校准 3 处旧场景设定后）、`test_commit_p512`、`test_design_alignment_20261127` 9/9、`test_focus_subgraph_20261201` 12/12——全过。

**失败场景处理**：开发中出现 4 项失败——场景4（自然收束判定只看一条后续，改进为看≤3条）、场景7（"Haru 刚追问待回复"被误判无空间，补 B-open 子态）、场景9（测试未把 raw_dialog 文本放进 ctx，修正测试设定）、场景14（断言匹配串过宽，修正为精确用户原话）。均修正后复跑通过，无遗留失败。

---

## 七～八、生产部署

| 项 | 值 |
|---|---|
| 部署前 PID | 37744（M2.1 进程，20:05:35 起）→ 已用 `Stop-Process` 受控停止 |
| 部署后 PID | **33144** |
| 启动时间 | **2026-12-02 20:29:39** |
| 启动命令 | `E:\Miniforge.envs\Fascinator\python.exe -X utf8 app.py` |
| 服务状态 | 5000 监听、`curl /` = HTTP 200；图装配正常，0 traceback |
| 代码版本 | git `29244f6` + 工作区 M2.2 改动（未提交，与其他 agent 未提交工作并存，未覆盖） |
| 新代码加载证据 | 新种子带 `social_seed_response_state=B/state_sub=open` 写入 `data/runtime_graph.json`；日志 `[CC] 社交种子物化: SocialSeed_747a4faa812c (topic) 你最近又看到什么消息吗` |

部署边界：只停/启生产进程，未改模型/参数/Token/频率/NO_SPEAK 策略/认知证据闸；未删记忆、未清图；未伪造对话或投递。

---

## 九～十三、生产中的真实表现（观察窗口：20:29:39–20:51:00，约 22 分钟）

**必须明确：这是短窗口，只证明"机制在真实数据上跑起来了"，不能证明多小时稳定性。** 观察脚本持续每 10 分钟采快照（`observe_snapshots.txt` 已有 3 个稳定点：20:30 / 20:40 / 20:50），长期结论需数小时+真实会话后补。

| 检查项 | 实际结果 |
|---|---|
| 已回应旧话题是否反复产生候选 | **否**。真实数据中"我在克拉玛依上学"判为 C-short_reply_after_answer（score 0.203），不再被物化为种子；旧种子 `SocialSeed_3934605c9a6e` 保持 discarded。 |
| 用户继续交流后旧话题能否重新激活 | **机制已就位、受控测试通过**；真实窗口内尚未出现"用户回应后补充"的新会话样本（用户最后发言 12-01 12:09），故无生产重激活实证。 |
| 纯兴趣候选独立产生 | 受控 15-11 通过；真实窗口内未观测到新 interest 种子（`social_seed_gap_s=12h` 节流中）。 |
| Prompt 重复情况 | **已消除**。部署前同话题 4 次 → 部署后 L29/L30（对话原文真实的用户说+我回答过，属历史记录应保留）+ 社交段去重克拉玛依 0 次；新话题"你最近又看到什么消息"仅 1 次。 |
| 真实状态分布（200 条 chat_log 回放） | A=2、B=8、C=50、D=7（含 2 条叫停）——四态在真实数据上可区分。 |
| LLM 调用 / NO_SPEAK | 部署后新种子通过资格闸（`social_context_bar_met`）并真实进入 LLM：`express_output ... SocialSeed_747a4faa812c no_speak`（20:30:14）。22 分钟窗口 `express_eval` 152→174（+22 次）、`express_output` 22→24（+2）；全程 5 次输出全部 no_speak。 |
| 治理拦截 / 真实投递 | 窗口内 `audit_veto=2`、`leak_guard=1`（含部署前，窗口内 0 新增）；**M2.2 新种子 0 条真实投递**。认知通道同期照常 `eligibility_no_evidence` defer，未被去重误伤。 |

**分层结论（不混淆）**：受控测试通过 ✅ → 生产候选产生 ✅ → 生产资格通过 ✅ → 实际进入 LLM ✅ → LLM 选择表达 ❌（NO_SPEAK）→ 治理通过（无针对新种子的拦截）→ 真实投递 ❌。

---

## 十四、未解决问题与下一步

1. **观察窗口未达多小时**：本次实际覆盖 22 分钟（3 个稳定快照），不足以判断长期行为与"用户继续交流后重激活"的真实链路。观察脚本 `data/backups/social_m22_20261202/observe.sh` 仍每 10 分钟采一次快照（`observe_snapshots.txt`），建议持续数小时并覆盖至少一个真实用户会话后再下稳定性结论。
2. **LLM 仍倾向 NO_SPEAK**：新种子具备完整源流与去重的 prompt 后仍沉默。本阶段边界禁止改模型/NO_SPEAK 策略/频率，未动；这是"自然主动社交尚无真实投递证据"的核心缺口。
3. **真实重激活样本缺失**：用户 12-01 之后未再发言，B→重新提起的真实链路只能靠受控测试覆盖。
4. **A 态样本偏少**（真实回放 A=2，且是"好的/确实"这类一句话被当未回应）：短寒暄被判 A 的误判不影响候选（它们本就被 `_skip` 过滤），但若后续出现"用户提了实质话题但 Haru 因故未回"应能正确进 A——受控场景1 已覆盖。

---

## 三个独立结论

- **机制实现是否完成**：✅ 完成。话题回应状态 A/B/C/D、新交流空间识别、prompt 跨段去重均已实现并受控验证；兴趣独立与认知闸未受影响。
- **生产链路是否验证**：✅ 部分验证。新代码真实加载、状态字段真实入图、真实旧话题不再物化、新种子真实通过资格闸并进入 LLM；但观察窗口极短，长期稳定性未证实。
- **自然主动社交是否得到真实证据**：❌ 尚未。观察窗口内新种子被 LLM 判为 NO_SPEAK，0 条真实投递；受控成功不等于 Haru 已形成自然社交能力。不把"机制实现完成"表述为"已能自然社交"。
