# -*- coding: utf-8 -*-
"""CollaborationBridge M0 验收（Mock Server 全流程）。

Mock：http.server ThreadingHTTPServer @ 127.0.0.1 随机端口——真 HTTP 栈
（连接/超时/状态码/认证头全真），仅"服务器内容"是桩。零外部网络、
零 LLM、零依赖安装（全标准库）。

覆盖（任务书 M0 验收链）：创建任务 → 提交执行 → 查询状态 → 获取结果
→ 中断任务；另覆盖错误语义（409/404/500/401/超时/连接拒绝/重试纪律）。
运行：python tests/test_collab_bridge.py
"""
import json
import os
import sys
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.stdout.reconfigure(encoding="utf-8")

from collab_bridge import (AgentServerClient, CollabConfig,
                           CollaborationBridge, CollabConflictError,
                           CollabConnectionError, CollabHTTPError,
                           CollabTimeoutError)

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


# ══ Mock Agent Server（可编程）═════════════════════════════════════
class MockAgentServer:
    """最小 OpenHands Agent Server 形状（端点对齐 conversation_router.py
    已核清单）。scenes 可编程：fail_next{path:code}、delay_s、require_key。
    run_counts 记录各端点收到次数（重试纪律验证）。"""

    def __init__(self, *, require_key="test-key"):
        self.require_key = require_key
        self.fail_next = {}                    # {path: [codes...] 依次弹出}
        self.delay_s = 0.0
        self.delay_path = None
        self.run_counts = {}
        self.lock = threading.Lock()
        # 会话世界：{cid: {"status": ..., "final": str|None}}
        self.convos = {}
        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), self._make_handler())
        self._srv.daemon_threads = True
        self.port = self._srv.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self._srv.serve_forever, daemon=True,
                         name="mock-agent-server").start()

    def _bump(self, key):
        with self.lock:
            self.run_counts[key] = self.run_counts.get(key, 0) + 1

    def _pop_fail(self, path):
        with self.lock:
            seq = self.fail_next.get(path)
            if seq:
                return seq.pop(0)
        return None

    def _make_handler(self):                   # 闭包工厂：返回 handler 类
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):         # 静默
                pass

            def _send(self, code, obj):
                payload = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def _authed(self):
                if outer.require_key and \
                        self.headers.get("X-Session-API-Key") \
                        != outer.require_key:
                    self._send(401, {"error": "missing session key"})
                    return False
                return True

            def do_GET(self):
                outer._bump("GET " + self.path)
                if not self._authed():
                    return
                if outer.delay_path == self.path and outer.delay_s:
                    time.sleep(outer.delay_s)
                code = outer._pop_fail(self.path)
                if code:
                    self._send(code, {"error": f"injected {code}"})
                    return
                p = self.path
                if p == "/":
                    self._send(200, {"name": "mock-agent-server"})
                elif p.startswith("/api/conversations/") \
                        and p.endswith("/agent_final_response"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    if c is None:
                        self._send(404, {"error": "no such conversation"})
                    elif c["final"] is None:
                        self._send(404, {"error": "no final response yet"})
                    else:
                        self._send(200, {"response": c["final"]})
                elif p.startswith("/api/conversations/"):
                    cid = p.rsplit("/", 1)[-1]
                    c = outer.convos.get(cid)
                    if c is None:
                        self._send(404, {"error": "no such conversation"})
                    else:
                        self._send(200, {"conversation_id": cid,
                                         "status": c["status"]})
                else:
                    self._send(404, {"error": "no route"})

            def do_POST(self):
                outer._bump("POST " + self.path)
                if not self._authed():
                    return
                ln = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(ln) or b"{}")
                if outer.delay_path == self.path and outer.delay_s:
                    time.sleep(outer.delay_s)
                code = outer._pop_fail(self.path)
                if code:
                    self._send(code, {"error": f"injected {code}"})
                    return
                p = self.path
                if p == "/api/conversations":
                    import uuid
                    cid = str(body.get("conversation_id")
                              or f"uuid-{uuid.uuid4().hex[:8]}")
                    existed = cid in outer.convos
                    with outer.lock:
                        outer.convos.setdefault(
                            cid, {"status": "idle", "final": None})
                    # 1.62.0 真实形状：ConversationInfo（id/execution_status/
                    # confirmation_policy/workspace）——wheel 源码核对
                    self._send(200 if existed else 201,
                               {"id": cid,
                                "execution_status": outer.convos[cid]["status"],
                                "confirmation_policy": {"kind": "NeverConfirm"},
                                "workspace": {"working_dir": body.get(
                                    "workspace", {}).get("working_dir", "")}})
                elif p.endswith("/run"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    if c is None:
                        self._send(404, {"error": "no such conversation"})
                    elif c["status"] == "running":
                        self._send(409, {"error": "already running"})
                    else:
                        c["status"] = "running"
                        self._send(200, {"ok": True})
                elif p.endswith("/pause"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    if c is None:
                        self._send(404, {"error": "no such conversation"})
                    else:
                        c["status"] = "paused"
                        self._send(200, {"ok": True})
                elif p.endswith("/interrupt"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    if c is None:
                        self._send(404, {"error": "no such conversation"})
                    else:
                        c["status"] = "paused"   # 源码语义：interrupt→paused
                        self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "no route"})

            def do_DELETE(self):
                outer._bump("DELETE " + self.path)
                if not self._authed():
                    return
                cid = self.path.rsplit("/", 1)[-1]
                if cid in outer.convos:
                    outer.convos.pop(cid)
                    self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "no such conversation"})

        return H

    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


# ── 复位 helper ──────────────────────────────────────────────────────
def fresh(**cfg):
    m = MockAgentServer(**({} if cfg.get("no_key") else
                           {"require_key": cfg.get("key", "test-key")}))
    c = CollabConfig(base_url=m.base, api_key=cfg.get("key", "test-key"),
                     timeout_s=cfg.get("timeout_s", 6.0),
                     get_retries=cfg.get("get_retries", 2))
    return m, c, AgentServerClient(c), CollaborationBridge(AgentServerClient(c), c)


m, cfg, client, bridge = fresh()
WORK = "E:/_collab_ws_demo"

# ══ A1 健康检查 ══════════════════════════════════════════════════
check("A1 ping 健康检查", client.ping() is True)

# ══ A2 验收链：创建 → 提交 → 状态 → 结果 ════════════════════════
t = bridge.start_task("给 Charon 桥接加重连退避", workspace_dir=WORK)
cid = t.task_id
check("A2a start_task → 创建并 running", t.state == "running" and bool(cid))
# 执行中：状态 running，尚无 final_response
s = bridge.status(cid)
check("A2b 状态查询 running", s.state == "running")
r = bridge.result(cid)
check("A2c 未完成时 result.response=None（不伪装）",
      r["response"] is None and r["task"].state == "running")
# 模拟执行完成
m.convos[cid]["status"] = "finished"
m.convos[cid]["final"] = "已加重连指数退避（初始 2s），未动投递格式。"
s = bridge.status(cid)
check("A2d 完成后状态 finished", s.state == "finished")
r = bridge.result(cid)
check("A2e final_response 可取", "指数退避" in (r["response"] or ""),
      str(r))

# ══ A3 pause / interrupt / delete ═══════════════════════════════
m.convos[cid]["status"] = "running"
t = bridge.pause_task(cid)
check("A3a pause → paused", t.state == "paused")
m.convos[cid]["status"] = "running"
t = bridge.interrupt_task(cid)
check("A3b interrupt → 即断（服务器侧 paused）", t.state == "paused")
bridge.delete_task(cid)
check("A3c delete 后台账清空", bridge.list_tasks() == []
      and cid not in m.convos)

# ══ A4 重复提交 → 409 ═══════════════════════════════════════════
t = bridge.start_task("第二号任务", workspace_dir=WORK)
cid2 = t.task_id
m.convos[cid2]["status"] = "running"           # 已在跑
try:
    client.run(cid2)
    check("A4a 重复 run → 409 Conflict 异常", False, "no raise")
except CollabConflictError as e:
    check("A4a 重复 run → 409 Conflict 异常", e.code == 409)
t2 = bridge.start_task("同 id 再 start", workspace_dir=WORK,
                       task_id=cid2)
check("A4b start 撞 running → 任务记 already_running 不炸",
      t2.state == "running" and t2.last_error == "already_running")

# ══ A5 未知 id → 404 ════════════════════════════════════════════
try:
    client.get_conversation("uuid-notexist")
    check("A5 未知 id → 404", False, "no raise")
except CollabHTTPError as e:
    check("A5 未知 id → 404", e.code == 404)

# ══ A6 服务器 500 → HTTPError 带 body ═══════════════════════════
m.fail_next["/api/conversations"] = [500]
try:
    client.create_conversation(workspace_dir=WORK)
    check("A6 500 → HTTPError 带 body", False, "no raise")
except CollabHTTPError as e:
    check("A6 500 → HTTPError 带 body", e.code == 500
          and "injected" in str(e.body))

# ══ A7 连接拒绝 → CollabConnectionError ═════════════════════════
dead = AgentServerClient(CollabConfig(base_url="http://127.0.0.1:1",
                                      timeout_s=1.0, get_retries=0))
check("A7a ping 遇连接拒绝优雅降级 False（health 同构）",
      dead.ping() is False)
try:
    dead.get_conversation("any")
    check("A7b 网络不可达 → CollabConnectionError/TimeoutError",
          False, "no raise")
except (CollabConnectionError, CollabTimeoutError) as e:
    # Windows 对未监听端口可能 RST（拒绝）也可能 DROP（超时）——
    # 两种都是"网络不可达"语义，客户端都归一为 CollabError 子类。
    check("A7b 网络不可达 → CollabConnectionError/TimeoutError",
          type(e).__name__ in ("CollabConnectionError", "CollabTimeoutError"),
          type(e).__name__)
except Exception as e:                          # noqa: BLE001
    check("A7b 网络不可达 → CollabConnectionError/TimeoutError",
          False, f"{type(e).__name__}: {e}")

# ══ A8 超时 → CollabTimeoutError ════════════════════════════════
m2, c2, cl2, _ = fresh(timeout_s=0.3)
m2.delay_path = "/api/conversations/any"
m2.delay_s = 1.2
try:
    cl2.get_conversation("any")
    check("A8 超时 → CollabTimeoutError", False, "no raise")
except CollabTimeoutError:
    check("A8 超时 → CollabTimeoutError", True)
except Exception as e:                          # noqa: BLE001
    check("A8 超时 → CollabTimeoutError", False,
          f"{type(e).__name__}: {e}")
m2.close()

# ══ A9 认证缺失 → 401 ═══════════════════════════════════════════
ck, _, cl3, _ = fresh(key="right-key")
cl3.cfg.api_key = "wrong-key"
check("A9a ping 遇 401 优雅降级 False", cl3.ping() is False)
try:
    cl3.get_conversation("any")
    check("A9b 认证错误 → 401 HTTPError", False, "no raise")
except CollabHTTPError as e:
    check("A9b 认证错误 → 401 HTTPError", e.code == 401)
ck.close()

# ══ A10 POST 不自动重试（非幂等纪律）════════════════════════════
_post_before = m.run_counts.get("POST /api/conversations", 0)
m.fail_next["/api/conversations"] = [503]
try:
    client.create_conversation(workspace_dir=WORK)
    check("A10a POST 遇 503 不重试（直接抛）", False, "no raise")
except CollabHTTPError:
    pass
check("A10b POST 到达次数=1（未自动重试，非幂等纪律）",
      m.run_counts.get("POST /api/conversations", 0) - _post_before == 1,
      str(m.run_counts))

# ══ A11 GET 短重试（前 2 次 503 → 第 3 次 200）══════════════════
probe = m.convos.get(cid2)
cid0 = next(iter(m.convos))
m.fail_next[f"/api/conversations/{cid0}"] = [503, 503]
v = client.get_conversation(cid0)
check("A11 GET 两次失败后第三次成功",
      v.get("conversation_id") == cid0
      and m.run_counts.get(f"GET /api/conversations/{cid0}", 0) == 3,
      str(m.run_counts))

# ══ A12 配置外置 from_env ═══════════════════════════════════════
env = {"FAS_COLLAB_SERVER_URL": "http://127.0.0.1:9999",
       "FAS_COLLAB_API_KEY": "k2", "FAS_COLLAB_TIMEOUT_S": "9.5",
       "FAS_COLLAB_WORKSPACE": "E:/ws"}
c_env = CollabConfig.from_env(env)
check("A12 from_env 四项全读", c_env.base_url == "http://127.0.0.1:9999"
      and c_env.api_key == "k2" and c_env.timeout_s == 9.5
      and c_env.workspace_dir == "E:/ws")

# ══ A13 Bridge 台账与列表 ═══════════════════════════════════════
names = [t.task_id for t in bridge.list_tasks()]
check("A13 台账可列（含已删任务之外的全部）", cid2 in names)

# ══ A14 无 response 不伪装（404 → None）═════════════════════════
r = bridge.result(cid2)
check("A14 final_response 404 → None（服务器确无结果）",
      r["response"] is None and r["raw"] is None)

# ══ A15 create 幂等（同 id 二次 create → 200 同 id）═════════════
v1 = client.create_conversation(workspace_dir=WORK)
before = m.run_counts.get("POST /api/conversations", 0)
v2 = client.create_conversation(workspace_dir=WORK,
                                conversation_id=v1["id"])
check("A15 幂等 create（已存在 → 200 不新建，真实键=id）",
      v2["id"] == v1["id"]
      and m.run_counts.get("POST /api/conversations", 0) == before + 1)

# ══ B 真实响应样例（openhands-agent-server 1.62.0 wheel 源码级核对）═══
from collab_bridge import AgentServerClient as _ASC

# B1 ConversationInfo 真实形状（as.whl models.py：_ConversationInfoBase +
# ConversationInfo）：id=UUID、execution_status=ConversationExecutionStatus、
# confirmation_policy 默认 NeverConfirm、workspace={"working_dir":…}
info_real = {
    "id": "3f9d2c1e-8a7b-4c6d-9e2f-1a2b3c4d5e6f",
    "execution_status": "idle",
    "confirmation_policy": {"kind": "NeverConfirm"},
    "workspace": {"working_dir": WORK},
    "max_budget_per_run": None,
    "agent": {"llm": {"model": "openhands/claude", "usage_id": "agent"}},
}
check("B1 真实 ConversationInfo → execution_status 解析",
      _ASC.conv_state(info_real) == "idle")

# B2 全部 8 个 ConversationExecutionStatus 枚举值逐一解析
# （sdk.whl conversation/state.py:51-63 wheel 核对）
ok_all = all(_ASC.conv_state({"execution_status": st}) == st
             for st in _ASC.EXEC_STATUSES)
check("B2 8 个真实状态值逐一透传（含 waiting_for_confirmation/"
      "stuck/error/deleting）", ok_all)

# B2b 未知未来状态值 → 如实透传字符串（不白名单过滤、不伪装）
check("B2b 未来新增状态值照样透传",
      _ASC.conv_state({"execution_status": "some_future_state"})
      == "some_future_state")

# B3 AgentResponseResult 真实形状 {"response": str}：空串=尚无
# （as.whl models.py AgentResponseResult + event_service 核对）——
# 造一个 final="" 的会话验证空串归 None
m3, c3, cl3, br3 = fresh()
v3 = cl3.create_conversation(workspace_dir=WORK)
cid3 = v3["id"]
m3.convos[cid3]["final"] = ""                      # 尚无最终回复（空串）
check("B3 空串 response → None（不伪装成已回复）",
      cl3.final_response(cid3) is None)
m3.close()

# B4 真实形状全链：create（execution_status=idle）→ running → finished
t_b = bridge.start_task("真实形状冒烟", workspace_dir=WORK)
cid_b = t_b.task_id
check("B4a create 响应（真实形状）→ Bridge 状态 running",
      t_b.state == "running")
m.convos[cid_b]["status"] = "finished"
m.convos[cid_b]["final"] = "目录共 7 个文件：3 个 py、2 个 md、2 个 json。"
r_b = bridge.result(cid_b)
check("B4b 真实形状 result 链路（finished + response 文本）",
      r_b["task"].state == "finished"
      and "7 个文件" in (r_b["response"] or ""), str(r_b))

# B5 max_budget_per_run 是 1.62.0 请求模型原生字段（ConversationConfig，
# wheel 核对）——client 参数支持透传（Bridge 层透传属 M1）
import inspect
check("B5 create_conversation 支持 max_budget_per_run 参数",
      "max_budget_per_run" in inspect.signature(
          AgentServerClient.create_conversation).parameters)

m.close()
ck.close()

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
