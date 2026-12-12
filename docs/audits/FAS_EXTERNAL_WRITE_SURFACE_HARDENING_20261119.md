# FAS_EXTERNAL_WRITE_SURFACE_HARDENING_20261119.md
## 外部运行时写入面分级治理（P0）· 实施报告

**日期**：2026-11-19　**性质**：源码修改 + 离线测试 + 生产部署实测
**依据**：FAS_RUNTIME_WRITE_SURFACE_AUDIT_20261119.md（R1/R2/R5）

---

## 一、实际修改文件

| 文件 | 改动 |
|---|---|
| `app.py` | ①新增 `_admin_guard(endpoint)` helper（api token 三级源 + hmac.compare_digest + fail-closed + config_security 审计：denied 留痕端点/来源/授权态，不含凭据）②七个管理/破坏端点挂守卫：/api/chat/log/clear（**清空前强制归档 data/backups/，归档失败拒绝清空**）、/api/packs/delete、/api/packs/import、/api/autonomy/mode、/api/internal/reset、/api/pc_autonomy（**D 层旁路封堵**）、/api/activate/reset 未拦（内存态低危，登记） |
| `tests/test_admin_guard.py`（新） | 7 断言：token 判定表四态、六端点静态覆盖、归档保留原对话、备份失败语义 |

**未修改**：A/B/C 层全部机制、P5.38、普通对话端点、普通图谱 CRUD（Level 0）。

## 二、授权矩阵（修改前 → 后）

| 端点 | 级别 | 前 | 后 |
|---|---|---|---|
| /api/chat/log/clear | W5 | 无鉴权直接清 | 管理授权 + **归档前置**（备份成功才清，失败拒绝） |
| /api/packs/delete | W5 | 无鉴权 rmtree | 管理授权（rmtree 用注册表 pack_dir，非 name 拼路径——无穿越） |
| /api/packs/import | W4 | 无鉴权任意 source_path | 管理授权 |
| /api/autonomy/mode | W3 旁路 | 无鉴权（**绕过 D 层**） | 管理授权（旁路封堵） |
| /api/pc_autonomy | W3 旁路 | 无鉴权（**绕过 D 层**） | 管理授权 |
| /api/internal/reset | W2/W5 | 无鉴权 | 管理授权 |
| 普通对话 /api/nlp、普通图谱 CRUD | Level 0 | 开放 | **不变**（零影响） |
| PUT /api/config 敏感六键 | W3 | X-Config-Token（D 层） | 不变（不回退） |

**授权机制**：复用 api token 三级源（config 热键 > FAS_API_TOKEN env > api_token.json）+ hmac 常数时间比较；fail-closed（token 未配置=管理写全拒）；审计 config_security/admin_write（不含凭据）。

## 三、离线测试（test_admin_guard.py 7/7）

判定表四态（未配置/未提供/不匹配/匹配）+ 六端点静态覆盖 + 归档备份保留原对话内容 + 备份失败拒绝清空（源码语义：归档 except 分支返回 500 且在 clear 之前）。

## 四、生产实测（部署后真实请求，非模拟）

```
POST /api/chat/log/clear   → 403 ✓（对话账未清，denied 留痕）
POST /api/autonomy/mode    → 403 ✓（自主模式旁路封堵）
POST /api/packs/delete     → 403 ✓
普通对话 /api/nlp           → 正常（Level 0 不受影响）
```

## 五、Charon 兼容性

Charon 的正常调用（/api/nlp 对话、/api/nodes 图管理单项、/api/qq/send）**全部为 Level 0 不受影响**；Charon 当前无管理操作调用 → 零兼容影响。若日后需要管理操作，配同一 token 即可。

## 六、绕过路径清单（诚实）

1. token 明文存放（api_token.json）——本机互信威胁模型边界（同 D 层）
2. 普通图谱 CRUD 单项删除仍开放（人工语义保留；批量删除无端点 ✓）
3. /api/internal/modulator/need/traits 直调未拦（W2 调制——clamp 有界，低危）——下轮可收
4. packs/import 的 source_path 任意读（信息泄露面低）——已加授权 ✓

## 七、部署状态

✅ **已部署运行**（FAS graph 200，三端点 403 实测）。SnowLuma 已重启在线（WebUI 5099，QQ 实例照旧需 WebUI 启用）。

## 八、建议

下一轮：R4 吞错留痕分批清理（393→有日志）+ W2 调制端点收口（低优先）。管理 token 建议配置 `data/api_token.json` 后交给 Charon 保管（或你手动保管）。
