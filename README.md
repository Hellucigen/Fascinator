# Fascinator

<div align="center">

**扩散激活知识图谱 × 情境记忆 × 自主表达的桌面 AI 伙伴**

**Haru** 的认知引擎 —— 扩散激活知识图谱驱动她形成念头、攒出表达、
在授权时段自主探索。无框架 · Python + Flask

</div>

---

Fascinator 是一个"活"的系统：她有一条持续运转的认知循环——扩散激活的知识
图谱当大脑，情景记忆挂在时间链上，驱力/张力场决定她想做什么，表达闸门决定
她什么时候开口。用户不说话时她也在过日子：自己逛网页、攒课题、生成待验证
假设、在授权的时段自主探索。

## 研究定位

Fascinator 首先是一个**认知架构研究原型**，不是聊天机器人框架：把语义记忆、
情景记忆、程序性记忆、情绪、自我与行为倾向统一放进一张知识图谱，由**激活扩散**
这一机制驱动注意力聚焦、记忆召回、情绪反应、要不要说话与说什么。

语言层是临时借用的成熟方案（LLM / Ollama），**FAS 自有语言机制明确
NOT_IMPLEMENTED**；`prompt_templates.py` 中全仓唯一 persona 硬编码是
`FAS_IDENTITY`，无台词库、不预设说话风格。把「认知机制」与「语言实现」分开，
是为了让实验结论不被语言模型的能力波动污染。

**核心机制**
- 🧠 **万物皆图**：概念/经历/意图/驱力/假设全部是图节点，统一扩散激活调度
- ⏰ **时间链**：情景记忆锚定在"早于/晚于"双向时间链上，支持相对时间接地（"昨晚说啥了"能答上）
- 💬 **自主表达**：念头形成→证据资格→强度门槛→表达通道，主动找你说话而不是被动应答
- 🌙 **告别授权**："晚安，电脑不关你自己转转" → 她获得到天亮的自主探索许可
- 🎯 **满足语义**：调研过的课题兴趣水位下降、种子轮换，不重复啃同一个词
- 🖥 **双前端**：Charon 桌面端 Haru 陪伴模块（视觉小说式）+ 浏览器 companion.html

---

FAS（Fascinator）的 **Companion Track**：让系统现在就能陪用户聊天、记录经历、
在游戏里互动。这一层的语言实现是**临时借用**的成熟方案（云端 LLM / 本地 Ollama、
OCR、ASR 等），全部经适配器接入，可按
[Fascinator 接口指南](FAS-Cognitive/docs/FAS_INTERFACE_GUIDE.md)
逐个替换为 FAS 自建机制——替换语言方案不需要修改认知层。

依赖方向单向：本仓 → **FAS-Cognitive**（2026-10-16 起认知层已内嵌为本仓
`FAS-Cognitive/` 子目录；`app.py` 的 bootstrap 仍兼容旧的同级目录布局，
`FAS_COG_ROOT` 环境变量可覆盖）。
认知机制的实验状态以 `FAS-Cognitive/docs/COGNITIVE_MODULE_STATUS.md` 为准。

## 仓库结构

```
app.py                    Flask 服务与回合主管道（/api/nlp；迁移目标形态见
                          FAS-Cognitive/fas/companion/pipeline.py）
index.html → docs/legacy_frontend/  旧版图谱观测控制台（现挂 /console）
companion.html            陪伴 UI（精简/陪伴/认知观察三视图，浏览器版；
                          桌面主入口=Charon 的 Haru 模块）
FAS-Cognitive/qq_channel.py  QQ 通道（OneBot v11；默认封存 qq_enabled=false，
                          出站白名单硬锁，养号后可重开）
nlp_processor.py          LLM 编排（解析/生成/抽取三类后端）
llm_provider.py           语言网关：所有云端调用物理收口于 _create() 一处
ollama_backend.py         可选本地后端（默认关）
prompt_templates.py       任务模板（含 FAS_IDENTITY 身份声明——全仓唯一 persona
                          硬编码点；无台词库，不预设说话风格）
api_guard.py              HTTP 安全（回环免token / Origin 核验 / 执行写闸门）
chat_log.py 之外：chat_log_replay.py  对话日志与事故恢复工具
ear/                      听觉（FunASR Paraformer STT + emotion2vec + YAMNet）
eye/                      屏幕感知（RapidOCR + mss + YOLO）
vision/                   物体感知（SAM2 轮廓 + DINOv2/CLIP 嵌入 + FAISS）
scripts/ tests/           陪伴侧实验脚本与测试
data/llm_config.example.json  复制为 data/llm_config.json 填入你的 api_key
```

## 快速开始

```bash
pip install -r requirements.txt
cp data/llm_config.example.json data/llm_config.json   # 填入 api_key（文件不入库）
python app.py            # http://127.0.0.1:5000
pytest tests/ -q
```

## 证据与诚实台账

研究纪律：**代码存在 ≠ 实验验证成功**。所有机制在
[模块状态台账](FAS-Cognitive/docs/COGNITIVE_MODULE_STATUS.md) 中逐项标注
`validated` / `partially_validated` / `failed` / `untested` / `hypothesis`，
每条结论附证据路径；负结果与失败 run 原样保留。

| 方向 | 结论 | 证据 |
|---|---|---|
| 扩散机制（预注册证伪，663 runs，纯标准库参考实现） | H_join SUPPORTED（JCG>0 率 0.970；≥2 输入 r@1=MRR=1.0），H_noise REJECTED，H_topology SUPPORTED | `FAS-Cognitive/research_audit/MECHANISM_RESULTS.md` |
| 扩散增量价值（34,016 runs） | 主族 4/4 确认条件 ΔJCG<0，FAS 反超 B2 0/200；唯一例外是共享枢纽拓扑 30/30 vs 0/30 | `FAS-Cognitive/docs/COGNITIVE_MODULE_STATUS.md` |
| 标量调制（C-emo 剂量反应） | 激活总质量 49.8 / 52.5 / 57.4 单调，「禁用≡中性」；仅限标量 gain 通道 | `FAS-Cognitive/FAS_Research_Experiments/reports/FINAL_PAPER_EXPERIMENT_REPORT.md` |
| 记忆价值（A10 信标） | fas_full 20/20 vs llm_direct 0/20（p=2e-06）；目标修订/止损与 Hebbian F 通道为负结果 | `FAS-Cognitive/docs/COGNITIVE_MODULE_STATUS.md` |
| 声明审计 | 逐 claim 列「可引用 / 禁止引用 / 需带限定引用」，失败保留、5 seeds 确定性 raw run 全存档 | `FAS-Cognitive/FAS_Research_Experiments/reports/PAPER_CLAIM_AUDIT.md` |

## 活体运行快照

以下为生产实例 `logs/` 结构化遥测的**聚合统计**（采样窗口 2026-12-17 23:02 →
12-23 14:06；日志仅落在本机，不含对话正文与图谱内容；统一 schema
`ts / level / subsystem / event / msg / session_id / cycle_id / trace_id / data`）：

| 指标 | 实测 |
|---|---|
| 连续认知脉冲 | 6,208 次；单次耗时 p50 0.077s / p95 0.239s |
| 活体图谱 | 4,921 节点 / 10,747 边（semantic 253、episodic ~2,500、cognitive ~2,076、self 93） |
| 扩散动力学 | 每脉冲中位 active 137 → propagated 1,544，双向边 ~8,073 |
| 表达闸门 | 246 次评估：express 155 / defer 61 / suppress 31；主因 below_bar 41、duplicate_recent 23、inquiry_without_grounding 18；26 次审计中 6 次 veto、5 次 leak_guard |
| 神经调制 | 11,694 次事件（cortisol 4,526 / serotonin 2,580 / oxytocin 2,595 / dopamine 1,977） |
| 图变更 | 4,085 条（边与节点的增/改/删，见 `graph.jsonl`） |

「沉默」是合法输出：念头需经证据资格、去重、冷却与审计闸，高激活节点并不等于发言。
认知焦点的子图呈现与表达资格设计见
[认知循环设计](FAS-Cognitive/docs/cognitive_loop_unified.md)。

## 文档地图与开放问题

| 主题 | 入口 |
|---|---|
| 架构总览 | [完整机制版技术报告](docs/TECH_REPORT_2026-10-26.md) · [认知层技术报告](FAS-Cognitive/docs/技术报告_Fascinator.md) · [接口指南](FAS-Cognitive/docs/FAS_INTERFACE_GUIDE.md) |
| 认知机制 | [认知循环](FAS-Cognitive/docs/cognitive_loop_unified.md) · [激活模型](FAS-Cognitive/docs/activation_model.md) · [原初设想](FAS-Cognitive/docs/fas_original_vision.md) |
| 实验与审计 | [模块状态台账](FAS-Cognitive/docs/COGNITIVE_MODULE_STATUS.md) · [收尾实验总报告](FAS-Cognitive/FAS_Research_Experiments/reports/FINAL_PAPER_EXPERIMENT_REPORT.md) · [性能审计摘要](docs/audits/FAS_PERFORMANCE_EXECUTIVE_SUMMARY_20261129.md) |
| 理论坐标 | [认知研究参考文献（逐条核对 DOI）](docs/research/HARU_COGNITION_RESEARCH_BIBLIOGRAPHY.md) · [陪伴层报告](docs/COMPANION_REPORT.md) |

**仍开放的研究问题**（欢迎复现、证伪或合作）：

- 情绪唤醒 → 巩固加权：当前 Hebbian 边强化不看情绪激活，理论依据与缺口见参考文献库。
- 前瞻记忆（prospective memory）尚未实现；约 40% 边为「涉及」共现 fabric，治理方案未裁决。
- FAS 自有语言机制 NOT_IMPLEMENTED；扩散在表格闭包任务上的增量价值未获支持，边界条件待厘清。

MIT 许可；相关项目：[Charon](https://github.com/Hellucigen/Charon)（桌面终端）、
[Fascinator-Ear](https://github.com/Hellucigen/Fascinator-Ear)（听觉子系统）。

可选外部壳：**Charon / PersonalTerminal**（Go+Wails 桌面控制台）可托管本进程、
代理全部 `/api/*`，并经 Bridge(127.0.0.1:17734) 接收 FAS 推送
（utterance 事件/toast/日记）。下行通道已接线（2026-10-09）：
`FAS-Cognitive/fas/companion/charon_bridge.py` 由 app.py 装配，本仓部署默认开启
（`config.companion_charon_enabled=True`；Charon 未运行时投递仅告警不反压，
`FAS_CHARON=0` 或 PUT /api/config 可关）。主动/提问话语会在 Charon 前端弹气泡。

## 能力与扩展（全部默认关，开启需授权）

图谱以"一切皆图"记录她能做什么——每项能力是一个接 Self 的原子能力节点
（`capability_registry`），她能自述、可被语义召回。近期新增能力默认全部关闭，
关闭态与"从未接入"逐字节等价（零网络、零副作用、零计费，可从账本证伪）。

- **多模态感知**（`llm_provider` 网关，总闸 `multimodal_enabled` + 子闸）：
  视觉语义理解（看图表/界面，比 OCR 进一步）、音频理解、图文混合输入。
  复用现有 Qwen 凭证，无新依赖。
- **桌面操作**（`ui_desktop` + `click_policy` 三层白名单，总闸 `desktop_control_enabled`）：
  🟢 安全（白名单应用内语义点击/窗口操作）可自动，🟡 位置（像素点击）与
  🔴 敏感（非白名单 / 命中删除·付款·发送·登出等词 / 打字）**必须你在前端批准**。
  视觉定位点击闭环 `POST /api/desktop/locate_click` 结构性强制走待批——不存在无人
  复核的自动执行。fail-closed：判不了即拒。执行成功原子记一条 ACTION 经历进她的自我叙述。
- **插件协议**（`docs/PLUGINS.md`）：感知/事件插件（`POST /api/activate` 喂图）、
  生活活动插件（`data/activities_plugins/`）、技能插件（`data/skill_plugins/`，需授权）。
- **QQ 通道**（OneBot v11，`qq_enabled`）：白名单硬锁 + 同文去重 + 主动镜像只放行
  proactive；当前因风控养号封存中。
- **语音**：本地 kokoro-onnx TTS（日语双轨）、ear/ FunASR 中文 ASR + emotion2vec。

> ⚠️ 上述"能操作电脑/能上云"的能力默认一律关闭——她的默认状态是只读陪伴，
> 越界动作每一步都要你点头。这是有意为之，不是没做完。

## 缺件登记（临时占位，待补充选型）

| 缺件 | 现状 |
|---|---|
| STT 实时麦克风流 | ear/ 以文件/分段喂入为主，持续实时流待打磨 |
| 正式搜索 API | FAS-Cognitive/actions/web_search.py 为 HTML 抓取临时方案（已支撑回合内被动搜索 + 好奇驱动自发检索 `_curiosity_web_explorer`，带相关性闸与限速；`FAS_NO_SELF_SEARCH=1` 可关） |

## 隐私红线

`data/`（除 example）与 `logs/` 一律不入库：真实图谱、对话记录、内部状态、
LLM 密钥均只存本机。发布前经扫描闸门核查（个人标识词、密钥模式）。
