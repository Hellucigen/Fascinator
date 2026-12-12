# FAS_ADMIN_WRITE_SURFACE_REAUDIT_20261119.md
## 管理写入面复核（只读）

**日期**：2026-11-19　**性质**：对 FAS_EXTERNAL_WRITE_SURFACE_HARDENING_20261119 的只读复核
**方法**：全路由提取脚本（190 路由→函数体→守卫特征扫描）+ 关键端点实现重读 + 生产审计日志核对

---

## 1. Flask 路由完整性

**190 路由 / 104 写端点**的全量守卫特征扫描（脚本逐一提取函数体判定）：

| 覆盖状态 | 数量 | 明细 |
|---|---|---|
| **已挂 _admin_guard** | 6 | pc_autonomy、autonomy/mode、internal/reset、chat/log/clear、packs/delete、packs/import |
| **exec-guard（execution 代码注入闸）** | 3 | /api/nodes POST/PUT、/api/search/<id> PUT（execution 字段双闸：allow_api_execution_write + 回环） |
| **cfg-guard（D 层 guard_config_write）** | 1 | PUT /api/config |
| **无守卫写端点** | **94** | 全清单见审计脚本输出；重点项见 §3 |

## 2. /api/activate/reset 特别核实（任务书点名）

**源码确认**（app.py activate_reset 实现）：该端点**强制清空全图所有节点/边的激活值并停止自动扩散**——不是"内存计数重置"，是**认知场整体熄灭**（在途思考/联想全灭）。
- 图谱数据无损（激活是可重建的注意状态）
- 但影响是"她当场忘掉当前在想的一切"——**属管理操作而非普通交互**
- **判定：应挂 _admin_guard（当前未挂——列入待收紧，本轮不改）**

## 3. 同族不一致旁路（新发现）

`/api/autonomy/mode` 已挂守卫，但**同族五端点未挂**：
- /api/autonomy/stop（**内部就是 set_mode("off")——与 mode 完全同效**，绕过守卫=旁路确认）
- /api/autonomy/pause、/resume、/step、/goals（POST/DELETE）——自主运行控制族
**判定：同族应同规格收紧（下轮行级插入即可，模式已建立）**

其余等价入口核查：
- /api/packs/reload、enable/disable——包管理族未挂（与 delete/import 不对称）——下轮
- /api/learning/import——**批量图谱写入端点**（nodes/edges 直接并入大图落盘）——**十问 6 的答案：确认存在**。把关=前端人工审核前置（学习模块工作流），自主/LLM 无法直接触达——风险中低，建议下轮挂守卫
- /api/embedding/rebuild——以图为源重建，安全语义 ✓

## 4. Token 授权路径（源码确认 + 测试缺口）

**三级优先级**（`_resolved_api_token`，源码确认）：config.api_token 热键 > FAS_API_TOKEN env > data/api_token.json。空值行为：guard 层 fail-closed（expected 空=敏感/管理写一律 403）✓；异常行为：读取失败回落空 token → fail-closed 拒绝 ✓（守卫 helper 内 hmac 比较）。

**测试覆盖现状**（test_config_security 16/16 + test_admin_guard 7/7）：
| 场景 | 覆盖 |
|---|---|
| 未配置/未提供/错误/正确 token | ✓ 四态全测 |
| 六敏感端点静态挂守卫 | ✓ |
| **三级来源优先级** | ✗ **无测试** |
| **config.api_token 读取异常时拒绝** | ✗ **无测试** |
| 归档失败拒绝清空 | ✓（源码语义断言） |

**缺口列出，未擅自补**（本轮只读）。

## 5. 审计日志（源码+生产核对）

- denied 事件：**留痕 ✓**（端点在 keys/rejected_keys、来源、auth=missing/mismatch）——生产实测 01:1x 事件核对
- sensitive_updated 事件：**留痕 ✓**（keys/old/new/source/auth=token-ok）
- **不记录 token/Authorization header** ✓（源码无写入点）
- **审计写失败不拦业务** ✓（fas_log 调用全部 try 包裹）
- 语义：config_security 事件区分 denied/sensitive_updated/admin_write 三态 ✓

## 6. 状态分级汇总

- **已由源码确认**：守卫覆盖 6 端点、旁路 5+2 端点、activate/reset 真实行为、token 三级源、审计三态语义
- **已由测试验证**：guard 判定表 16 断言、admin 判定表 7 断言
- **仅据调用关系推断**：/api/learning/import 的人工审核前置（源码注释声称，实际审核流程未验证）
- **尚不确定**：98 无守卫端点中除重点项外的低危端点逐一调用链（已按家族归类，未逐个深挖）

## 7. 结论

### 1. 管理写入面覆盖率
**6/11** 管理级端点挂守卫（54%）；W3 权限级 100%（config+两旁路全封）；W5 破坏级 3/5（chat/clear+packs/delete+internal/reset，缺 activate/reset、chat 近缘）。

### 2. 未受保护的敏感端点（按优先级）
1. /api/autonomy/stop·pause·resume·step·goals（同族旁路，stop 与 mode 同效）
2. /api/activate/reset（认知场熄灭）
3. /api/packs/reload·enable·disable（包管理族不对称）
4. /api/learning/import（批量图谱写入，有人审前置）

### 3. 测试覆盖缺口
三级来源优先级、config 源异常拒绝——两项无测试（列出未补，本轮只读）。

### 4. R4 吞错留痕治理准入判定
**可以进入**——前置条件已满足：管理写面守卫已成体系（本轮闭环）、吞错修复模式已验证（发酵器案）、审计通道已可用——393 处存量清理可分批执行（建议从**状态层**（activities_state/ferm/ledger 写点）开始，图写点次之）。

**复核完成。零修改、零启动、零调用。**
