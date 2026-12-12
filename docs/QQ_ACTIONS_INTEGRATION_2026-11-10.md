# QQ Action System 集成交付报告（2026-11-10）

> 范围：NapCat QQ 动作框架 → FAS 认知体系完整接入。全程离线验证（mock OneBot），
> 未启动 FAS/Haru，未连接真实 QQ，所有闸门保持默认关闭。

## 1. 实际完成的功能

**统一执行基础设施**（actions/qq_actions.py 重写）：
- 三层闸门（qq_enabled → qq_actions_enabled → qq_actions_allow），默认全关=blocked，零网络零副作用
- 结果三级分级：`blocked` / `failed` / `accepted`（=napcat 受理；**不虚构"已送达"**）
- 冷却机制：按（动作,目标）键，默认值随风险分级（poke 30min/点赞签到 12h/其余 10s-5min），
  可用 `qq_action_cooldown_overrides` 覆盖；**持久化到 data/qq_action_cooldown.json**（重启不清零，
  防 12h 级冷却被重启绕过造成重复副作用）
- 去重：同参数 120s 窗口拒发（副作用动作）；失败/超时**不自动重试**（查询类 msg_history 例外，1 次）
- 每动作独立参数校验（见 §2）；目标缺省裁决：主人号 → 默认目标，彻底缺失=不猜、如实拒绝

## 2. 每个 QQ 动作的最终状态

| 动作 | 实现 | 离线验证 | 真实环境 | 备注 |
|---|---|---|---|---|
| send_sticker | ✅ | ✅ | ❌ | 本地路径/URL/base64/dataURI 三态判别；扩展名/大小/存在性校验；gif 走同一 image 段 |
| send_face | ✅ | ✅ | ❌ | face_id 正整数校验；编号表待真实环境核对 |
| poke | ✅ | ✅ | ❌ | 好友 /send_poke、群内 /group_poke 分离；冷却 30min/人（持久化） |
| msg_emoji_like | ✅ | ✅ | ❌ | message_id+emoji_id+set（贴/取消）；去重窗口 |
| send_like | ✅ | ✅ | ❌ | times 1..10（显式 0 拒绝）；冷却 12h（持久化） |
| online_status | ✅ | ✅ 结构 | ❌ | 枚举 set_online_status 与自定义 set_diy_online_status 分路；**枚举取值需真实环境核对** |
| input_status | ✅ | ✅ | ❌ | 出站方向指示；与 user_typing_active（入站判定）无回路（已分析） |
| group_sign | ✅ | ✅ | ❌ | group_id 必填；冷却 12h |
| upload_file | ✅ | ✅ | ❌ | 本地存在性+大小上限（qq_upload_max_mb）+文件名消毒 |
| msg_history | ✅ | ✅ | ❌ | 分页游标+count 夹取(≤20)+非文本段压占位；查询类允许 1 次重试；**消息内容永不落图** |
| ai_record | ✅ | ✅ | ❌ | 两步（取语音 URL→群发 record 段）；**仅群聊，私聊如实拒绝**（napcat 无私聊接口） |
| create_collection | ✅ 结构 | ✅ 结构 | ❌ | 参数结构待真实环境核对（spec 内已标注） |
| zone_post | ❌ 缺口 | — | — | napcat 无 Qzone 接口（官方清单两次核实）；节点保持 missing，永远 blocked，不伪造 |

## 3. 图谱节点与关系

- 13 个能力节点（`qq_*`，12 developing + 1 missing）经 capability_registry 注册，
  由 `_sync_to_graph` 落图为 `能力_*` 节点：`self_capability=True`（语义可召回）、
  `Self -[能 0.7]→` 接线、`type=capability`（统一 Capability 层）、口语 aliases（表情包/戳一戳/点赞…）
- `sync_qq_capabilities_to_graph()`（app.py 启动调用）给节点补动作结构属性：
  `qq_action_id / qq_risk / qq_cooldown_s / qq_endpoint / qq_params_doc / qq_executor`
- 6 个动作概念（QQ_POKE / QQ_SEND_LIKE / QQ_SEND_STICKER / QQ_SET_STATUS /
  QQ_MSG_HISTORY / QQ_GROUP_SIGN）入 action_concepts：概念节点（引擎内部）+ 表达方式边 +
  `Self -[能]→`，经 `resolve_desktop_intents`（domain 超集）产生 Action Intent
- 概念节点与能力节点**保持分立**（复用会覆盖 type=capability），与"网络搜索能力节点+SEARCH 概念"同构

## 4. 与 FAS Action 管线的集成

用户显式命令路径端到端：
```
"戳戳我" → action_resolver（否定优先/命令性证据闸/fast pattern）
        → Action Intent（QQ_POKE）
        → app.py 消费块 2a-pre.4c：点亮 能力_戳一戳（activation+3.0, mark_active）
        → qq_channel.send_action("poke") → QQActionExecutor（闸门/校验/冷却/去重）
        → napcat HTTP（分级结果）
        → record_qq_action_trace：QQ动作记录_* 节点 + [执行 0.9]→能力_* 边
          + qq_last_result 回填能力节点
        → 留痕节点进 topk 召回（结果自动进入回答生成的认知上下文）
        → response_data["qq_action"]（前端可见）+ 强制走回答生成
```
复用既有机制：resolver 全套（否定/证据闸/语义召回）、图留痕（同 搜索记录/文件操作记录 约定）、
capability_registry 注册与同步、执行器模式（同 web_search.py/file_action.py：模块=纯执行器，决策在图管线）。

## 5. 认知反馈

- 结果分级诚实语义贯穿：`describe_qq_result()` 产出"已提交给 QQ（送达情况以 QQ 为准）"级别措辞
- Evidence-Weighted 写回：只有真实到达执行面的动作（accepted/failed）留痕入图；
  blocked=零事件零痕迹（关闭态与从未接入等价，账本可证伪）
- msg_history 消息**内容不落图**（读取与记忆写入分离，写入由 FAS 既有机制决定）——留痕只存 count 元数据
- 能力节点携带 `qq_last_result`（她可解释"我上次做没做成"）

## 6. 安全闸门

- 三层闸门默认关；`zone_post` 三层全开仍硬拒（`unsupported_no_napcat_api`）
- 冷却持久化（防重启绕过）；去重窗口；参数校验前置；15s 超时；失败计入 stats 且**不盲目重试**
- 风控警告写入 config 注释与模块头：封存养号期内不得开启动作层

## 7. 测试与回归

- **test_qq_actions.py：22 项**（3 次全量稳定通过）——闸门矩阵/参数校验全集/冷却（含持久化回环）/
  去重/mock OneBot 端到端（含 token 认证、消息段组装、两步动作、拒绝解析）/留痕与隐私/图充实幂等/
  resolver 命中、否定拒绝、叙事误触发防线/通道出口懒加载与热配置
- 根 tests/：**99 passed**；FAS-Cognitive 全套：**297 passed + 3 failed**（3 个失败经 git stash 基线验证
  为预存问题：test_express_gate_decoupling 1 + test_express_grounding 2，与本轮改动无关）
- 全部 py_compile 通过

## 8. 尚未完成的功能及原因

1. **自主激活执行**（spreading activation 点亮能力节点 → 自主执行）：FAS 的
   `execution_method: "tool"` 通道**只有 schema 声明、无消费方**（本轮核实）——这是 FAS 行动系统的
   预存缺口。QQ 能力节点已在图上可被扩散点亮，但点亮→执行的"裁判"需要 drive/竞技场侧接入。
   刻意不补：哪些驱力有权触发真实 QQ 侧副作用是设计决策（风控代价），且任务书禁止私造 if-else 决策器。
2. **真实环境验证**：全部测试为离线 mock。待 QQ 通道解封后需核对：online_status 枚举值、
   face_id 编号表、create_collection 参数结构、get_friend_msg_history 响应形状。
3. **表情包素材库**：send_sticker 已可发指定图片，但"发个表情包"（无 file 参数）目前如实拒绝
   （invalid_params:empty_file）——需要先接入素材来源（她的图库/表情收藏）才能语义完整。

## 9. 修改文件清单

| 文件 | 改动 |
|---|---|
| `FAS-Cognitive/actions/qq_actions.py` | 重写：完整执行器+规格表+冷却持久化+能力注册/充实/留痕 |
| `FAS-Cognitive/action_concepts.py` | +6 个 QQ 域 ActionConcept + 6 个 fast pattern |
| `FAS-Cognitive/qq_channel.py` | +`send_action()` 统一出口（执行器懒加载；send() 未动） |
| `FAS-Cognitive/config.py` | +4 键：qq_actions_enabled / qq_actions_allow / qq_action_cooldown_overrides / qq_upload_max_mb |
| `app.py` | +能力注册钩子（qq_channel 装配后）+图充实调用（sync_all_to_graph 后）+管线消费块 2a-pre.4c +强制回答条件 +response_data |
| `FAS-Cognitive/tests/test_qq_actions.py` | 重写：22 项离线测试 |

## 10. 需要后续人工操作

1. 通道解封后：小范围开启 `qq_actions_enabled`+`qq_actions_allow`（建议从 send_face/msg_emoji_like 低风险起），
   核对 §8.2 的四项真实环境参数
2. 决定自主激活路径的授权边界（哪些驱力可触发 QQ 副作用）后，在 FAS 行动系统侧接 tool 通道消费方
3. 表情包素材来源接入后，补 send_sticker 的自动选图
