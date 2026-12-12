# -*- coding: utf-8 -*-
"""D 层敏感配置隔离回归（2026-11-18）：guard 纯函数全场景。
零 Flask 启动、零 LLM、零生产写入（mock config）。"""
import sys, os, json
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

from config_store import (SENSITIVE_KEYS, is_sensitive_key,
                          split_config_write, guard_config_write,
                          token_matches)

CFG = {
    "autonomy": {"level": "off", "apps": {}},
    "pc_autonomy": {"level": "off", "apps": {}},
    "allow_api_execution_write": False,
    "skill_plugins_enabled": False,
    "companion_charon_enabled": True,
    "api_token": "old-secret",
    "screen_observe_enabled": True,
    "expression_decision_v2": True,
    "living_loop_enabled": True,
    "qq_token": "",
}
TOKEN = "correct-horse-battery"

# ── 1 普通配置更新 → 200 全放行 ──────────────────────────
code, err, payload = guard_config_write(
    {"expression_decision_v2": False, "living_loop_enabled": False},
    CFG, TOKEN, TOKEN)
check("1a 普通键无敏感 → 200", code == 200 and err is None)
check("1b payload 原样（含未知键交 apply 拒绝）",
      "expression_decision_v2" in payload and "living_loop_enabled" in payload)

# ── 2/3/4 敏感键授权三态 ─────────────────────────────────
code, err, _ = guard_config_write({"allow_api_execution_write": True},
                                  CFG, TOKEN, "")          # 未提供
check("2a 敏感键未授权 → 403", code == 403 and err is not None)
code, err, pl = guard_config_write({"allow_api_execution_write": True},
                                   CFG, TOKEN, TOKEN)       # 正确
check("2b 正确授权 → 200 放行", code == 200 and pl is not None)
code, err, _ = guard_config_write({"allow_api_execution_write": True},
                                  CFG, TOKEN, "wrong")      # 错误
check("2c 错误授权 → 403", code == 403)

# ── 5 混合提交：all-or-nothing（零部分写入）───────────────
cfg_mixed = dict(CFG)
code, err, pl = guard_config_write(
    {"living_loop_enabled": False, "autonomy": {"level": "attended"}},
    cfg_mixed, TOKEN, "")
check("3 混合提交（普通+未授权敏感）→ 整请求 403",
      code == 403 and pl is None)
check("3b 零部分写入（config dict 未被改动）",
      cfg_mixed["autonomy"] == CFG["autonomy"]
      and cfg_mixed["living_loop_enabled"] == CFG["living_loop_enabled"])

# ── 6 嵌套对象整键拦截 ────────────────────────────────────
code, err, _ = guard_config_write(
    {"pc_autonomy": {"level": "unattended"}}, CFG, TOKEN, "")
check("6a 嵌套容器键整体判敏感 → 403", code == 403)
code, err, _ = guard_config_write(
    {"pc_autonomy": "level=unattended"}, CFG, TOKEN, "")
check("6b 容器键标量形态同样拦截", code == 403)

# ── 7 别名/路径变体不绕过 ─────────────────────────────────
variants = (" AUTONOMY ", " autonomy ", '"autonomy"',
            "Allow_Api_Execution_Write", "  skill_plugins_enabled  ",
            "API_TOKEN")
all_blocked = True
for variant in variants:
    code, err, _ = guard_config_write({variant: True}, CFG, TOKEN, "")
    if code != 403:
        all_blocked = False
        print("   未拦变体:", variant)
check("7 大小写/空白/引号变体全部拦截", all_blocked)

# ── 8 api_token 键本身受保护（改锁必须同级别授权）─────────
code, err, _ = guard_config_write({"api_token": "evil"}, CFG, TOKEN, "")
check("8 api_token 键列入敏感（改锁需授权）", code == 403)

# ── 9 fail-closed：token 未配置 → 敏感写全拒 ─────────────
code, err, _ = guard_config_write({"autonomy": {"level": "attended"}},
                                  CFG, "", "")
check("9 expected 未配置 → 敏感写一律拒绝", code == 403)

# ── 10 审计语义：payload 与错误体不含凭据、含追责信息 ─────
code, err, _ = guard_config_write({"autonomy": {"level": "attended"}},
                                  CFG, "", "secret-try")
err_s = json.dumps(err, ensure_ascii=False) if err else ""
check("10a 错误体不含凭据回显", "secret-try" not in err_s
      and TOKEN not in err_s)
check("10b 错误体含 rejected_keys 追责", "rejected_keys" in err_s)

# ── 11 敏感清单冻结断言（防悄悄缩水）──────────────────────
expect = {"autonomy", "pc_autonomy", "allow_api_execution_write",
          "skill_plugins_enabled", "companion_charon_enabled", "api_token"}
check("11 SENSITIVE_KEYS 覆盖六键", SENSITIVE_KEYS == expect)

# ── 12 token_matches 语义 ────────────────────────────────
check("12 token_matches：空对空 False（fail-closed 基元）",
      token_matches("", "") is False)

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
