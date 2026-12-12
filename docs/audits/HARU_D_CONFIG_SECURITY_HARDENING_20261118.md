# HARU_D_CONFIG_SECURITY_HARDENING_20261118.md
## D 层敏感配置权限隔离（最小可行改造）· 实施报告

**日期**：2026-11-18　**性质**：源码修改 + 离线测试 + 生产部署验证
**依据**：HARU_DYNAMIC_FEEDBACK_MECHANISMS_REVIEW_20261118.md §五 风险 1

---

## 一、实际修改文件与关键位置

| 文件 | 位置 | 改动 |
|---|---|---|
| `config_store.py`（追加） | 文件尾 | `SENSITIVE_KEYS`（六键冻结集）、`is_sensitive_key`、`split_config_write`（大小写/空白/引号规范化 + dict 容器整键判定）、`token_matches`（hmac.compare_digest）、`guard_config_write`（纯函数安全前置：拆分→验证→all-or-nothing） |
| `app.py` PUT /api/config | 路由头部（11203-11245 区域） | guard 前置（fail-closed：守卫异常=500 拒绝）→ 审计（denied/sensitive_updated 两事件，fas_log INPUT 通道，含键/前值/后值/来源/授权结果，不含凭据）→ 通过后走原 `_apply_cfg_updates` |
| `tests/test_config_security.py`（新） | — | 16 断言覆盖任务书全部 10 场景 |

**未修改**：A/B/C/E 层全部机制、personality_seed、prompt 模板、认知推理、生产记忆数据、`_apply_cfg_updates`/config_store 既有函数语义。

## 二、敏感配置键清单（P0，全部经 config.py/overlay 实证）

```
autonomy / pc_autonomy              自主运行总控（level/background/apps）
allow_api_execution_write           执行写动作代码开关（默认 False）
skill_plugins_enabled               技能插件（运行时代码）
companion_charon_enabled            Charon 陪伴通道开关
api_token                           授权凭据本身（改锁=同级别授权）
```

**保守原则**：未确认是否敏感的键不入清单（如 ssp_enabled、screen_observe_enabled、companion_self_search_*——内容/隐私类，非权限边界类）。

## 三、授权机制

- **凭据**：复用现有 api token 体系（`_resolved_api_token()`：config.api_token 热键 > FAS_API_TOKEN env > data/api_token.json）——**不引入第二凭据、不硬编码**
- **传递**：PUT 时 header `X-Config-Token: <token>`
- **fail-closed**：token 未配置 → 敏感写一律 403（"无凭据=无门槛"被堵死）
- **比较**：hmac.compare_digest 常数时间
- **粒度**：all-or-nothing——混合提交（普通+未授权敏感）整请求 403，零部分写入；普通键单独提交照常热更新

## 四、PUT 行为差异（前 vs 后）

| 请求 | 前 | 后 |
|---|---|---|
| 普通键 | 200 热更新 | 200 热更新（不变） |
| 敏感键（autonomy/执行写/插件/Charon/api_token） | **200 直接改并落盘** | 403 + rejected_keys + config_security 审计事件；持正确 X-Config-Token → 200 + sensitive_updated 审计 |
| 嵌套容器键（pc_autonomy{...}） | 200 整 dict 替换 | 403（整键判敏感，嵌套子键无法单独绕过） |
| 大小写/空白/引号变体 | 200 | 403（规范化判定） |
| api_token 键 | 200（可改锁！） | 403（改锁需授权） |

## 五、测试与生产验证

- **离线**：test_config_security.py **16/16**（任务书 10 场景全覆盖+敏感清单冻结+token_matches 基元）；全套相邻回归（user_echo 5/5、digestion 13/13、supply 6/6、metarumination 8/8、alias 5+、telemetry 8/8、audit 场景 6/6、defer 6/6、suppress 12/12、pipeline 24/24）全绿；pyflakes 0 undefined
- **生产真实验证（重启后实测）**：
  - 无 token PUT `{"autonomy":{...}}` → **HTTP 403** + rejected_keys=["autonomy"] + config_security/denied 审计事件 ✓
  - 无 token PUT `{"grounded_voice": true}`（普通键）→ **HTTP 200** 热更新保留 ✓
- 图谱完整性：9,459 节点（PTCG 0）不受影响 ✓

## 六、未覆盖的绕过路径（诚实清单）

1. **token 本身的存放安全**：api_token.json 在 data/ 下明文——本机进程仍可读它再带 header（**本机进程互信是既有威胁模型边界**，超出本次范围；彻底解法=操作系统级凭据隔离）
2. **PUT /api/config 之外的写面**：/api/chat/log/clear、/api/buffer/clear、/api/self/preference 等 POST 端点未在本次隔离范围（均为内容级，非权限边界级；建议下一轮同规格处理）
3. **apply_updates 的 unknown_key 语义**：未知键被拒但**不报错**（返回 rejected map）——保持原语义未改（审计可见）
4. **digestion 资格放宽后的发酵产出量**：low 长文准入是供给侧扩容——产出量需观察窗验证

## 七、兼容性与部署建议

- **兼容性**：普通键热更新行为零变化；前端/Charon 若从未写敏感键则无感知；`X-Config-Token` 是新增可选 header
- **token 配置**：建议创建 `data/api_token.json` `{"token": "<随机串>"}`（或 FAS_API_TOKEN env）——**未配置时敏感写全拒（更安全），配置后你可用 header 改 autonomy 等键**
- **部署状态**：✅ 已部署运行（graph 200）；本报告的 403/200 对照为**生产实例真实响应**

**实施完成。三件套在线，等待自然观察。**
