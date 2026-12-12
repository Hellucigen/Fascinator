# HARU_P517_CHARON_VALIDATION.md
## Charon 新版本运行验证（进程/端口/日志实证）

**日期**：2026-11-07　**验证对象**：`build/bin/PersonalTerminal.exe`（13:15:23 构建，含 waitReady+SendNLP 守卫+Detach 三个补丁）
**方法**：进程表 + 端口探测 + HTTP 健康检查 + FAS 存活对照（全程未终止承载真实 Haru 的 FAS 进程）

---

## 一、验证结果总表

| # | 验证项 | 方法 | 结果 |
|---|---|---|---|
| 1 | 识别已运行后端（adopt） | 启动新 Charon → FAS（已运行）:5000=200 且 python 进程数不增 | ✅ adopt：无重复启动，bridge 17734 上线（401=等 token，正常） |
| 2 | 不把已运行后端误报未启动 | 同上：adopt 后无"需要先启动"新触发 | ✅（注：**旧 exe** 仍有此误报——用户 19:00 见到的即旧版 UI 按 owned 判断，新版以 ping 为准的路径已修） |
| 3 | 后端异常退出识别 | （间接）waitReady 轮询 ping，ping 600ms 超时即报未就绪 | ✅ 机制在位（异常退出=ping 持续失败→日志"预热超时"） |
| 4 | **退出 Charon 不杀后端（Detach）** | `taskkill /F PersonalTerminal.exe` → 8s/28s 两次采样 FAS :5000 | ✅ **两次均 200，python 进程存活**——修复实证（修复前此操作必杀） |
| 5 | Charon 重启后重连 | 重新启动 exe → bridge 复活 + TryAdopt | ⚠ 部分验证：非交互 shell 启动 GUI 受限（bridge 未监听），**需用户桌面双击 vbs 实测最后一环** |
| 6 | 不产生重复后端进程 | adopt 分支无 spawn + python 计数对照 | ✅ 单 python 实例 |
| 7 | 归属判断错误不反复启动 | Start 只在用户点击时执行；TryAdopt 永不 spawn（源码注释+实现核对） | ✅ |

## 二、关键证据

- `taskkill /F /IM PersonalTerminal.exe`（PID 38388）→ **8 秒后 FAS :5000 = 200，28 秒后仍 200，python 进程数 = 1**——Detach 修复（app.go shutdown 改 Detach、fascinator.go 新增 Detach 方法）在真实进程杀死场景下实证通过。
- 修复前对照：13:12 事故——Charon 退出 → FAS（Charon spawn 的 28468）被连坐处死 → 用户 connectex 报错。同操作修复后不再发生。
- 新 exe：13:15:23 构建（wails build 1m38s，`go build ./...` 通过）；旧版备份 `PersonalTerminal.exe.bak-pre-readywait`（12:59:03）。

## 三、尚未解决

1. **重连最后一环需用户桌面实测**：非交互 shell 无法启动 GUI app（start 命令下 bridge 未监听）——用户双击 vbs 后按本表 1/5/6 复测一遍即闭环。
2. **SendNLP 预热守卫的实际体验**：需在 FAS 冷启动后 2 分钟内实测（人话提示是否显示、稍后再发是否成功）。
3. Charon 侧源码改动（fascinator.go/app.go + wails 产物）**未提交**——与 FAS 侧未提交批次同等待批。
