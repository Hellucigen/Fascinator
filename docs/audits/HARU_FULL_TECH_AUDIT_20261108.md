# HARU_FULL_TECH_AUDIT_20261108.md
## 全量技术审计 + 项目文件夹整理报告

**日期**：2026-11-08 20:5x　**范围**：FAS（python 全仓）+ Charon（go）静态全检 + 管线接线审查 + 项目文件夹整理
**FAS 状态**：停止中（用户要求）；Charon：停止中；全程零生产触碰

---

## 一、语法与静态检查

| 检查 | 结果 |
|---|---|
| `compileall`（全仓 .py） | **0 错误** |
| pyflakes（主模块 72 条提示） | **未定义名 1 条 → 已修**（见 §二）；其余 71 条为 unused import/variable、f-string 无占位符等**风格级**（无行为影响，量大数据清理不划算，不逐条清） |
| go vet / go build（Charon 全仓） | **全绿**（P5.33 修复在位） |

## 二、管线断裂：抓到并修复一条真断链

### app.py `user_typing_provider` 断链（pyflakes undefined name 实锤）

```
cc 启动序列（app.py:1735 旧行）：cc.user_typing_provider = qq_channel.user_typing_active
但 qq_channel 到 app.py:2532 才 import/定义
→ NameError 被裸 except Exception: pass 吞掉
→ P0-3"用户打字挂起"provider 自上线从未挂上（日志 0 条佐证）
```

**已修**：挂接移至 qq_channel 装配之后（2534 行后），原位置留迁移注释；消费端（cc:4229）本就有缺失防御，挂接前后行为连续。修复后 pyflakes 全仓 **undefined name = 0**。

## 三、管线接线审查（孤儿/未接线机制）

| 机制 | 状态 |
|---|---|
| ExperienceReplay（离线经验重放） | **已接线**：`_replay_gate` 每空闲拍惰性建+调 gate（cc:3972）——非孤儿 |
| auto_knowledge_consolidation | capability_registry 登记、curiosity_engine 仅存兼容引用——**无实现**（沿用 P5.27 审计结论，巩固方向待研究） |
| note_interest | 生产者（defer 播种/探索）与消费者（`_defer_to_interest` mark_active）均在 ✓ |
| qq_channel | 3000 端口依赖 NapCat——**NapCat 未适配 54395，维持挂起**（P5.33 前置调查结论） |
| STS2 | 桥依赖游戏开着；欲望评估随 cc 恢复 ✓ |

## 四、冗余代码审查

- **死模块候选排查**：compound_phrase_handler / dialogue_decision / taskloop_host 均有 app.py 等引用——**无死模块**
- pyflakes 的 unused import/variable（71 条）：风格级散布，无行为影响；不建议一次性清理（diff 噪声大于收益），随自然修改逐步清
- legacy 日志：`logs/app_final.log` 等 P5.10 时代产物，保留归档不动

## 五、项目文件夹整理（已完成）

| 动作 | 明细 |
|---|---|
| 归档 | `E:\Project\charon_stdout/stderr.log` → `docs/audits/logs/`（P5.33 桥启动取证） |
| 清理 | `E:\Project\p527_replay\`（P5.27 沙箱残留，种子路径 bug 时重建）已删 |
| 清理 | `E:\Project\FAS-Companion\nul`（Windows 保留名残留文件）已删 |
| 归类 | `data/_probe.json`、`_inject_body.json`、`_audit_sample.json` → `data/debug/` |
| 结果 | **E:\Project 根只剩用户自己的目录**（Game/School_work/Tools/Nothing/PTCG/Practicum/qq-bot-runtime/ComfyUI-Studio/_Archive/Repositories/FAS-Companion） |

未触碰的用户目录：`Nothing/`、`qq-bot-runtime/`（疑似 QQ 机器人运行时但归属/内容未确认，**待你确认是否要整理**）。

## 六、仓库内现状（未动，仅登记）

- `backups/` 7 个快照目录（p523~p532 系列）——回滚资产，**建议加入 .gitignore**（未动你的 .gitignore）
- `logs/` 轮转链正常（runtime.log×6）
- data/debug/ 新增（本轮归类产物）

## 七、遗留技术债清单（已知、登记、未修——全部有报告追溯）

1. ~~defer 无退避~~ → 观察项（实际 CPU 影响小）
2. PTCG 填充幂等缺失（重复 node_added）→ 图膨胀触发时修
3. auto_knowledge_consolidation 无实现 → consolidation 研究方向
4. NapCat 适配 54395 → 挂起等官方（或换 LLOneBot/回退 QQ，P5.33 前置调查有三路线）
5. Charon 收养守卫已修（P5.33），**真实启动验证待 Charon 恢复时执行**
6. cc 循环异常无留痕问题：`_loop` 的 except 已落日志——但 AB-BA 那类**死锁**仍无自动取证（py-spy 手工法已留档）

**完成。停止，等待指令。**
