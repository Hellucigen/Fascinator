# actions/qq_actions.py — FAS QQ 动作层（能力节点执行器）
# ============================================================================
# 万物皆图：每个 QQ 动作是图谱上一个接 Self 的原子能力节点（经
# capability_registry 注册 → _sync_to_graph 成 能力_* 节点，self_capability
# 可召回、Self-[能]→ 接线），本模块只是执行器。触发判定、激活、留痕全部
# 在上层管线经图完成（app.py QQ 动作消费块），此处不旁路认知流程
# （同 actions/web_search.py / file_action.py 约定）。
#
# 三层闸门（任一未开 → blocked，零网络零副作用）：
#   qq_enabled（通道总闸）→ qq_actions_enabled（动作层总闸）→ qq_actions_allow
#
# 结果分级（诚实语义，不得把 HTTP 成功当成"对方已收到"）：
#   blocked   = 闸门未开 / 参数不合法 / 冷却中 / 重复动作 / 协议不支持
#   failed    = 已到达执行但 napcat 拒绝、超时或本地校验失败
#   accepted  = napcat retcode==0（请求已受理）；QQ 侧实际送达情况
#               **无法离线确认**，调用方措辞必须如实（"已提交"≠"已送达"）
#
# 风控警告：QQ 通道封存养号期（qq_enabled=false）。戳一戳/点赞/签到类动作
# 对风控比纯文本敏感；risk="medium" 的动作接入前必须先核冷却表
# （默认冷却见 QQ_ACTIONS[*]["cooldown_s"]，可用 qq_action_cooldown_overrides 覆盖）。
#
# 明确不做：群管理类（禁言/踢人/头衔）= 管理权限而非表达；
# Qzone 动态（zone_post）= napcat 无接口（2026-11-09 官方清单核实），
# 永远 blocked，不伪造 API。
# ============================================================================

import hashlib
import json
import logging
import os
import re
import time

import requests

logger = logging.getLogger(__name__)

_TIMEOUT = 15

# ── 动作规格表（napcat 侧事实，2026-11-09 按官方 API 清单核对）──────────
QQ_ACTIONS = {
    "send_sticker": {
        "name": "发表情包/图片", "kind": "action", "risk": "low",
        "cooldown_s": 15, "endpoint": "/send_private_msg",
        "target": "user",
        "params_doc": "user_id + file（本地路径/http(s) URL/base64/dataURI）",
        "notes": "图片段消息；本地图校验存在/格式/大小，URL 校验协议头",
    },
    "send_face": {
        "name": "发 QQ 内置表情", "kind": "action", "risk": "low",
        "cooldown_s": 10, "endpoint": "/send_private_msg",
        "target": "user",
        "params_doc": "user_id + face_id（QQ 小黄脸编号，正整数）",
        "notes": "可并入 send_sticker 的段数组；编号表待真实环境核对",
    },
    "poke": {
        "name": "戳一戳", "kind": "action", "risk": "medium",
        "cooldown_s": 1800, "endpoint": "/send_poke",
        "target": "user_or_group",
        "params_doc": "user_id；群内戳加 group_id（走 /group_poke）",
        "notes": "频率敏感（风控）；默认冷却 30 分钟/人",
    },
    "msg_emoji_like": {
        "name": "消息表情回应", "kind": "action", "risk": "low",
        "cooldown_s": 15, "endpoint": "/set_msg_emoji_like",
        "target": "message",
        "params_doc": "message_id + emoji_id + set(bool,默认true=true贴/false取消)",
        "notes": "只对白名单会话内的消息使用",
    },
    "send_like": {
        "name": "好友点赞", "kind": "action", "risk": "medium",
        "cooldown_s": 43200, "endpoint": "/send_like",
        "target": "user",
        "params_doc": "user_id + times(1..10,默认1)",
        "notes": "风控敏感；默认冷却 12 小时/人",
    },
    "online_status": {
        "name": "设置在线状态", "kind": "action", "risk": "low",
        "cooldown_s": 30, "endpoint": "/set_online_status",
        "target": "status",
        "params_doc": "status(枚举 int，走 set_online_status) 或 text(自定义文案，"
                      "走 set_diy_online_status)——二者给一",
        "notes": "枚举取值需真实环境核对；改回默认状态的路径必须同步实现",
    },
    "input_status": {
        "name": "输入状态模拟", "kind": "action", "risk": "low",
        "cooldown_s": 5, "endpoint": "/set_input_status",
        "target": "user",
        "params_doc": "user_id + input_status(1=输入中/0=停止)",
        "notes": "生成回复期间置 1、发送后置 0；与 user_typing_active 判定"
                 "（入站方向）无回路，但不要在无出站动作时空置 1",
    },
    "group_sign": {
        "name": "群签到", "kind": "action", "risk": "medium",
        "cooldown_s": 43200, "endpoint": "/send_group_sign",
        "target": "group",
        "params_doc": "group_id",
        "notes": "日级节奏",
    },
    "upload_file": {
        "name": "私聊发文件", "kind": "action", "risk": "medium",
        "cooldown_s": 60, "endpoint": "/upload_private_file",
        "target": "user",
        "params_doc": "user_id + file(本地路径) + name(可选，默认文件名)",
        "notes": "发送前需过执行写闸门语义（等同桌面动作敏感级）；"
                 "大小上限 qq_upload_max_mb（默认 100）",
    },
    "msg_history": {
        "name": "拉取历史消息", "kind": "query", "risk": "low",
        "cooldown_s": 30, "endpoint": "/get_friend_msg_history",
        "target": "user",
        "params_doc": "user_id + message_seq(翻页游标,可选) + count(≤20,可选)",
        "notes": "读操作；结果进本轮认知上下文，是否写记忆由 FAS 既有机制决定",
    },
    "ai_record": {
        "name": "QQ 官方 AI 语音", "kind": "action", "risk": "medium",
        "cooldown_s": 300, "endpoint": "/get_ai_record",
        "target": "group",
        "params_doc": "group_id + character + text(≤200)——两步：取语音 URL → "
                      "群发 record 段",
        "notes": "仅群聊（napcat 无私聊 AI 语音接口，如实拒绝私聊）；"
                 "与 kokoro 本地 TTS 路线并存",
    },
    "create_collection": {
        "name": "创建收藏", "kind": "action", "risk": "low",
        "cooldown_s": 60, "endpoint": "/create_collection",
        "target": "self",
        "params_doc": "content(≤5000 字) —— 参数结构待真实环境核对",
        "notes": "作用对象是自己（收藏夹），不触达他人",
    },
    # ── 能力缺口登记（非执行器，永远 blocked）────────────────
    "zone_post": {
        "name": "发 Qzone 动态/说说", "kind": "unsupported", "risk": "high",
        "cooldown_s": 0, "endpoint": None, "target": "zone",
        "params_doc": "",
        "notes": "napcat 无任何 Qzone 接口（2026-11-09 官方清单核实）；"
                 "替代方案=网页接口第三方逆向，脆弱且高风控风险，不建设",
    },
}

# 动作概念（action_concepts.QQ 域）→ 执行动作映射（管线消费块用）
CONCEPT_TO_ACTION = {
    "QQ_POKE": "poke",
    "QQ_SEND_LIKE": "send_like",
    "QQ_SEND_STICKER": "send_sticker",
    "QQ_SET_STATUS": "online_status",
    "QQ_MSG_HISTORY": "msg_history",
    "QQ_GROUP_SIGN": "group_sign",
}

_IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
_URL_RE = re.compile(r"^https?://\S+$", re.I)
_DATAURI_RE = re.compile(r"^data:image/[a-z]+;base64,", re.I)
_B64_RE = re.compile(r"^[A-Za-z0-9+/=\s]+$")

_DEFAULT_GATE = {"qq_enabled": False, "qq_actions_enabled": False,
                 "qq_actions_allow": []}


def _gate(cfg, action_id: str):
    """三层闸门。返回 (放行?, 原因码)。全关=零网络零副作用（fail-closed）。"""
    if not bool(cfg.get("qq_enabled")):
        return False, "channel_disabled"
    if not bool(cfg.get("qq_actions_enabled")):
        return False, "actions_disabled"
    allow = {str(x).strip() for x in (cfg.get("qq_actions_allow") or [])}
    if action_id not in allow:
        return False, "action_not_allowed"
    return True, ""


def _cfg_int(cfg, key, default):
    try:
        return int(cfg.get(key) or default)
    except (TypeError, ValueError):
        return default


def describe_qq_result(result: dict) -> str:
    """把执行结果转成一句诚实的中文回执（进应答/经历用，不夸大送达）。"""
    a = str(result.get("action") or "?")
    st = str(result.get("status") or "?")
    name = (QQ_ACTIONS.get(a) or {}).get("name", a)
    if st == "blocked":
        return f"「{name}」没有执行：{result.get('reason', '闸门未开')}"
    if st == "failed":
        return f"「{name}」执行失败：{result.get('error') or result.get('wording') or '未知原因'}"
    if st == "accepted":
        extra = result.get("detail") or ""
        return f"「{name}」已提交给 QQ（送达情况以 QQ 为准）{('：' + extra) if extra else ''}"
    return f"「{name}」{st}"


class QQActionExecutor:
    """QQ 动作执行器：规格表驱动 + 三层闸门 + 冷却/去重 + napcat 直连。

    所有动作默认 blocked；闸门全开也只到 accepted（napcat 受理）为止，
    不虚构"已送达"。冷却/去重是防重复副作用的第一道闸（不盲目重试）。"""

    def __init__(self, cfg: dict):
        self._cfg = cfg if cfg is not None else dict(_DEFAULT_GATE)
        self.stats = {"executed": 0, "accepted": 0, "blocked": 0, "failed": 0}
        self._cooldown = {}          # (action_id, target_key) -> last_ts（持久化）
        self._dedup = {}             # (action_id, params_hash) -> last_ts（进程内）
        self.last_results = {}       # action_id -> 最近一次结果摘要（能力节点回填用）
        self._load_cooldown()

    # 冷却持久化：重启不清零——否则 12h 级冷却（点赞/签到）会被重启绕过，
    # 造成真实 QQ 侧重复副作用。best-effort：盘坏只退化为进程内冷却。
    _COOLDOWN_PATH = os.path.join("data", "qq_action_cooldown.json")

    def _load_cooldown(self):
        try:
            with open(self._COOLDOWN_PATH, encoding="utf-8") as f:
                for k, ts in (json.load(f) or {}).items():
                    a, _, t = str(k).partition("|")
                    if a and t:
                        self._cooldown[(a, t)] = float(ts)
        except Exception:                                       # noqa: BLE001
            pass

    def _save_cooldown(self):
        try:
            os.makedirs(os.path.dirname(self._COOLDOWN_PATH), exist_ok=True)
            with open(self._COOLDOWN_PATH, "w", encoding="utf-8") as f:
                json.dump({f"{a}|{t}": ts for (a, t), ts in
                           self._cooldown.items()}, f)
        except Exception:                                       # noqa: BLE001
            pass

    # ── 闸门/冷却/去重 ────────────────────────────────────
    def _gate(self, action_id: str):
        return _gate(self._cfg, action_id)

    def _blocked(self, action_id: str, reason: str, **extra) -> dict:
        self.stats["blocked"] += 1
        r = {"status": "blocked", "action": action_id, "reason": reason,
             "side_effects": 0}
        r.update(extra)
        self._remember(action_id, r)
        return r

    def _cooldown_s(self, action_id: str) -> int:
        ov = self._cfg.get("qq_action_cooldown_overrides") or {}
        try:
            if action_id in ov:
                return max(0, int(ov[action_id]))
        except (TypeError, ValueError):
            pass
        return int((QQ_ACTIONS.get(action_id) or {}).get("cooldown_s") or 0)

    def _check_cooldown(self, action_id: str, target_key: str) -> str:
        cd = self._cooldown_s(action_id)
        if cd <= 0:
            return ""
        last = self._cooldown.get((action_id, target_key), 0)
        wait = cd - (time.time() - last)
        if wait > 0:
            return f"cooldown_{int(wait)}s"
        return ""

    def _mark_cooldown(self, action_id: str, target_key: str):
        self._cooldown[(action_id, target_key)] = time.time()
        self._save_cooldown()

    @staticmethod
    def _params_hash(action_id: str, params: dict) -> str:
        blob = json.dumps(params or {}, ensure_ascii=False, sort_keys=True,
                          default=str)
        return hashlib.sha1(f"{action_id}|{blob}".encode("utf-8")).hexdigest()[:16]

    def _check_dedup(self, action_id: str, params: dict) -> str:
        h = self._params_hash(action_id, params)
        spec = QQ_ACTIONS.get(action_id) or {}
        win = 120 if spec.get("kind") == "action" else 5
        last = self._dedup.get(h, 0)
        if win and time.time() - last < win:
            return "duplicate_recent"
        self._dedup[h] = time.time()
        return ""

    def _remember(self, action_id: str, result: dict):
        self.last_results[action_id] = {
            "ts": time.time(), "status": result.get("status"),
            "reason": result.get("reason"), "error": result.get("error"),
            "target": result.get("target")}

    # ── napcat 通用链路（闸门全开才可达）─────────────────────
    def _call_napcat(self, endpoint: str, params: dict, retry: int = 0) -> dict:
        """HTTP POST。返回分级结果：
        accepted（retcode==0，napcat 受理）/ failed（拒绝/网络/超时）。
        认证与 qq_channel.send 同式：payload.token + Authorization 双通道。"""
        base = str(self._cfg.get("qq_onebot_url") or "").rstrip("/")
        if not base:
            return {"status": "failed", "wording": "qq_onebot_url 未配置"}
        tok = str(self._cfg.get("qq_token") or "")
        payload = dict(params or {})
        if tok:
            payload["token"] = tok
        last_err = None
        for attempt in range(1 + max(0, retry)):
            try:
                r = requests.post(
                    base + endpoint, json=payload, timeout=_TIMEOUT,
                    headers={"Authorization": "Bearer " + tok} if tok else {})
                r.raise_for_status()
                body = r.json()
                if int(body.get("retcode", -1)) == 0:
                    return {"status": "accepted", "endpoint": endpoint,
                            "data": body.get("data")}
                return {"status": "failed", "endpoint": endpoint,
                        "retcode": body.get("retcode"),
                        "wording": str(body.get("wording") or body.get("status") or "")[:120]}
            except Exception as e:                              # noqa: BLE001
                last_err = e
        return {"status": "failed", "endpoint": endpoint,
                "error": f"{type(last_err).__name__}: {last_err}"[:160]}

    # ── 参数校验（每个动作独立，失败=blocked_invalid_params）────
    def _default_target(self) -> int:
        """c2c 动作的目标缺省：主人号 → 默认目标。都不存在=不猜（如实拒绝）。"""
        for k in ("qq_owner_uin", "qq_default_target"):
            try:
                v = int(self._cfg.get(k) or 0)
            except (TypeError, ValueError):
                v = 0
            if v > 0:
                return v
        return 0

    def _target_user(self, params: dict) -> tuple:
        try:
            uid = int(params.get("user_id") or 0)
        except (TypeError, ValueError):
            uid = 0
        return uid, ("" if uid > 0 else "invalid_user_id")

    def _sticker_file_field(self, file: str) -> tuple:
        """本地路径/URL/base64/dataURI 三态判别（不混为一谈）。
        返回 (file字段值, 错误)。本地图校验存在/扩展名/大小。"""
        f = str(file or "").strip()
        if not f:
            return None, "empty_file"
        if f.startswith(("http://", "https://")):
            return (f if _URL_RE.match(f) else None), \
                   ("" if _URL_RE.match(f) else "invalid_url")
        if _DATAURI_RE.match(f):
            return f, ""
        root = os.path.splitext(f)[1].lower()
        if root and root not in _IMG_EXT:
            return None, "unsupported_image_format"
        if os.path.isfile(f):
            size = os.path.getsize(f)
            if size <= 0:
                return None, "empty_image_file"
            if size > 20 * 1024 * 1024:
                return None, "image_too_large"
            return f, ""
        if root:                       # 像路径但不存在
            return None, "local_file_not_found"
        if _B64_RE.match(f) and len(f) > 64:
            return f, ""               # 裸 base64
        return None, "unrecognized_file_field"

    def _validate(self, action_id: str, params: dict) -> tuple:
        """返回 (规范化后的 payload, 错误码)。"""
        spec = QQ_ACTIONS.get(action_id) or {}
        kind = spec.get("kind")
        p = dict(params or {})
        if kind == "query" or action_id in ("poke", "send_like", "upload_file",
                                            "msg_history", "input_status",
                                            "send_sticker", "send_face"):
            uid, err = self._target_user(p)
            # user 类目标缺省走主人号（"戳我一下"的"我"）；彻底缺目标=不猜
            if err or uid <= 0:
                uid = self._default_target()
                if uid <= 0:
                    return None, "target_unknown"
            p["user_id"] = uid
        if action_id == "send_sticker":
            field, err = self._sticker_file_field(p.get("file"))
            if err:
                return None, err
            p["file"] = field
        elif action_id == "send_face":
            try:
                fid = int(p.get("face_id") or 0)
            except (TypeError, ValueError):
                fid = 0
            if fid <= 0:
                return None, "invalid_face_id"
            p["face_id"] = fid
        elif action_id == "msg_emoji_like":
            try:
                mid = int(p.get("message_id") or 0)
            except (TypeError, ValueError):
                mid = 0
            if mid <= 0:
                return None, "invalid_message_id"
            eid = str(p.get("emoji_id") or "").strip()
            if not eid:
                return None, "invalid_emoji_id"
            p["message_id"] = mid
            p["emoji_id"] = eid
            p["set"] = bool(p.get("set", True))
        elif action_id == "send_like":
            raw = p.get("times", 1)
            try:
                t = 1 if raw in (None, "") else int(raw)   # 显式 0 ≠ 缺省，拒绝
            except (TypeError, ValueError):
                return None, "invalid_times"
            if not 1 <= t <= 10:
                return None, "invalid_times"
            p["times"] = t
        elif action_id == "online_status":
            has_text = bool(str(p.get("text") or "").strip())
            try:
                st = int(p.get("status") or 0)
            except (TypeError, ValueError):
                st = 0
            if not has_text and st <= 0:
                return None, "invalid_status_params"
        elif action_id == "input_status":
            p["input_status"] = 1 if p.get("input_status") in (1, True, "1", "true") else 0
        elif action_id in ("group_sign", "ai_record"):
            try:
                gid = int(p.get("group_id") or 0)
            except (TypeError, ValueError):
                gid = 0
            if gid <= 0:
                return None, "invalid_group_id"
            p["group_id"] = gid
            if action_id == "ai_record":
                txt = str(p.get("text") or "").strip()
                if not txt:
                    return None, "empty_text"
                p["text"] = txt[:200]
                if not str(p.get("character") or "").strip():
                    return None, "invalid_character"
        elif action_id == "upload_file":
            fp = str(p.get("file") or "").strip()
            if not fp or not os.path.isfile(fp):
                return None, "local_file_not_found"
            max_mb = _cfg_int(self._cfg, "qq_upload_max_mb", 100)
            if os.path.getsize(fp) > max_mb * 1024 * 1024:
                return None, "file_too_large"
            p["name"] = str(p.get("name") or os.path.basename(fp))[:120]
        elif action_id == "msg_history":
            seq = p.get("message_seq")
            if seq not in (None, ""):
                try:
                    p["message_seq"] = int(seq)
                except (TypeError, ValueError):
                    return None, "invalid_message_seq"
            try:
                cnt = int(p.get("count") or 20)
            except (TypeError, ValueError):
                cnt = 20
            p["count"] = max(1, min(20, cnt))
        elif action_id == "create_collection":
            content = str(p.get("content") or "").strip()
            if not content:
                return None, "empty_content"
            p["content"] = content[:5000]
        return p, ""

    # ── 统一入口（图管线/通道调用这里）───────────────────────
    def execute(self, action_id: str, params: dict = None) -> dict:
        spec = QQ_ACTIONS.get(action_id)
        if spec is None:
            return self._blocked(action_id, "unknown_action")
        if spec.get("kind") == "unsupported":
            return self._blocked(action_id, "unsupported_no_napcat_api")
        ok, reason = self._gate(action_id)
        if not ok:
            return self._blocked(action_id, reason)
        payload, err = self._validate(action_id, params)
        if err:
            return self._blocked(action_id, f"invalid_params:{err}")
        # 冷却/去重：目标键 = user/group/message 之一；无目标用 action 本身
        tkey = str(payload.get("group_id") or payload.get("user_id")
                   or payload.get("message_id") or "self")
        cd = self._check_cooldown(action_id, tkey)
        if cd:
            return self._blocked(action_id, cd, retry_after=cd)
        dup = self._check_dedup(action_id, payload)
        if dup:
            return self._blocked(action_id, dup)
        try:
            out = self._dispatch(action_id, payload)
        except Exception as e:                                  # noqa: BLE001
            self.stats["failed"] += 1
            out = {"status": "failed", "error": f"{type(e).__name__}: {e}"[:160]}
        result = {"action": action_id, "name": spec["name"],
                  "target": tkey, "risk": spec["risk"], **out}
        if result["status"] == "accepted":
            self.stats["executed"] += 1
            self.stats["accepted"] += 1
            self._mark_cooldown(action_id, tkey)
        elif result["status"] == "failed":
            self.stats["failed"] += 1
        self._remember(action_id, result)
        return result

    def _dispatch(self, action_id: str, p: dict) -> dict:
        """每个动作的 napcat 调用与返回解析。查询类允许一次网络重试。"""
        if action_id == "send_sticker":
            return self._call_napcat("/send_private_msg", {
                "user_id": p["user_id"],
                "message": [{"type": "image", "data": {"file": p["file"]}}]})
        if action_id == "send_face":
            return self._call_napcat("/send_private_msg", {
                "user_id": p["user_id"],
                "message": [{"type": "face", "data": {"id": str(p["face_id"])}}]})
        if action_id == "poke":
            if p.get("group_id"):
                return self._call_napcat("/group_poke", {
                    "group_id": p["group_id"], "user_id": p["user_id"]})
            return self._call_napcat("/send_poke", {"user_id": p["user_id"]})
        if action_id == "msg_emoji_like":
            return self._call_napcat("/set_msg_emoji_like", {
                "message_id": p["message_id"], "emoji_id": p["emoji_id"],
                "set": p["set"]})
        if action_id == "send_like":
            return self._call_napcat("/send_like", {
                "user_id": p["user_id"], "times": p["times"]})
        if action_id == "online_status":
            if str(p.get("text") or "").strip():
                return self._call_napcat("/set_diy_online_status", {
                    "text": str(p["text"]).strip()[:60]})
            return self._call_napcat("/set_online_status", {"status": p["status"]})
        if action_id == "input_status":
            return self._call_napcat("/set_input_status", {
                "user_id": p["user_id"], "input_status": p["input_status"]})
        if action_id == "group_sign":
            return self._call_napcat("/send_group_sign", {"group_id": p["group_id"]})
        if action_id == "upload_file":
            return self._call_napcat("/upload_private_file", {
                "user_id": p["user_id"], "file": p["file"], "name": p["name"]})
        if action_id == "msg_history":
            out = self._call_napcat("/get_friend_msg_history",
                                    {k: v for k, v in p.items()
                                     if k in ("user_id", "message_seq", "count")},
                                    retry=1)
            if out.get("status") == "accepted":
                msgs = (out.get("data") or {}).get("messages") or []
                from qq_channel import flatten_segment
                flat = []
                for m in msgs[-p["count"]:]:
                    flat.append({
                        "time": m.get("time"),
                        "sender": (m.get("sender") or {}).get("nickname")
                                  or (m.get("sender") or {}).get("user_id"),
                        "text": flatten_segment(m.get("message") or m.get("raw_message") or ""),
                    })
                out["messages"] = flat
                out["count"] = len(flat)
            return out
        if action_id == "ai_record":
            # 仅群聊（napcat 无私聊 AI 语音接口）；两步：取 URL → 群发 record 段
            step1 = self._call_napcat("/get_ai_record", {
                "group_id": p["group_id"], "character": p["character"],
                "text": p["text"]})
            if step1.get("status") != "accepted":
                return step1
            url = (step1.get("data") or {}).get("url") or ""
            if not url:
                return {"status": "failed", "error": "ai_record 未返回语音 URL"}
            return self._call_napcat("/send_group_msg", {
                "group_id": p["group_id"],
                "message": [{"type": "record", "data": {"file": url}}]})
        if action_id == "create_collection":
            return self._call_napcat("/create_collection",
                                     {k: v for k, v in p.items()
                                      if k in ("content", "propertor")})
        return {"status": "failed", "error": f"unhandled action {action_id}"}

    # ── 语义化别名（管线/测试直接可用）───────────────────────
    def send_sticker(self, user_id: int, file: str) -> dict:
        return self.execute("send_sticker", {"user_id": user_id, "file": file})

    def send_face(self, user_id: int, face_id: int) -> dict:
        return self.execute("send_face", {"user_id": user_id, "face_id": face_id})

    def poke(self, user_id: int, group_id: int = None) -> dict:
        p = {"user_id": user_id}
        if group_id:
            p["group_id"] = group_id
        return self.execute("poke", p)

    def msg_emoji_like(self, message_id, emoji_id: str, set_: bool = True) -> dict:
        return self.execute("msg_emoji_like", {"message_id": message_id,
                                               "emoji_id": emoji_id, "set": set_})

    def send_like(self, user_id: int, times: int = 1) -> dict:
        return self.execute("send_like", {"user_id": user_id, "times": times})

    def set_online_status(self, status: int = None, text: str = None) -> dict:
        return self.execute("online_status", {"status": status, "text": text})

    def set_input_status(self, user_id: int, typing: bool) -> dict:
        return self.execute("input_status", {"user_id": user_id,
                                             "input_status": 1 if typing else 0})

    def group_sign(self, group_id: int) -> dict:
        return self.execute("group_sign", {"group_id": group_id})

    def upload_file(self, user_id: int, file: str, name: str = "") -> dict:
        return self.execute("upload_file", {"user_id": user_id, "file": file,
                                            "name": name})

    def msg_history(self, user_id: int, message_seq: int = None,
                    count: int = None) -> dict:
        p = {"user_id": user_id}
        if message_seq:
            p["message_seq"] = message_seq
        if count:
            p["count"] = count
        return self.execute("msg_history", p)

    def ai_record(self, group_id: int, character: str, text: str) -> dict:
        return self.execute("ai_record", {"group_id": group_id,
                                          "character": character, "text": text})

    def create_collection(self, content: str) -> dict:
        return self.execute("create_collection", {"content": content})


# ── 能力节点注册 + 图谱属性充实（万物皆图）───────────────────────

_CAP_CATEGORY = "expression"
_RELATED = ["actions/qq_actions.py", "qq_channel.py"]

# 口语别名（语义召回命中面；进节点 aliases）
_CAP_ALIASES = {
    "send_sticker": ["表情包", "发表情包", "发张图", "斗图"],
    "send_face": ["小黄脸", "QQ表情", "内置表情"],
    "poke": ["戳一戳", "戳我", "戳戳"],
    "msg_emoji_like": ["表情回应", "消息贴表情"],
    "send_like": ["点赞", "赞我", "给我点赞"],
    "online_status": ["在线状态", "改状态", "我的状态"],
    "input_status": ["正在输入", "输入状态"],
    "group_sign": ["群签到", "打卡"],
    "upload_file": ["发文件", "传文件"],
    "msg_history": ["聊天记录", "翻记录", "历史消息"],
    "ai_record": ["AI语音", "语音条"],
    "create_collection": ["收藏"],
    "zone_post": ["发动态", "说说", "QQ空间"],
}


def _caps():
    out = []
    for aid, spec in QQ_ACTIONS.items():
        cid = f"qq_{aid}"
        aliases = [spec["name"]] + _CAP_ALIASES.get(aid, [])
        if spec.get("kind") == "unsupported":
            out.append((cid, spec["name"], spec["notes"], "missing", aliases))
        else:
            out.append((cid, spec["name"],
                        f"QQ {spec['name']}（napcat {spec['endpoint']}）。"
                        f"执行经三层闸门（默认关）；结果只到 accepted（napcat 受理），"
                        f"不虚构送达。{spec['notes']}",
                        "developing", aliases))
    return out


def ensure_qq_action_capabilities(registry=None) -> int:
    """把 QQ 动作注册为能力节点（幂等：register 对已有 id 是更新语义）。
    失败由调用方兜底，不得阻断启动。"""
    try:
        if registry is None:
            from capability_registry import get_capability_registry
            registry = get_capability_registry()
    except Exception as e:                                      # noqa: BLE001
        logger.warning(f"[qq_actions] 能力注册表不可用: {e}")
        return 0
    n = 0
    for cid, name, desc, status, aliases in _caps():
        try:
            registry.register(
                cid, name, desc, status=status, category=_CAP_CATEGORY,
                related_modules=_RELATED, related_nodes=aliases,
                dependencies=["qq_channel"],
                notes="2026-11-10 实现执行器与冷却/去重/分级；未真实环境验证，"
                      "未 acquired")
            n += 1
        except Exception as e:                                  # noqa: BLE001
            logger.warning(f"[qq_actions] 能力节点注册失败 {cid}: {e}")
    logger.info(f"[qq_actions] 能力节点注册完成: {n} 项（developing/missing）")
    return n


def sync_qq_capabilities_to_graph(kg, registry=None) -> int:
    """在 cap_registry.sync_all_to_graph 之后调用：给 能力_* 图节点补上
    动作结构属性（action_id/risk/cooldown/endpoint/last_result），
    使能力节点携带可执行语义而不只是文字描述。幂等；失败不阻断。"""
    if kg is None:
        return 0
    try:
        if registry is None:
            from capability_registry import get_capability_registry
            registry = get_capability_registry()
    except Exception as e:                                      # noqa: BLE001
        logger.debug(f"[qq_actions] 图充实跳过: {e}")
        return 0
    n = 0
    for aid, spec in QQ_ACTIONS.items():
        cid = f"qq_{aid}"
        cap = (registry._capabilities or {}).get(cid)
        if cap is None:
            continue
        node_id = f"能力_{cap['name']}"
        node = kg.nodes.get(node_id)
        if node is None:
            continue
        try:
            node.extra_attrs.update({
                "qq_action_id": aid,
                "qq_action_kind": spec["kind"],
                "qq_risk": spec["risk"],
                "qq_cooldown_s": spec["cooldown_s"],
                "qq_endpoint": spec["endpoint"],
                "qq_params_doc": spec["params_doc"],
                "qq_executor": "actions/qq_actions.py:QQActionExecutor.execute",
            })
            node.touch()
            n += 1
        except Exception as e:                                  # noqa: BLE001
            logger.debug(f"[qq_actions] 节点充实失败 {node_id}: {e}")
    return n


def record_qq_action_trace(kg, result: dict) -> str:
    """动作留痕入图（同 搜索记录/文件操作记录 约定）：procedural 节点 +
    [执行]→能力节点 边。结果进 topk 召回 = 进入回答生成的认知上下文。
    每次真实到达执行面的动作（含 failed）都留痕；blocked 不留（零事件）。"""
    if kg is None or not isinstance(result, dict):
        return ""
    if result.get("status") == "blocked":
        return ""
    try:
        aid = str(result.get("action") or "unknown")
        spec = QQ_ACTIONS.get(aid) or {}
        cap = f"qq_{aid}"
        node_id = f"QQ动作记录_{int(time.time() * 1000)}"
        from graph_model import Node, Edge
        # 隐私约束（msg_history）：消息**内容**不落图——读取与记忆写入是两个
        # 独立步骤，是否沉淀由 FAS 既有认知机制决定；留痕只存元数据。
        cap_node = None
        cap_name = None
        try:
            from capability_registry import get_capability_registry
            cap_name = ((get_capability_registry()._capabilities or {})
                        .get(cap) or {}).get("name")
        except Exception:                                       # noqa: BLE001
            pass
        if cap_name and f"能力_{cap_name}" in kg.nodes:
            cap_node = f"能力_{cap_name}"
        elif cap_name:
            cap_node = cap_name if cap_name in kg.nodes else None
        with kg._lock:                                       # 图写入与 app 管线同规
            kg.add_node(Node(
                id=node_id, weight=0.5, label="procedural",
                extra_attrs={
                    "qq_action": aid, "qq_action_name": spec.get("name", aid),
                    "status": result.get("status"), "tier": result.get("status"),
                    "target": str(result.get("target") or ""),
                    "reason": result.get("reason"),
                    "error": result.get("error"),
                    "detail": result.get("detail"),
                    "count": result.get("count"),
                }))
            if cap_node:
                kg.add_edge(Edge(src=node_id, dst=cap_node, relation="执行",
                                 weight=0.9))
            # 最近执行结果回填能力节点（可解释性：她知道自己上次做没做成）
            if cap_node and cap_node in kg.nodes:
                cn = kg.nodes[cap_node]
                cn.extra_attrs["qq_last_result"] = {
                    "ts": time.time(), "status": result.get("status"),
                    "reason": result.get("reason"), "error": result.get("error")}
                cn.touch()
        return node_id
    except Exception as e:                                      # noqa: BLE001
        logger.debug(f"[qq_actions] 留痕失败: {e}")
        return ""
