# FAS_DIGESTION_CI_INFANT_SURVIVAL_FIX_20261120.md
## digestion CI 婴儿期存活修复 · 实施报告

**日期**：2026-11-20　**性质**：源码修改 + 离线全生命周期测试（生产未重启，改动待部署）

---

## 一、根因与完整调用链（源码实证，非推断）

```
digestion._make_digestion_ci（出生）
  → TF.ensure → ferm["hold_until"] = 0.0   ← ★缺口①：出生无保护
  → cc._decay_intentions（每拍）
      ├ activation 每拍 ×0.90 衰减（无 damp_floor 下限：S_NEW=0.0）
      ├ 跌破 discard_below(0.10) → _TF.discard_hold(ea)
      │    └─ ACTIVE_HOLD 不含 S_NEW            ← ★缺口②：decay 托底不覆盖
      └─ stale_defer 判定（expression_defer_max_s 1800s）
           └─ hold_multiplier(S_NEW) = ×1        ← ★缺口③：stale 无延展
→ 12/12 digestion CI 全部 discarded（11-19 观察实锤）
```

**三缺口叠加**：新产生态（S_NEW）是 TF 保护矩阵里唯一的空白态——damp_floor=0、ACTIVE_HOLD 不含、stale ×1。修复全部对准这三个点。

## 二、修改文件与函数

| 文件 | 函数/位置 | 改动 |
|---|---|---|
| `FAS-Cognitive/digestion.py` | `_make_digestion_ci` | TF.ensure 后设 `hold_until = now + TF.HOLD_T`（ferm 层+ea 层双写）——**方案 A 出生存活窗** |
| `FAS-Cognitive/continuous_cognition.py` | `_is_duplicate_recent` 之前的 stale_defer 判定（cc:1294 区域） | hold 有效期内 `_maxw` 延展至 hold 结束（`_maxw = max(_maxw, hold_until - now)`）——**方案 B 最小点** |
| `FAS-Cognitive/thought_fermentation.py` | `ACTIVE_HOLD` 集合 | **加入 S_NEW**——decay 的 discard_hold 托底对新生 CI 生效 |

**方案 A+B 组合的理由**（任务书§四）：单靠 A（hold_until）只覆盖 ea 层 stale 判定与 TF.tick，**decay 的 discard_hold 路径仍因 ACTIVE_HOLD 不含 S_NEW 而不托底**——实测 ⑧ FAIL 证明了这一点，故 B 的三字符语义补全是必需的，非重复实施。

## 三、hold 的生命周期语义

- **出生**：hold_until = 出生时刻 + 7200s（TF.HOLD_T 现有常量，未造新参数）
- **窗口内**：decay 跌破 discard_below → 托底悬挂（activation 固定 0.10，不再衰减）；stale_defer 不出局
- **窗口内 TF.tick**：正常评估——delta 达标 → 状态机推进（new→dev→formed）+ 真发展续命（hold_until 顺延）
- **hold 过期**：discard_hold False → 恢复原衰减/stale 出局——**不买永生**
- **不覆盖既有 hold**：只在新 CI 出生路径写入；ensure 幂等（重复调用不改 hold_until，测试⑤）

## 四、修复前后行为差异

| 阶段 | 前 | 后 |
|---|---|---|
| 出生后数拍 | activation 1.0→衰减→0.10 以下出局 | 托底悬挂在 0.10，活满 2h 窗 |
| TF 首次有效轮转 | 大概率已出局，扫描扑空 | 窗内必在，正常评估 |
| 2h 无表达机会 | 已 discarded | hold 过期后才出局（给过公平窗口） |
| stale_defer | ×1 倍率 | ×1 倍率不变（但对 digestion CI 的场景语义已由出生窗覆盖） |

## 五、离线测试结果（test_digestion_ci_infant_survival.py 11/11）

全生命周期模拟时钟验证：①出生 hold 双层写入 ②hold 窗内 stale 不触发 ②b 2h 无新变化 stale 照常（hold 只护 decay 不护无料）③过期恢复 ④新 CI 单写路径（无缩短既有 hold 的路径）⑤ensure 幂等 ⑥普通 defer CI 不变 ⑦ TF.tick 窗内正常评估 ⑧discard_hold 窗内 True ⑨过期 False ⑩有限期（HOLD_T=7200 非 inf）。

## 六、对其他 CI 类型的影响

- **普通 defer CI（无 ferm）**：判定不变（测试⑥）✓
- **已有 hold 的 TF 管理念头**：S_DEV/WAIT/FORMED/REVISED 原有 ×4 倍率/damp_floor 不变 ✓
- **commitment**：不衰减出局的红线独立于本路径，未触碰 ✓
- 唯一行为变化面 = **S_NEW 态 + hold 有效期内**——恰好是本轮修复目标

## 七、尚未验证的风险

1. **hold 窗内的表达竞争**：digestion CI 存活 2h 会与其他 READY 候选竞争 argmax——实际表达频率需生产观察
2. **S_NEW 加入 ACTIVE_HOLD 对非 digestion 的其他新 CI 同样生效**（TC born 后即 S_NEW）——理论上它们也获得 2h 出生窗（行为面：公平；风险面：需观察）
3. 生产部署后需观察：digestion CI 存活数、进入表达的消化念头比例、有无 2h 后集中出局脉冲

## 八、部署建议

改动为源码级（digestion.py/thought_fermentation.py/continuous_cognition.py），**下次受控重启部署生效**。部署后观察点：`[Digestion]` 产出 CI 的存活时长（不再 12/12 discarded）、发酵 CI 进入表达的比例、`意图丢弃: Activity_digestion` 频率下降。

**修复完成。离线验证通过，生产部署待单独确认。**
