# 联网 browse 反刍与措辞根修（2026-10-29）

> 触发：她"一直在看特斯拉"，且把"扫到词条标题"讲成"我在读那篇讲巨头如何如何"。
> 结论：搜索是真的（`[WebSearch] bing 命中 4 条: 特斯拉`），但**只拿到标题+摘要、
> `read_page` 未成功→如实记为"没细读"**；她却在语言层把它升级成了读过内容——
> 轻量 confabulation。更要命的是"再搜一遍"会造一个 born>now 的新 browse 节点，
> 恰好把上一轮的反刍语义闸（11:13/11:14 连拦两次）用"有新证据"绕开（11:28 又发）。

## 三个真问题 → 三处通用修法（零硬编码/零在线 LLM 裁判）
- **A 联网 browse 缺同标题去重**（`activities.py` browse_beat 联网分支）：论坛
  browse 早已有"同 activity_browse 标题近窗不再重复"（`_forum_browse_run`），
  联网 browse 只排了种子（`_browse_seed` recent_seeds），**没排最终标题**→
  不同种子可达同一标题→重复入图 + 白 read_page。补上与论坛**同一机制**的
  标题去重：命中即"逛到旧货=扫兴"降权、**先 return**（不再 read_page、不再
  造节点）。
- **B browse 节点不该单独充当反刍逃逸阀的"新证据"**
  （`continuous_cognition._has_new_evidence`）：浏览经历节点 `kind=activity_browse*`
  在"是否带新原料"判定里被跳过——真·新发现由概念/事件/假设节点承载（首次
  发现语义也不像旧话，本就进不了语义闸）；只掐"再搜一遍造个新 browse 节点
  骗过反刍闸"这条。
- **C 措辞边界：看到标题/没细读 ≠ 读过正文**（`prompt_templates.py`）：在被动共享
  规则 `_EVIDENCE_TIME_RULES` 与主动表达 `PROACTIVE_EXPRESS` 的"区分材料性质"
  底线各补一句——浏览经历只支持"扫到过一个这名字的东西"，别转述页面内容、
  别编"它讲了怎样如何"，说出口的每处细节都要能在材料里找到出处。

## 验证
- `tests/test_browse_rumination_fix.py`（5/5，零 LLM/零网络）：B1 仅新 browse 节点
  不算新证据 / B2 真新仍解锁不误杀 / B3 纯 browse basis 不解锁 / A1·A2 联网
  browse 同标题去重已接线且先于 read_page。
- 回归零新失败：`test_activities` 稳定 15/17（失败项 A4/A8a 为既有 music
  MIN_GAP 计时项，与本次无关）；`test_stalled_browse` rc=0；rumination_gates
  12/12、express_pipeline 22、prompt_semantics 7/7、hormone_chain_matrix 84/84、
  modulation_targets 全过。
- FAS 重启单实例、启动无异常；历史积压 115 条"特斯拉"browse 节点保留（可追溯，
  不删），A 生效后不再新增同标题重复节点。

## 剩余
- 探索器反复选同一热点概念的"选题"层根因仍在（recent_seeds 是 4h 种子级排除；
  A 在记录层兜底）。若仍见同一主题高频重逛，下一步给 `_browse_seed` 加概念级
  近窗降权（与 A 同量级、通用）。
- browse 的 `read_page` 常失败（返回"没细读"）——是否给正文抓取加代理/退避，
  属另一议题，未动。
