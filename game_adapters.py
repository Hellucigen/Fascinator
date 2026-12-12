# -*- coding: utf-8 -*-
"""game_adapters：饥荒联机 / 星露谷的 FAS 侧基础骨架（2026-11-19）。

状态：**基础设施就位、协议适配待接**（用户指令：先把 FAS 侧基础做好，
mod 侧 E 盘暂存，说玩时再装回+接管）。

两游戏接口事实（已审）：
  dst      FAtiMA-Server localhost:8080（与尖塔 sts2_api **同端口互斥**，
           同时玩需改 Server 端口）；大脑=FAtiMA 自带（Haru 接管=研究其
           HTTP 协议后替换/桥接，登记待办）。
  starval  Stardew MCP http://localhost:8770/mcp（MCP over HTTP，与尖塔
           Mod API 同构；协议文档 docs/api.md，接管路径最顺）。

骨架行为（默认全关 activity_dst/activity_starval=False）：
  available 开关关 → 不可选（生产零影响）
  beat  桥不通 → 白名单启动（can_launch/launch 走 pc_autonomy 现行纪律）；
        桥通 → 返回 protocol_pending（不假装会玩——诚实占位，等协议适配）。
"""
import logging
import time

logger = logging.getLogger("game_adapters")


def _bridge_up(base_url: str, timeout: float = 3.0) -> bool:
    """最轻健康探测：TCP/HTTP 可达即认为 mod↔Server 桥在。"""
    try:
        import urllib.request
        req = urllib.request.Request(
            base_url, headers={"User-Agent": "HARU-adapter/0.1"})
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except Exception:               # noqa: BLE001
        return False


def _make(app_key, cfg_api, cfg_switch, name_cn, todo_note):
    """两游戏同构骨架的参数化工厂（不合并语义：各自独立条目/开关）。"""

    def available(ctx):
        if not ctx["config"].get(cfg_switch, False):
            return False, "未启用（等用户说玩）"
        return True, ""

    def appeal(ctx, state):
        return 0.6                      # 启用后意愿恒定，门槛照活动调度

    def beat(ctx, state):
        import pc_autonomy
        cfg = ctx["config"] or {}
        base = str(cfg.get(cfg_api, ""))
        st = state.setdefault(app_key, {})
        if not _bridge_up(base):
            ok, why = pc_autonomy.can_launch(cfg, app_key,
                                              present=ctx.get("pc_present"))
            if not ok:
                return {"done": True, "activity": app_key,
                        "result": "unavailable", "why": why}
            ok2, lwhy = pc_autonomy.launch(cfg, app_key)
            st["last_launch_try"] = time.time()
            return {"done": True, "activity": app_key,
                    "result": "launch_submitted" if ok2 else "launch_failed",
                    "why": lwhy}
        # 桥在=mod 侧就绪。Haru 未接管前不代操作（诚实占位，不假装会玩）：
        return {"done": True, "activity": app_key,
                "result": "unavailable",
                "why": "protocol_pending",          # 待办：协议适配
                "note": todo_note}

    return available, appeal, beat


ACTIVITY_SPECS = [
    ("dst", *_make(
        "dst", "dst_api", "activity_dst", "饥荒",
        "FAtiMA-Server 8080 协议待接；与尖塔同端口不可同时玩"),
     ),
    ("starval", *_make(
        "starval", "starval_mcp", "activity_starval", "星露谷",
        "Stardew MCP 8770/mcp 协议待接（docs/api.md）"),
     ),
]
