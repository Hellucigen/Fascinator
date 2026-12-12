# HARU_P518_PENDING_CHANGES_AUDIT.md
## 七批未提交改动盘点与收口方案

**日期**：2026-11-07　**方法**：git status 全量 + 逐文件 diff 归属核查（本会话贯穿全程，归属清晰）

---

## 一、当前未提交全景

**FAS 仓库（main @ 29244f6）**——工作区 M 文件 22 个 = 用户 15 + 我方 7（部分文件两层混合）：

| 批 | 内容 | 文件 | 状态 |
|---|---|---|---|
| ① 统一材料 | 短问长问同材料路由 | app.py、nlp_processor.py（部分）、FAS-Cognitive/config.py（部分）、FAS-Cognitive/cognitive_complexity.py、tests/test_commit_p521.py | 代码✓测试✓已生效 |
| ② E3+I3 | 操作声称闸 + 便签双弹修复 | FAS-Cognitive/continuous_cognition.py、voice_io.py（部分重叠③）、tests/test_commit_p521.py | 同上 |
| ③ P1 | 主语滑移核 + I4 放行日志 + I5 capture 前移 | cc（重叠）、tests | 同上 |
| ④ P2 | observe 通道 + 自我定义记忆 + RIF 熔断 | FAS-Cognitive/self_graph.py、cc、tests | 同上 |
| ⑤ P5.22 四层 | L4+L1+L3+L2 | prompt_templates.py、nlp_processor.py、chat_log.py、cc、FAS-Cognitive/citation_ledger.py（新）、tests/test_commit_p522.py | 同上 |
| ⑥ 文档 | HARU_*.md 若干 + docs/ 迁移 | docs/、E:\Project 根 6 份待迁 | 独立可提 |
| ⑦ Charon | waitReady+SendNLP 守卫+Detach+注释 | Repositories/Charon：fascinator.go、app.go、build/bin 新 exe | Charon 仓库独立 |

**用户改动（15 文件，全程未碰）**：.gitignore、action_registry、config.py（部分——我在同文件追加了 qwen_model 键，混合）、diffusion_engine、experiment_mode、goal_path_bias、scripts×3、skills×2、speech_provenance、README、activities（混合：用户 global 修复 + 我方 M1/反例/观测）、kg_audit、play_sts2。

**混合文件（我方+用户同文件）**：`activities.py`（用户 hunk 已在 ea8ac36 分离时排除——复查确认当前工作区 activities 残留=用户 hunk ✓）、`config.py`（我加了 qwen_model 键+便签注释，用户改的是别处——**无行级冲突**）、`app.py`（我方+用户历史已提交部分，当前工作区 diff 纯我方 ✓）。

## 二、逐批检查（任务书 §七 五问）

1. **重复修复**：无（grep 交叉确认各 fix 唯一落点）。
2. **被覆盖的旧实现**：`_qwen_model()` 与 nlp 硬编码旧分支——已全量替换（5 处），无死代码残留；`llm_provider._DEFAULT_MODEL` 保留为注释化兜底（合法）。
3. **相互依赖**：①②③④⑤ 在 cc/app 上层层叠放，**无法干净拆分为独立 commit**（同文件多轮叠加）——拆分成本高于收益且易错。
4. **应独立提交的 bug 修复**：voice_io GPU ASR（独立功能，可单独一批）；citation_ledger.py（新模块，属⑤）。
5. **不再需要的实验性改动**：无（p519_assertion_redteam.py 保留为回归基线；model_ab 临时脚本在 $TEMP 未入仓）。

## 三、推荐提交顺序（4 个 commit，全部等用户最终批准）

```
C1  机器生命 P0+统一材料+E3+P1+P2+P5.22（FAS 全部代码与测试）
    —— 一个 commit：改动同根（真实运行验证循环），文件高度交织，
       拆分需逐 hunk 手术且历史价值有限；commit message 内分节说明。
    文件：app.py、nlp_processor.py、chat_log.py、voice_io.py、
          FAS-Cognitive/{continuous_cognition,self_model,config,qq_channel,
          reflection_engine,self_graph,cognitive_complexity,
          citation_ledger(新)}.py、prompt_templates.py、activities.py
          （⚠ 仅我方 hunk——需 add -p 分离用户 _sts2_exp_path hunk，
            方法同 ea8ac36 先例：patch 过滤后 --cached 应用）
          tests/{test_commit_p521,p522,machine_life_p0,p514b,p518,
          p517_stress_harness}.py
    排除：用户 15 文件 + speech_provenance.py

C2  Charon 就绪等待+退出不杀+预热人话
    文件：Repositories/Charon/{backend/modules/fascinator.go, app.go,
          build/bin/PersonalTerminal.exe}
    （Charon 是独立 git 仓库？——需确认：若非 git 管理则跳过 commit，
      仅保留文件；实施时验证）

C3  文档批一：docs/ 下既有研究/审计文档（已在 ea8ac36 提过部分，
    本批=P5.18 四份 + IMPLEMENTATION 报告 + E:\Project 根 6 份迁入）

C4  文档批二：P5.17 四份（压测/隔离/Charon 验证/修复提案）+ P5.20 四份迁入 docs/
```

**注意（诚实）**：① activities.py 的用户 hunk 分离操作与 ea8ac36 同法但需重做（工作区又叠加了我方新改动）——操作前我会先做 dry-run 确认分离边界；② 任何一步发现分离不干净即停该文件、汇报，不强行。

## 四、Charon 遗留：桌面实测步骤（整理定稿）

1. `curl http://127.0.0.1:5000/api/graph` → 确认后端健康（当前 200）；
2. 双击 `E:\Project\Repositories\Charon\启动 PersonalTerminal.vbs`（新 exe）；
3. Charon 窗口应显示已连接（收养运行中的后端，不重复启动）——python 进程数应保持 1；
4. 关闭 Charon 窗口 → **30 秒后** `curl http://127.0.0.1:5000/api/graph` 仍应 200（不杀验证）；
5. 重新双击 vbs → 自动重连（TryAdopt）；
6. 全程不手动杀 python。

## 五、结论

- 七批=四批 FAS 代码+测试（合并为 C1）+ Charon 源码（C2）+ 两批文档（C3/C4）；
- 无重复修复、无死代码、无不再需要的实验改动；
- 唯一操作风险=activities.py 的 hunk 分离，已有成熟先例与 dry-run 流程。
**全部等用户最终批准后执行，本轮不动。**
