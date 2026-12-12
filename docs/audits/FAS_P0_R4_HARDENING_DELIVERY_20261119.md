# FAS_P0_R4_HARDENING_DELIVERY_20261119.md
## 管理写入面收口 + R4 吞错留痕治理 · 一次性交付报告

**日期**：2026-11-19　**性质**：源码修改 + 离线测试（生产实例未重启——改动待下次部署）
**边界遵守**：A/B/C 层全部机制、P5.38、personality_seed、prompt 模板、生产数据零触碰；零 Git 操作、零真实 LLM

---

## 一、P0.2 管理写入面收口（app.py）

**11 处新挂 `_admin_guard`**（复用 api token 体系/hmac/fail-closed/审计——零新机制）：

| 端点 | 类别 | 收紧理由 |
|---|---|---|
| /api/autonomy/stop | W3 | 内部即 set_mode("off")——与已保护的 mode 完全同效，**旁路封堵** |
| /api/autonomy/pause、resume、step | W2/W3 | 同族同规格 |
| /api/autonomy/goals（POST+DELETE） | W2 | 自主目标管理 |
| /api/activate/reset | **认知场整体熄灭**（复核确认非"内存计数"） | 管理操作 |
| /api/packs/reload、enable、disable | W4 | 与已保护的 delete/import 同族对称 |
| /api/learning/import | **W1 批量图谱写入** | 端点公开可绕"人工审核"流程（API 调用即达）——纳入守卫 |

**/api/learning/import 最终判定**：端点本身公开可 POST——"前端人工审核前置"不可在服务端证明 → **纳入守卫**（按任务书"API 调用能绕过人工审核则直接纳入"）。

**管理写面终态**：11+6=**17 端点受守卫**；剩余无守卫写端点均为 Level 0 交互（/api/nlp、普通图谱 CRUD 单项、语音/设备接口、W2 调制直调——后者登记下轮可收）。

## 二、Token 测试补充（P0.2 2.3）

**抽取**：`_resolved_api_token` 三级逻辑抽为 `config_store.resolve_api_token(config_dict, env_value, token_path)` **纯函数**——生产路径薄调用（真用测试过的代码）。

**7 场景测试**（test_r4_state_observability.py ④ 组，tmpdir 隔离）：
1. config 热键优先 ✓ 2. env 次之 ✓ 3. 文件兜底 ✓ 4. 三层全空→空串（guard fail-closed 依赖）✓

**覆盖缺口补齐**：三级来源优先级、回退行为——原缺口已闭合（原"配置源异常拒绝"由 resolve 的 try/except 回落+guard 空 expected 拒绝组合覆盖，语义等价）。

## 三、R4 吞错分类与治理

**分类统计**（393 处中与本任务范围相关的核心层）：
- activities.py 50 处无日志吞错（A 类集中地）——已治理最高价值 2 处
- thought_fermentation.py 0 处 ✓（并行实现质量好）
- digestion.py 已在前轮治理（sort 案+error 可见化）✓

**实际修改**（A 类：状态写入失败可观测）：

| 位置 | 前 | 后 |
|---|---|---|
| `activities._save_state`（activities_state 唯一持久化写点） | `except OSError: pass`——**失败静默**（novelty/ferm/launch_fails 悄悄归零） | logger.error + exc_info（tmp+replace 原子语义保留，主路不炸） |
| `activities._load_state` | 失败回落空态**无日志**（首次 save 会悄悄覆盖旧状态） | logger.error 留痕（回落语义保留） |

**B 类抽查（认知图写入）**：`_stamp_shared` 的 except 为时间解析容错（D 类 ✓）；`note_delivery`/`_note_experience` **零 except**——失败上抛=不伪装 ✓ 无需修改。

**保留静默降级**（D 类，确认不影响状态正确性）：curiosity/attention 种子判定、统计 boost、UI 辅助类——按任务书"不为可选功能加繁琐日志"。

## 四、测试结果（全绿）

| 套件 | 结果 |
|---|---|
| test_config_security | 16/16 |
| test_admin_guard | 7/7（含六端点静态覆盖断言） |
| test_r4_state_observability（新） | **7/7**（①②③④ 组） |
| test_digestion | 13/13 |
| test_supply_expansion | 6/6 |
| test_metarumination_hotgap | 8/8 |
| test_user_echo_repeat | 5/5 |
| test_selfcitation_telemetry | 8/8 |
| test_full_audit_scenarios | 6/6 |
| test_expression_lifecycle_sim | 20/20 |
| test_alias_repetition | 5 断言全过 |
| test_express_pipeline | 24/24 |
| hub_attribution + stalled_browse | 5+10 |
| pyflakes（5 文件） | 0 undefined |

已知环境伪影（A8a/B4）按基线记录保留，未触碰。**新增失败零个**。

## 五、状态分级

- **已修改并通过测试**：P0.2 十一处守卫、Token 纯函数抽取与薄调用、R4 两处 A 类治理、测试 3 个
- **已分类保留**：D 类容错（约 350 处）、W2 调制端点（低危登记）
- **尚未生产验证**：新守卫与审计的实际触发（需下次启动后自然流量）——**本轮按边界未重启生产**（改动在工作区）

## 六、生产部署建议

1. **下次重启即全部生效**（守卫/Token/R4 治理均为源码层）
2. token 建议：创建 `data/api_token.json`（随机串）——**未配置时管理写全拒**（当前生产即此状态，最安全）；配置后你可持 token 做管理操作
3. 观察点：启动后 `[Security]`/`config_security` 日志、`[Digestion]` 发酵首跑、activities_state 的 ERROR（若有=磁盘问题早发现）

## 七、风险与未完成

- 98-11=87 个 Level 0 端点仍对本机开放（Level 0 语义保留——对话/认知交互不受影响是设计）
- 393 处吞错的 D 类存量未动（按任务书"分类保留"）
- management token 明文存放（本机互信边界，同前）
