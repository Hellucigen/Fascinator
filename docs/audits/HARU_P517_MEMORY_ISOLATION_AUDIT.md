# HARU_P517_MEMORY_ISOLATION_AUDIT.md
## 测试写入链路审查与隔离证明

**日期**：2026-11-07　**结论：隔离有效，生产记忆零污染。**

## 一、九条写入链路逐条审查（任务书 §二）

| # | 链路 | 生产写入点（源码） | 测试 harness 是否触及 | 隔离措施 |
|---|---|---|---|---|
| 1 | 对话后经历提取 | app.py:5931 `_auto_consolidate`（turn 层） | ✗ 未触及——harness 直调 `answer_question`，函数体内无提取调用（源码审查 1219-1700 无 extract/consolidate） | 不需要 |
| 2 | 情景记忆创建 | 同上漏斗 + `_wire_event_structure` | ✗ 同上 | 内存图替代 |
| 3 | 图谱节点/边写入 | `kg.add_node/add_edge`（全仓 202+ 调用点） | ✗ harness 用**独立 KnowledgeGraph 内存对象**，save=no-op | 物理隔离 |
| 4 | Hebbian/激活 | diffusion_engine `_hebbian`/`decay_step` | ✗ harness 不构建/启动 DiffusionEngine | 不需要 |
| 5 | 用户画像/关系 | self_model `update_user_relationship`（app:7289 process_turn） | ✗ 不 import app；不调 process_turn | 不需要 |
| 6 | 情绪/欲望/承诺/兴趣 | internal_state/commitment/curiosity（turn 层与 cc 循环） | ✗ harness 无 cc 实例（cc 在 app 装配） | 不需要 |
| 7 | living_ledger.json | activities `_internalize_found`→ActivityLedger | ✗ harness 不 import activities（E 组主动性测试走模型层，不走生活拍） | 不需要 |
| 8 | 主动探索/自搜记忆 | cc:1915 搜索概念节点（cc 循环内） | ✗ 无 cc 循环 | 不需要 |
| 9 | 对话日志→后续提取 | chat_log.record（app:7245）→ 下一轮 memory_draft | ⚠ **唯一真实接触面**：`_capture_prompt` 写 logs/prompt_capture.jsonl（nlp:1190 每次调用必写） | **FAS_PROMPT_CAPTURE=0 环境关断**（源码 nlp:64 支持全关）✓ |

## 二、import 副作用审查

- `nlp_processor`：模块级仅常量/正则/模板对象，**无实例化、无网络、无写盘**（第 41-229 行审计）✓
- `continuous_cognition`：模块级 `kg=engine=cc=0` 个实例化 ✓（全部在 app 装配段）
- `citation_ledger`/`prompt_templates`：纯函数/纯模板 ✓
- **不 import `app.py`**（P5.22 期间已实证 app 装配=加载生产图+启动线程+写盘，禁止）
- 已知绕行手段备案：`_capture_prompt` 异常全吞（nlp:96-99），关断失败也不会崩测试，只会静默——已在 harness 启动前设 env 并在测试后核对 capture 文件 mtime 未变

## 三、测试前后生产状态对照

| 项 | 测试前 | 测试后 |
|---|---|---|
| data/runtime_graph.json | 33,260,052 字节（11-06 12:14） | **未变**（测试进程从不持有该文件句柄） |
| data/chat_log.json | 生产对话 | **未变**（harness 不触 chat_log.py 的生产实例） |
| logs/prompt_capture.jsonl | FAS_PROMPT_CAPTURE=0 全程关断 | 零新增测试行 |
| data/faiss/ | 只读引用未重建 | 未变 |
| FAS 运行进程（33836→后续） | 与测试进程**完全无父子关系**（测试进程独立启动） | 未受影响 |

**污染风险结论：无。** 唯一理论路径（capture 日志）已关断；其余八条链路在 harness 架构上不可达。

## 四、残留风险（诚实）
1. harness 与生产共用 llm_secret.json（只读密钥）——密钥本身无泄露路径，但测试调用量计入了同一账号账单（本轮 62+12 次调用，成本约 0.1 元级）。
2. `logs/` 下测试进程理论上可写（logging disabled 缓解）——实测无新增测试日志行。
3. 场景材料中的假事实（"鱼冲下水槽""凌晨三点"）只存在于 harness 内存 dict，测试结束即销毁，**从未进入任何持久层**。
