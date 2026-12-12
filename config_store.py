# -*- coding: utf-8 -*-
"""config_store — 运行时配置覆盖文件（P0：配置重启不再丢）。

背景（2026-10 审计实锤）：`PUT /api/config` 只写内存 dict（app.py），
进程重启后 `config = dict(DEFAULT_CONFIG)` 一切回零；且 `type(old)(v)`
把字符串 "false" 强转成 True。本模块补上全仓缺失的通用落盘通道，
形状照抄本仓唯一已验证的持久化先例 `data/llm_config.json`（原子写）。

优先级（高→低）：环境变量硬开关 > 覆盖文件 overlay > DEFAULT_CONFIG 默认。
overlay 只记录"用户显式改过"的键；其余键不写入，出厂升级默认值照常生效。
"""
from __future__ import annotations

import json
import os
import tempfile
import threading

_LOCK = threading.Lock()


def load_overlay(path: str) -> dict:
    """读覆盖文件；不存在/损坏 → 空 dict（绝不让坏文件阻断启动）。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_overlay(path: str, overlay: dict) -> bool:
    """原子写覆盖文件（tmp+replace，与仓内 json_store 同纪律）。"""
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".",
                                   prefix=".cfg_overlay_", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(overlay, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def merge_overlay(config: dict, overlay: dict) -> dict:
    """把 overlay 就地合并进 config（启动时与运行时各一次）。

    dict 段做一层浅合并（段内键保留出厂缺省，只覆盖显式改过的键），
    标量直接覆盖。返回同一个 config 对象，方便调用方保持引用不变。
    """
    for k, v in overlay.items():
        if isinstance(v, dict) and isinstance(config.get(k), dict):
            config[k] = {**config[k], **v}
        else:
            config[k] = v
    return config


def coerce_value(current, raw):
    """按现值类型安全转换 PUT 进来的原始 JSON 值；失败抛 ValueError。

    修复实锤 bug：bool 键曾被 `type(old)(v)` 把 "false"/0 变成 True。
    bool 严格判定；数值宽容数字/数字串；dict/list 原样（已是 JSON 结构）；
    str 接受任意标量的字符串形式。
    """
    if isinstance(current, bool):
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, (int, float)) and raw in (0, 1):
            return bool(raw)
        if isinstance(raw, str):
            s = raw.strip().lower()
            if s in ("true", "1", "on", "yes", "开", "是"):
                return True
            if s in ("false", "0", "off", "no", "否", "关"):
                return False
        raise ValueError(f"无法把 {raw!r} 解释为布尔值")
    if isinstance(current, int):
        return int(raw)
    if isinstance(current, float):
        return float(raw)
    if isinstance(current, dict):
        if not isinstance(raw, dict):
            raise ValueError(f"{raw!r} 不是对象，无法替换配置段")
        return {**current, **raw}      # 段替换同样是浅合并
    if isinstance(current, list):
        if not isinstance(raw, list):
            raise ValueError(f"{raw!r} 不是数组")
        return list(raw)
    if isinstance(current, str):
        return raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    # 现值类型未知（None 等）：接受 JSON 原值，不做猜测转换
    return raw


def apply_updates(config: dict, data: dict, overlay_path: str,
                  no_persist=()) -> dict:
    """运行时更新入口：校验→就地改 config→持久化到 overlay。

    只接受已存在于 config 的键（沿用原 PUT 语义：不发明未知开关）。
    no_persist：隐私敏感开关（如 screen_observe_enabled）——改内存立即
    生效，但**不写入覆盖文件**，重启后回到出厂默认（关闭）。
    返回 {"updated": {key: new}, "rejected": {key: reason}}。
    """
    updated, rejected = {}, {}
    with _LOCK:
        for k, raw in (data or {}).items():
            if k not in config:
                rejected[k] = "unknown_key"
                continue
            try:
                new = coerce_value(config[k], raw)
            except (ValueError, TypeError) as e:
                rejected[k] = str(e)
                continue
            config[k] = new
            updated[k] = new
        persist = {k: v for k, v in updated.items() if k not in no_persist}
        if persist:
            overlay = load_overlay(overlay_path)
            for k, v in persist.items():
                if isinstance(v, dict) and isinstance(overlay.get(k), dict):
                    overlay[k] = {**overlay[k], **v}
                else:
                    overlay[k] = v
            save_overlay(overlay_path, overlay)
    return {"updated": updated, "rejected": rejected}


# ============================================================================
# D 层敏感配置隔离（2026-11-18，依据 HARU_DYNAMIC_FEEDBACK_MECHANISMS_REVIEW）
# 敏感键=能改变 FAS **自主运行边界/执行权限/外部能力** 的配置——写入需授权
# （复用 api token 体系，见 guard_config_write）；普通运行参数维持热更新。
# 清单纪律：只列**已确认**的执行权限键；未确认的宁可放过（学习类参数的
# 误拦比漏拦更伤表达质量——审查报告 §五 结论）。
# ============================================================================
import hmac as _hmac

SENSITIVE_KEYS = frozenset({
    "autonomy",                    # 自主运行总控（goals/mode/pause 家族开关源）
    "pc_autonomy",                 # 电脑自主（level/background/apps 白名单）
    "allow_api_execution_write",   # 执行写动作代码开关（默认 False）
    "skill_plugins_enabled",       # 技能插件（运行时代码）
    "companion_charon_enabled",    # Charon 陪伴通道开关
    "api_token",                   # 授权凭据本身——改它=改锁（必须同级保护）
})

_NOISE_STRIP = " \t\"'"


def is_sensitive_key(key) -> bool:
    """敏感键判定：精确名（剥引号/空白后），大小写不敏感。
    别名/路径变体天然被拒——键不在 SENSITIVE_KEYS 且不在 config 会被
    apply_updates 的 unknown_key 拒绝；在 config 但大小写不同 → 本函数
    大小写不敏感命中 → 仍按敏感处理。"""
    k = str(key or "").strip().strip(_NOISE_STRIP).lower()
    return k in SENSITIVE_KEYS


def split_config_write(data, config):
    """把 PUT payload 拆成 (normal, sensitive)。

    - dict 值键（pc_autonomy 等嵌套容器）**整键**按名判定——嵌套对象
      无法绕过（改子键必先过整键门）。
    - 键名规范化：剥空白与引号后大小写不敏感比对；规范化后不在 config
      的键保持原样（由 apply_updates 的 unknown_key 拒绝，不吞）。
    返回 (normal: dict, sensitive: dict, unknown: dict)。"""
    normal, sensitive, unknown = {}, {}, {}
    cfg_keys = {str(k).lower(): k for k in (config or {})}
    for k, v in (data or {}).items():
        ks = str(k).strip().strip(_NOISE_STRIP)
        low = ks.lower()
        if is_sensitive_key(ks):
            sensitive[k] = v
        elif low in cfg_keys and is_sensitive_key(cfg_keys[low]):
            sensitive[k] = v                # 大小写变体命中敏感
        elif low in cfg_keys:
            normal[ks if ks in cfg_keys.values() else k] = v
        else:
            unknown[k] = v
    return normal, sensitive, unknown


def token_matches(provided, expected) -> bool:
    """常数时间 token 比较；两者都非空才可能通过（expected 空=未配置，
    guard 层应 fail-closed 拒绝，这里只做纯比较）。"""
    p = str(provided or "").strip()
    e = str(expected or "").strip()
    if not p or not e:
        return False
    return _hmac.compare_digest(p.encode("utf-8"), e.encode("utf-8"))


def guard_config_write(data, config, expected_token, provided_token):
    """PUT /api/config 的安全前置（纯函数，可独立测试）。

    返回 (status_code, error_body_or_None, normal_payload)：
      - 200：无敏感键，normal_payload=原 data（含未知键——由
        apply_updates 的 unknown_key 拒绝）
      - 403：含敏感键且授权缺失/无效（**整请求拒绝**，零写入；
        error.body 含 rejected_keys 供审计）
      - 200：含敏感键且授权通过（normal_payload=全 data，放行）
    授权语义：expected_token 未配置 → 敏感写一律拒绝（fail-closed）。
    """
    normal, sensitive, unknown = split_config_write(data, config)
    if not sensitive:
        return 200, None, data
    if not token_matches(provided_token, expected_token):
        body = {
            "error": ("本次请求包含敏感配置键，需要授权令牌"
                      "（header: X-Config-Token）"),
            "rejected_keys": sorted(sensitive.keys()),
            "hint": "敏感键：" + "、".join(sorted(sensitive.keys())),
        }
        return 403, body, None
    return 200, None, data


def resolve_api_token(config_dict=None, env_value="", token_path=""):
    """api token 三级解析（2026-11-19 P0.2 从 app._resolved_api_token 抽取
    为纯函数——三级优先级/回退/异常行为可独立测试，生产路径薄调用）。
    优先级：config 热键 > FAS_API_TOKEN env > token 文件。
    任何一层读取异常 → 回落下一层；全部不可用 → 空串（guard 层
    fail-closed：空 expected = 敏感/管理写一律拒绝）。"""
    try:
        t = str((config_dict or {}).get("api_token") or "").strip()
    except Exception:                          # noqa: BLE001
        t = ""
    if t:
        return t
    t = str(env_value or "").strip()
    if t:
        return t
    try:
        with open(token_path, "r", encoding="utf-8") as f:
            return str(json.load(f).get("token") or "").strip()
    except Exception:                          # noqa: BLE001
        return ""
