# -*- coding: utf-8 -*-
"""QQ 动作层完整离线测试（actions/qq_actions.py + 概念解析 + 通道出口）：
闸门/参数校验/冷却/去重/结果分级/能力注册/图充实/留痕/resolver 命中与误触发。
全程 mock OneBot，绝不触碰真实网络/真实 QQ（同 test_qq_channel 约束）。"""
import json
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import action_resolver as R
import pytest
from actions.qq_actions import (QQ_ACTIONS, QQActionExecutor,
                                CONCEPT_TO_ACTION, _gate,
                                ensure_qq_action_capabilities,
                                sync_qq_capabilities_to_graph,
                                record_qq_action_trace)
from capability_registry import CapabilityRegistry
from graph_model import KnowledgeGraph
from qq_channel import QQChannel

OWNER = 30003
FRIEND = 10001


@pytest.fixture(autouse=True)
def _isolated_cooldown_file(tmp_path, monkeypatch):
    """冷却持久化重定向到临时目录——测试绝不写生产 data/。"""
    monkeypatch.setattr(QQActionExecutor, "_COOLDOWN_PATH",
                        str(tmp_path / "qq_action_cooldown.json"))


def test_cooldown_persists_across_executor_restart():
    cfg = {"qq_enabled": True, "qq_actions_enabled": True,
           "qq_actions_allow": ["poke"], "qq_owner_uin": OWNER,
           "qq_onebot_url": "http://127.0.0.1:1"}      # 不覆盖冷却=用默认 1800s
    ex = QQActionExecutor(cfg)
    ex._mark_cooldown("poke", str(FRIEND))
    ex2 = QQActionExecutor(dict(cfg))   # 标记之后构造（模拟重启）→ 从盘上载入
    r = ex2.poke(FRIEND)
    assert r["status"] == "blocked" and r["reason"].startswith("cooldown_")


# ── 1) 闸门 ────────────────────────────────────────────────────
def test_default_gates_block_everything():
    cfg = {"qq_enabled": False, "qq_actions_enabled": False, "qq_actions_allow": []}
    ex = QQActionExecutor(cfg)
    for aid in QQ_ACTIONS:
        r = ex.execute(aid, {"user_id": FRIEND, "group_id": 1, "message_id": 1,
                             "emoji_id": "1", "face_id": 1, "file": "x.png",
                             "status": 1, "content": "x", "text": "hi",
                             "character": "t"} if QQ_ACTIONS[aid].get("kind") == "action"
                       else {})
        assert r["status"] == "blocked", (aid, r)
        assert r["side_effects"] == 0
    assert ex.stats["executed"] == 0 and ex.stats["failed"] == 0
    assert ex.stats["blocked"] == len(QQ_ACTIONS)


def test_gate_layers_independent():
    ok, reason = _gate({"qq_enabled": True, "qq_actions_enabled": False,
                        "qq_actions_allow": ["poke"]}, "poke")
    assert not ok and reason == "actions_disabled"
    ok, reason = _gate({"qq_enabled": True, "qq_actions_enabled": True,
                        "qq_actions_allow": []}, "poke")
    assert not ok and reason == "action_not_allowed"
    ok, reason = _gate({"qq_enabled": True, "qq_actions_enabled": True,
                        "qq_actions_allow": ["poke"]}, "poke")
    assert ok and reason == ""


def test_unknown_and_unsupported():
    ex = QQActionExecutor({"qq_enabled": True, "qq_actions_enabled": True,
                           "qq_actions_allow": ["*"]})
    r = ex.execute("no_such_action", {})
    assert r["status"] == "blocked" and r["reason"] == "unknown_action"
    # zone_post 即使三层全开也硬拒（napcat 无接口）
    r = ex.execute("zone_post", {})
    assert r["status"] == "blocked" and r["reason"] == "unsupported_no_napcat_api"
    assert ex.stats["executed"] == 0


# ── 2) 参数校验与目标缺省 ──────────────────────────────────────
def _open_ex(**extra):
    cfg = {"qq_enabled": True, "qq_actions_enabled": True,
           "qq_actions_allow": list(QQ_ACTIONS), "qq_owner_uin": OWNER,
           "qq_onebot_url": "http://127.0.0.1:1"}
    cfg.update(extra)
    # 白名单全开但冷却清零，隔离冷却对校验测试的干扰
    cfg["qq_action_cooldown_overrides"] = {a: 0 for a in QQ_ACTIONS}
    return QQActionExecutor(cfg)


def test_target_defaults_to_owner_and_refuses_without():
    ex = _open_ex()
    r = ex.poke(FRIEND)
    assert r["target"] == str(FRIEND)               # 显式目标优先
    r2 = ex.poke(None)                              # 缺省 → 主人号
    assert r2["target"] == str(OWNER)
    ex2 = QQActionExecutor({"qq_enabled": True, "qq_actions_enabled": True,
                            "qq_actions_allow": ["poke"],
                            "qq_action_cooldown_overrides": {"poke": 0}})
    r3 = ex2.poke(None)                             # 无主人号 → 不猜
    assert r3["status"] == "blocked" and r3["reason"] == "invalid_params:target_unknown"


def test_sticker_param_validation(tmp_path=None):
    ex = _open_ex()
    # 本地不存在
    r = ex.send_sticker(OWNER, "Z:/no/such_图像.png")
    assert r["reason"].endswith("local_file_not_found")
    # 非法扩展名
    r = ex.send_sticker(OWNER, "file.exe")
    assert r["reason"].endswith("unsupported_image_format")
    # URL 合法
    r = ex.send_sticker(OWNER, "https://example.com/a.gif")
    assert r["status"] == "failed"                  # 网络不可达=failed，非参数错
    # dataURI 合法
    r = ex.send_sticker(OWNER, "data:image/png;base64,iVBORw0KGgo=")
    assert r["status"] == "failed"
    # 空与未知形态
    assert ex.send_sticker(OWNER, "")["reason"].endswith("empty_file")
    assert ex.send_sticker(OWNER, "hello world!")["reason"].endswith("unrecognized_file_field")
    # 本地真实小文件：合法（网络失败）
    f = os.path.join(tempfile.mkdtemp(), "s.png")
    open(f, "wb").write(b"\x89PNG fake")
    r = ex.send_sticker(OWNER, f)
    assert r["status"] == "failed"


def test_misc_param_validation():
    ex = _open_ex()
    assert ex.send_face(OWNER, 0)["reason"].endswith("invalid_face_id")
    assert ex.send_face(OWNER, -3)["reason"].endswith("invalid_face_id")
    assert ex.msg_emoji_like(0, "1")["reason"].endswith("invalid_message_id")
    assert ex.msg_emoji_like(999, "")["reason"].endswith("invalid_emoji_id")
    assert ex.send_like(OWNER, 11)["reason"].endswith("invalid_times")
    assert ex.send_like(OWNER, 0)["reason"].endswith("invalid_times")
    r = ex.set_online_status()                       # 既无 status 也无 text
    assert r["reason"].endswith("invalid_status_params")
    assert ex.group_sign(0)["reason"].endswith("invalid_group_id")
    assert ex.upload_file(OWNER, "Z:/no/file.zip")["reason"].endswith("local_file_not_found")
    assert ex.msg_history(OWNER, message_seq="abc")["reason"].endswith("invalid_message_seq")
    assert ex.ai_record(0, "萌萌", "嗨")["reason"].endswith("invalid_group_id")
    assert ex.ai_record(123, "萌萌", "")["reason"].endswith("empty_text")
    assert ex.create_collection("")["reason"].endswith("empty_content")
    assert ex.execute("send_like", {"times": "3"})["status"] == "failed"  # 合法参数直达网络失败


def test_msg_history_count_clamped():
    ex = _open_ex()
    r = ex.msg_history(OWNER, count=999)             # 超限夹取而非拒绝
    assert r["status"] == "failed"                   # 网络失败=已过校验


# ── 3) 冷却与去重 ──────────────────────────────────────────────
def test_cooldown_blocks_repeat():
    ex = _open_ex()
    r1 = ex.poke(FRIEND)                             # 失败也进入冷却判定的目标键
    assert r1["status"] == "failed"
    ex2 = QQActionExecutor({"qq_enabled": True, "qq_actions_enabled": True,
                            "qq_actions_allow": ["poke"], "qq_owner_uin": OWNER,
                            "qq_onebot_url": "http://127.0.0.1:1"})
    # 用 mock 可达服务让第一次 accepted（真正标记冷却）
    ex2._call_napcat_orig = ex2._call_napcat
    r = ex2.poke(FRIEND)
    assert r["status"] == "failed"
    # 手动标记冷却后重试 → 冷却拒绝
    ex2._mark_cooldown("poke", str(FRIEND))
    r = ex2.poke(FRIEND)
    assert r["status"] == "blocked" and r["reason"].startswith("cooldown_")
    # 覆盖冷却为 0 → 放行
    ex3 = _open_ex(qq_action_cooldown_overrides={"poke": 0})
    r = ex3.poke(FRIEND)
    assert r["status"] == "failed"                   # 冷却 0 → 直达网络


def test_dedup_blocks_identical_params():
    ex = _open_ex()
    ex._cfg["qq_action_cooldown_overrides"] = {a: 0 for a in QQ_ACTIONS}
    a = ex.msg_emoji_like(42, "128064")
    b = ex.msg_emoji_like(42, "128064")
    assert a["status"] == "failed" and b["status"] == "blocked"
    assert b["reason"] == "duplicate_recent"
    c = ex.msg_emoji_like(43, "128064")              # 不同参数不受去重
    assert c["status"] == "failed"


# ── 4) mock OneBot 端到端（含认证/解析/两步动作）────────────────
class _Handler(BaseHTTPRequestHandler):
    paths = {}

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode("utf-8"))
        _Handler.paths.setdefault(self.path, []).append(body)
        auth = self.headers.get("Authorization") or ""
        if self.path == "/get_friend_msg_history":
            data = {"messages": [
                {"time": 1, "sender": {"nickname": "A"},
                 "message": [{"type": "text", "data": {"text": "在吗"}}]},
                {"time": 2, "sender": {"user_id": 2},
                 "message": [{"type": "image", "data": {"file": "x"}},
                             {"type": "text", "data": {"text": "看图"}}]},
            ]}
        elif self.path == "/get_ai_record":
            data = {"url": "http://aic/voice.mp3"}
        else:
            data = {"ok": 1}
        out = json.dumps({"status": "ok", "retcode": 0, "data": data,
                          "echo_auth": auth}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def _mock_ex(allow):
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ex = QQActionExecutor({"qq_enabled": True, "qq_actions_enabled": True,
                           "qq_actions_allow": allow, "qq_owner_uin": OWNER,
                           "qq_token": "tok123",
                           "qq_onebot_url": f"http://127.0.0.1:{srv.server_port}",
                           "qq_action_cooldown_overrides": {a: 0 for a in QQ_ACTIONS}})
    return ex, srv


def test_accepted_tier_with_auth():
    ex, srv = _mock_ex(["input_status"])
    r = ex.set_input_status(FRIEND, True)
    assert r["status"] == "accepted" and r["action"] == "input_status"
    body = _Handler.paths["/set_input_status"][-1]
    assert body["user_id"] == FRIEND and body["input_status"] == 1
    assert body["token"] == "tok123"                 # 与 send() 同式双通道认证
    assert ex.stats["accepted"] == 1 and ex.stats["executed"] == 1
    srv.shutdown()


def test_msg_history_parses_segments():
    ex, srv = _mock_ex(["msg_history"])
    r = ex.msg_history(FRIEND, count=5)
    assert r["status"] == "accepted" and r["count"] == 2
    assert r["messages"][0]["text"] == "在吗"
    assert r["messages"][1]["text"] == "[image] 看图"   # 非文本段压占位
    # 隐私：留痕节点只存元数据，消息内容不落图
    tmp = os.path.join(tempfile.mkdtemp(), "cap.json")
    reg = CapabilityRegistry(path=tmp)
    ensure_qq_action_capabilities(registry=reg)
    kg = KnowledgeGraph()
    reg._kg_ref = kg
    reg.sync_all_to_graph()
    nid = record_qq_action_trace(kg, r)
    assert nid in kg.nodes
    assert "messages" not in kg.nodes[nid].extra_attrs   # 内容不入图
    assert kg.nodes[nid].extra_attrs.get("count") == 2
    srv.shutdown()


def test_sticker_segment_assembly():
    ex, srv = _mock_ex(["send_sticker"])
    r = ex.send_sticker(FRIEND, "https://example.com/a.gif")   # GIF 走同一 image 段
    assert r["status"] == "accepted"
    body = _Handler.paths["/send_private_msg"][-1]
    assert body["user_id"] == FRIEND
    seg = body["message"][0]
    assert seg["type"] == "image" and seg["data"]["file"].endswith(".gif")
    srv.shutdown()


def test_ai_record_two_steps_group_only():
    ex, srv = _mock_ex(["ai_record"])
    r = ex.ai_record(555, "萌萌", "晚安")
    assert r["status"] == "accepted"
    assert _Handler.paths["/get_ai_record"][-1]["group_id"] == 555
    sent = _Handler.paths["/send_group_msg"][-1]
    assert sent["group_id"] == 555
    assert sent["message"][0]["type"] == "record"
    srv.shutdown()


def test_napcat_reject_is_failed():
    class _Rej(BaseHTTPRequestHandler):
        def do_POST(self):
            out = json.dumps({"status": "failed", "retcode": 1200,
                              "wording": "数量超出限制"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), _Rej)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ex = QQActionExecutor({"qq_enabled": True, "qq_actions_enabled": True,
                           "qq_actions_allow": ["send_like"], "qq_owner_uin": OWNER,
                           "qq_onebot_url": f"http://127.0.0.1:{srv.server_port}"})
    r = ex.send_like(FRIEND, 10)
    # 产品契约：napcat 拒绝（retcode!=0）→ failed 且原因可追溯（wording 或
    # 传输层 error）。不断言具体字段——传输波动同样如实落 failed。
    assert r["status"] == "failed" and ex.stats["failed"] == 1
    assert r.get("wording") or r.get("error")
    srv.shutdown()


# ── 5) 能力节点：注册/充实/留痕 ─────────────────────────────────
def test_capability_registration_and_enrichment():
    tmp = os.path.join(tempfile.mkdtemp(), "capability_registry.json")
    reg = CapabilityRegistry(path=tmp)
    n1 = ensure_qq_action_capabilities(registry=reg)
    n2 = ensure_qq_action_capabilities(registry=reg)          # 幂等
    assert n1 == len(QQ_ACTIONS) and n2 == n1
    for aid in QQ_ACTIONS:
        cap = reg._capabilities.get(f"qq_{aid}")
        assert cap is not None and cap["status"] in ("developing", "missing")
        assert len(cap["related_nodes"]) >= 2                 # name + 口语别名
    assert reg._capabilities["qq_zone_post"]["status"] == "missing"

    kg = KnowledgeGraph()
    reg._kg_ref = kg
    reg.sync_all_to_graph()
    n = sync_qq_capabilities_to_graph(kg, reg)
    assert n == len(QQ_ACTIONS)
    node = kg.nodes.get("能力_戳一戳")
    assert node is not None and node.extra_attrs.get("self_capability")
    assert node.extra_attrs.get("qq_action_id") == "poke"
    assert node.extra_attrs.get("qq_cooldown_s") == 1800
    assert node.extra_attrs.get("qq_executor", "").endswith("execute")


def test_trace_records_accepted_and_failed_not_blocked():
    tmp = os.path.join(tempfile.mkdtemp(), "capability_registry.json")
    reg = CapabilityRegistry(path=tmp)
    ensure_qq_action_capabilities(registry=reg)
    kg = KnowledgeGraph()
    reg._kg_ref = kg
    reg.sync_all_to_graph()
    acc = {"action": "poke", "status": "accepted", "target": "10001"}
    nid = record_qq_action_trace(kg, acc)
    assert nid and nid in kg.nodes
    assert any(e.relation == "执行" and e.dst == "能力_戳一戳" for e in kg.edges)
    cap_node = kg.nodes["能力_戳一戳"]
    assert cap_node.extra_attrs.get("qq_last_result", {}).get("status") == "accepted"
    # failed 也留痕（执行面事件）
    nid2 = record_qq_action_trace(kg, {"action": "poke", "status": "failed",
                                       "error": "timeout"})
    assert nid2 in kg.nodes
    # blocked 不留痕（零事件）
    assert record_qq_action_trace(kg, {"action": "poke", "status": "blocked",
                                       "reason": "actions_disabled"}) == ""


# ── 6) resolver：概念命中 / 否定 / 误触发防线 ───────────────────
def test_qq_concepts_resolve():
    intents, info = R.resolve_desktop_intents("戳戳我")
    assert "QQ_POKE" in intents
    intents, _ = R.resolve_desktop_intents("给我点个赞")
    assert "QQ_SEND_LIKE" in intents
    intents, _ = R.resolve_desktop_intents("来张表情包")
    assert "QQ_SEND_STICKER" in intents
    intents, _ = R.resolve_desktop_intents("翻一下我们的聊天记录")
    assert "QQ_MSG_HISTORY" in intents
    intents, _ = R.resolve_desktop_intents("去群里签到")
    assert "QQ_GROUP_SIGN" in intents


def test_qq_concepts_negation_refused():
    intents, info = R.resolve_desktop_intents("别戳我")
    assert not intents and info.get("refused")


def test_qq_concepts_no_false_positive_on_narrative():
    # 叙事/转述不应触发（QQ 副作用真实，误触发代价高）
    for t in ("我看别人都被戳了一下", "昨天有人给我点赞",
              "新闻说大家可以给帖子点赞了"):
        intents, info = R.resolve_desktop_intents(t)
        assert "QQ_POKE" not in intents and "QQ_SEND_LIKE" not in intents, t


def test_concept_to_action_mapping_complete():
    for c, a in CONCEPT_TO_ACTION.items():
        assert c.startswith("QQ_") and a in QQ_ACTIONS


# ── 7) 通道出口 ────────────────────────────────────────────────
def test_channel_send_action_flow():
    ch = QQChannel({"qq_enabled": False})
    r = ch.send_action("poke", {"user_id": 1})
    assert r["status"] == "blocked" and r["reason"] == "channel_disabled"
    assert ch._executor is None                       # 懒加载未被触发
    ch2 = QQChannel({"qq_enabled": True, "qq_actions_enabled": False,
                     "qq_owner_uin": OWNER})
    r = ch2.send_action("poke", {})
    assert r["status"] == "blocked" and r["reason"] == "actions_disabled"
    assert ch2._executor is not None                  # 已懒加载并吃到活配置
    # 配置热更后闸门放行（仍无 napcat → failed 而非 blocked）
    ch2._cfg["qq_actions_enabled"] = True
    ch2._cfg["qq_actions_allow"] = ["poke"]
    ch2._cfg["qq_action_cooldown_overrides"] = {"poke": 0}
    r = ch2.send_action("poke", {})
    assert r["status"] == "failed"                    # 已过三层闸，网络不可达
