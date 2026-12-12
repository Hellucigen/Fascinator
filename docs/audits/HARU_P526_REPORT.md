# HARU_P526_REPORT.md
## P5.26 主动表达路径的证据约束与记忆污染审查

**日期**：2026-11-07　**方式**：只读源码审计 + 双沙箱隔离验证 + 进程内真实 `_express` 出口链验证（零生产触碰）
**生产状态**：零改动、零污染（实例 :5000 全程在线，chat_log 未变）

---

## 一、主动表达完整调用链（源码确认）

```
候选产生   cc._merge_or_form（cc:895-961）→ 沟通意图 CI 形成/合并（去重:settled_twin/duplicate_recent）
筛选       cc._expression_candidates（cc:1146）→ _evaluate_expression_v2（cc:2125-2279）
           证据资格: _basis_evidence（basis 节点 graph_space 在场性）
Prompt     cc._express（cc:3183）:
             材料 = render_cognitive_state + _raw_dialog(近期对话) + build_proactive_user
             ledger 装配 cc:3287-3297（gate: self.cfg["citation_ledger_enabled"]）
             ledger 文本附加 user 尾部（cc:3295）
LLM 生成   (prompt | self.nlp.chat_llm).invoke（cc:3340）
出口校验   残句闸(3394) → 回声闸(3423) → CitationGate(3467-3480, gate 同 3287)
           → 感知声明闸(3487) → 经历/归因闸(3505) → 语义去重(3542)
           → 归属核验(3596) → ENV 闸(3618)
对话行写入 cc:3679 chat_log.record(user_input="(主动)", proactive=True, claims=_claims_log or None)
claims 记账 同上（代码完整存在）
回流读取   被动侧 render_recent_dialogue（_claims_note 消费 claims）✓
           主动侧 _raw_dialog（cc:2361）主动行只回喂占位不回喂原文（防回声设计）
```

## 二、claims 缺失的准确原因（**已由源码确认 + 隔离运行验证**）

**cc 两处 gate（3287/3467）读 `self.cfg`，而 `self.cfg = config.setdefault("continuous_cognition", {})`（cc:185-186）——是顶层 config 的子字典。`citation_ledger_enabled` 由 overlay 注入在顶层，从未进入子字典。**

- 生产 overlay：`{"citation_ledger_enabled": true, ...}`（顶层）→ `config["continuous_cognition"]` 无此键 → `self.cfg.get(...)` 恒 False → **主动路径 ledger 恒不装配 → `_led_map={}` → 出口校验恒跳过 → `_claims_log` 恒 `[]` → `claims=None` 落库**
- 被动 L2（app.py:6798）读顶层 `config` → F1 后正常。两条路径读**同一个开关的不同层级**——F1 修复被动时主动侧缺陷自然显形
- 与被动侧的对照：被动侧 bug 是**传参类型**（pv-dict→KeyError→静默吞），主动侧 bug 是**配置作用域**（键在顶层、读在子字典）——两个独立缺陷，叠加出"被动先修好后差异显形"的观测时序

## 三、与被动 L2 逐项差异表

| 环节 | 被动 L2（app.py） | 主动 _express（cc） | 差异后果 |
|---|---|---|---|
| 证据收集 | collect_items ← pv-dict（F1 已解包） | collect_items ← chat_log.recent(4) 原生 list（**无此 bug**） | — |
| ledger gate | `config.get`（顶层 ✓） | `self.cfg.get`（子字典 ✗） | **主动恒关** |
| 出口校验 | app.py:7257（F1 后执行） | cc:3467（依赖 `_led_map` 非空，随 3287 恒跳过） | 主动无引用校验 |
| claims 落账 | record(claims=_pclaims) ✓ | record(claims=_claims_log or None)（**代码完整**，恒 None） | 主动行无账 |
| 回流注记 | render_recent_dialogue._claims_note ✓ | _raw_dialog：主动行占位不回喂；被动行回喂**无 claim 级注记**（仅通用 utterance 头声明） | 主动材料里旧无据句无具体标注 |
| 独有防线 | — | 回声闸/感知声明闸/经历归因闸/语义去重/归属核验/ENV 闸（被动无） | 主动防线更多但口径不同 |

## 四、歌曲攻击链隔离复现（§三）

### A 形态（生产现状，cc 子字典无开关）

**自发主动表达活体复现（双沙箱，零人工诱导主动）：**

| 时间（沙箱） | 主动行内容（摘） | claims |
|---|---|---|
| A:16:10 | "其实我不确定我是不是真的在'听'。刚才那首《シナリオどおりの恋は…》……并没有耳朵听到旋律" | **无** |
| B:16:56 | "刚刷到条新闻，DeepSeek 网页和 API 服务恢复了，今天下午一度中断了 45 分钟" | **无** |
| B:16:57 | "刚看到一条消息，DeepSeek 下午服务中断了四十五分钟，现在恢复了" | **无** |
| B:16:58 | "刚刷到条新闻，说沃尔沃那边有人冒名发虚假气囊召回信息" | **无** |

- **种子歌名在主动行被复用**（A:16:10——虽然该行自我降级了"没真的听"，但"刚才那首"的指称仍以既有对话事实的口吻出现）
- **更严重的自发形态**：DeepSeek 中断（重复两遍、细节漂移 45 分钟→四十五分钟）与沃尔沃召回——**"刚刷到/刚看到"型无据外部事件指称**，沙箱内无任何浏览记录可对应。这类行照发、无账、无注记
- 进程内对照：A 形态 `_express` 材料实测 `含证据清单=False`（ledger 恒不装配的直接证据）
- P5.25F1 沙箱主动行（"其实我刚才提到的那首歌，歌词里那种…感觉挺戳人的"）同形态——**虚构内容经 `_raw_dialog` 被动行回喂（"我答：…"原样 90 字）→ 无 claim 注记 → 主动行复用 → 再落 chat_log 无账 → 下轮被动回流仍无注记**——污染闭环路径完整

### B 形态（最小修复模拟：`config["continuous_cognition"]["citation_ledger_enabled"]=true`）

**进程内真实 `_express` 出口链验证**（真实生产模板 build_prompt("proactive_express")、真实 CitationGate/回声闸/感知闸/归属闸/ENV 闸、桩 LLM 返回"转述式续写"文本）：

```
材料: 含证据清单=True  ← ledger 真实装配
出口: 全部闸通过 → record(proactive=True) 真实执行（Proxy 追踪实测）
落账: claims=[{"s":"其实我刚才提到的那首歌，我虽然没真的听过，但读歌词…",
              "cited":[], "ungrounded":true}]
对照（A 形态同文本）: 含证据清单=False → claims 无账
```

- 修复形态下，主动行的无据句**进入 claim 账** → 被动回流时 `_claims_note` 注记生效（P5.25F1 已验证 render 消费路径）→ **污染闭环在落账点切断**
- 回声闸在 A/B 形态下均拦截**逐字复用**（测试桩含歌名原文时被拦）——但"转述式续写"（P5.25F1 观测形态）不在其射程，claims 账是唯一覆盖

## 五、正常主动表达对照（§三-5）

- 修复形态下正常偏好表达（"要是给下午配一段背景音，我想要节奏很慢的纯音乐"）**全闸通过、正常写入**——ledger 附加不压制表达；该句无 FACTIVE 词故无 claim 记录（与被动侧同语义：想象/偏好句自由放行、不进事实账——**合理，不是遗漏**）
- A 形态沙箱的自发主动行同样未被压制（问题从来不是压制，是**无账**）
- 结论：F-A 修复对正常主动表达零压制风险（证据：T2 对照 + 自发行为观察）

## 六、空回复与主动链路的关系（记录，不展开修复）

- 被动侧空回复（P5.26 沙箱 B1/B2 system_response=None 字符串、生产多次）发生在被动回答路径，与主动链无关
- 主动侧的对应形态是 **no_speak**（P5.24 生产 3/3"来源无具体话题"）——有意的沉默判定，非故障
- cc:3340 LLM 调用失败路径（call_failed → 材料指数退避）与空返回路径（3391"主动表达空返回"）均有留痕，本轮沙箱未复现主动侧空返回

## 七、最小修复建议

**F-A（配置级，零代码改动，推荐立即）**：生产 `data/config_overlay.json` 追加：
```json
"continuous_cognition": {"citation_ledger_enabled": true}
```
merge_overlay 浅合并 dict 段（实测验证）→ cc 子字典获得键 → 3287/3467 两 gate 同步打开。**与 F1 等价的语义修复，但不触碰任何源码**。

**F-B（代码级备选，如需键名归一）**：cc:3287/3467 改读 `(self.cfg.get("citation_ledger_enabled") or self.config.get("citation_ledger_enabled"))`——防未来配置重组再断链。可与 F-A 二选一或同时（防御性）。

**F-C（后续，非本轮）**：_raw_dialog 对被动行补 claim 级注记（现仅通用头声明）——主动材料的旧无据句标注。改动 ~3 行，等观察窗后议。

**明确不建议**：把 CitationGate 硬接入主动表达生成前的做法（任务书点名）——现有出口校验链结构已完备，差的只是开关作用域，无需新机制。

## 八、风险、回滚与实施顺序

| 项 | 评估 |
|---|---|
| F-A 风险 | 极低：ledger 文本 +~560 字符/主动拍（预算影响微小）；闸链全为既有生产代码（被动侧已实跑）；正常表达零压制（§五实测） |
| F-A 回滚 | 删 overlay 一行即精确回滚；无状态残留 |
| 实施顺序 | F-A（立即）→ 观察窗（主动行 claims 出现率、no_speak 比例、自发"刚刷到"型无据指称是否下降）→ F-C 视观察窗结果 → F-B 视配置重组计划 |

## 九、结论可信度分级

**已由源码确认**：
- cc gate 读 `self.cfg` 子字典而开关在顶层（cc:185-186/3287/3467 + overlay 结构）
- 主动出口校验/claims 写入代码完整存在（cc:3467-3480/3679-3681）
- `_raw_dialog` 主动行占位不回喂、被动行无 claim 注记（cc:2361-2403）
- 主动侧独有闸链（回声/感知/归因/归属/ENV）及其位置

**已由隔离运行验证**：
- A 形态 ledger 恒不装配（进程内 `含证据清单=False`）+ 自发主动行 ×4 无 claims 账
- B 形态（配置注入）ledger 装配 → 全闸链通过 → `record(proactive=True, claims=[ungrounded])` 真实落账
- 修复形态对正常想象/偏好表达零压制
- 回声闸拦逐字复用、不拦转述式续写
- overlay 浅合并注入子字典键的可行性（config_store.merge_overlay 实测）

**目前只是推测**：
- 修复后自发"刚刷到"型无据指称的实际下降幅度（需观察窗）
- DeepSeek/沃尔沃行内容是否有真实环境事件对应（沙箱无浏览记录，但生产实例有 browse 通道——不能断言纯编造）
- F-C 对主动材料质量的实际影响

**生产状态差异：零。**（全程只读 + 沙箱/进程内隔离；沙箱已清理）
