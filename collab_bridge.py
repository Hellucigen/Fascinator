# -*- coding: utf-8 -*-
"""collab_bridge — FAS ↔ OpenHands Agent Server 最小连接层（M0，2026-11-18）。

依据 docs/audits/FAS_EXTERNAL_AGENT_COLLABORATION_RESEARCH.md（第一阶段研究）。
M0 边界（诚实声明）：
  · 只验证外部执行能力能否稳定接入——不接生活循环、不接认知图、
    不新增 activity kind、不动表达系统。
  · OpenHands Agent Server 侧端点形状来自其 agent_server 源码
    （conversation_router.py，已核）；返回体字段解析取宽容策略
    （status/state 双读）——真实服务器字段名尚未真机验证（标注于
    研究报告"尚未验证"项）。
  · 纯标准库（urllib/http.server），零新依赖。

参考范式：sts2_sim/live_session.py 的 ModTransport（urllib + 错误分类
+ 短重试）与 pc_autonomy 的"想做→能做→有量级"发起纪律。

错误语义（任务书 M0 §6）：
  CollabConnectionError  连接拒绝/DNS（GET 可短重试，POST 一律不自动重试
                         ——run 非幂等，重复执行比失败更危险）
  CollabTimeoutError     超时
  CollabHTTPError        带 code/body 的 HTTP 错误（404/401/500…）
  CollabConflictError    409 重复提交（run 已在跑）——HTTPError 子类
"""
from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

__all__ = ["CollabConfig", "AgentServerClient", "CollaborationBridge",
           "CollabError", "CollabConnectionError", "CollabTimeoutError",
           "CollabHTTPError", "CollabConflictError"]


# ── 异常 ─────────────────────────────────────────────────────────────
class CollabError(Exception):
    def __init__(self, msg: str, *, body=None):
        super().__init__(msg)
        self.body = body


class CollabConnectionError(CollabError):
    pass


class CollabTimeoutError(CollabError):
    pass


class CollabHTTPError(CollabError):
    def __init__(self, code: int, msg: str, *, body=None):
        super().__init__(f"HTTP {code}: {msg}", body=body)
        self.code = int(code)


class CollabConflictError(CollabHTTPError):
    """409 重复提交（conversation 已在运行等）。"""


# ── 配置（外置：构造 > 环境变量 > 出厂值）────────────────────────────
@dataclass
class CollabConfig:
    base_url: str = "http://127.0.0.1:8020"   # Agent Server 地址
    api_key: str = ""                          # X-Session-API-Key（空=不发头）
    timeout_s: float = 6.0                     # 单请求超时
    get_retries: int = 2                       # GET 短重试次数（POST 不重试）
    retry_gap_s: float = 0.5
    workspace_dir: str = ""                    # 默认工作区（指向工作副本！）
    # M4.2：server 持久化根目录（server cwd 下的 workspace 目录，同机
    # 部署可读）——get_usage 从其 conversations/<id>/events 读真实
    # token 观测。空=usage 不可观测（get_usage 归 None，不编造）。
    server_root: str = "workspace"

    @classmethod
    def from_env(cls, env=None) -> "CollabConfig":
        e = env if env is not None else os.environ
        return cls(
            base_url=str(e.get("FAS_COLLAB_SERVER_URL")
                         or cls.base_url),
            api_key=str(e.get("FAS_COLLAB_API_KEY") or ""),
            timeout_s=float(e.get("FAS_COLLAB_TIMEOUT_S") or cls.timeout_s),
            workspace_dir=str(e.get("FAS_COLLAB_WORKSPACE") or ""),
            server_root=str(e.get("FAS_COLLAB_SERVER_ROOT") or
                            cls.server_root),
        )


# ── REST 客户端（OpenHands Agent Server）────────────────────────────
class AgentServerClient:
    """薄 REST 客户端：方法名对齐 agent_server 端点（研究报告 §2.1）。
    不做语义加工——返回原始 dict，让上层决定怎么解读。"""

    def __init__(self, config: CollabConfig = None):
        self.cfg = config or CollabConfig()
        self.base = self.cfg.base_url.rstrip("/")

    # ── 底层请求（ModTransport 形状）──
    def _req(self, method: str, path: str, body=None,
             *, retries: int = None, timeout_s: float = None) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json"}
        if self.cfg.api_key:
            headers["X-Session-API-Key"] = self.cfg.api_key
        req = urllib.request.Request(self.base + path, data=data,
                                     method=method, headers=headers)
        to = float(timeout_s) if timeout_s else self.cfg.timeout_s
        n = self.cfg.get_retries if retries is None else retries
        attempt = 0
        while True:
            try:
                with urllib.request.urlopen(req, timeout=to) as r:
                    raw = r.read().decode("utf-8", "replace")
                    return json.loads(raw) if raw.strip() else {}
            except urllib.error.HTTPError as e:
                # GET 的 5xx 幂等可短重试（ModTransport 同款纪律）；
                # POST 一律不重试（非幂等），4xx 是确定性错误不重试。
                # 计数统一由 finally 递增（2026-11-18 双计实锤：except
                # 手动 +1 与 finally 叠加，名义 2 次实际 1 次）。
                if method == "GET" and e.code in (500, 502, 503, 504) \
                        and attempt < n:
                    time.sleep(self.cfg.retry_gap_s)
                    continue
                try:
                    ebody = json.loads(e.read().decode("utf-8", "replace"))
                except Exception:                    # noqa: BLE001
                    ebody = None
                cls = CollabConflictError if e.code == 409 else CollabHTTPError
                raise cls(e.code, str(e.reason), body=ebody) from None
            except (socket.timeout, TimeoutError) as e:
                raise CollabTimeoutError(
                    f"timeout after {self.cfg.timeout_s}s: {path}") from None
            except urllib.error.URLError as e:
                reason = getattr(e, "reason", e)
                if isinstance(reason, (socket.timeout, TimeoutError)):
                    raise CollabTimeoutError(
                        f"timeout after {self.cfg.timeout_s}s: {path}") from None
                # GET 幂等可短重试（ModTransport 同款）；POST 一律不重试
                if method == "GET" and attempt < n:
                    time.sleep(self.cfg.retry_gap_s)
                    continue
                raise CollabConnectionError(
                    f"{type(reason).__name__}: {reason}") from None
            finally:
                attempt += 1

    # ── 端点（conversation_router.py 已核形状）──
    def ping(self) -> bool:
        """GET / 服务器信息——健康检查（ModTransport.health 同构）。"""
        try:
            return bool(self._req("GET", "/"))
        except CollabError:
            return False

    def create_conversation(self, *, agent_spec=None, workspace_dir=None,
                            conversation_id: str = None,
                            agent_settings: dict = None,
                            initial_message: dict = None,
                            max_budget_per_run: float = None) -> dict:
        """POST /api/conversations（幂等：已存在 → 200；新建 → 201）。
        1.62.0 请求模型 StartConversationRequest(ConversationConfig)：
        agent 三选一（agent/agent_profile_id/agent_settings）、
        workspace={"working_dir":…}（官方示例同形）、
        initial_message、max_budget_per_run（原生预算闸）。"""
        body = {}
        if agent_spec is not None:
            body["agent"] = agent_spec
        if agent_settings is not None:
            body["agent_settings"] = agent_settings
        wd = workspace_dir or self.cfg.workspace_dir
        if wd:
            body["workspace"] = {"working_dir": wd}
        if initial_message is not None:
            body["initial_message"] = initial_message
        if max_budget_per_run is not None:
            body["max_budget_per_run"] = max_budget_per_run
        if conversation_id:
            body["conversation_id"] = conversation_id
        # M4.2 实锤（2026-11-21）：真实 server 的 create 端点（工具
        # 加载+系统提示构建）单 worker 被 agent 运行占用时 >6s——
        # 全局 6s 超时会把"已创建但响应慢"误判为失败（重复 create）。
        # create 放宽到 60s（POST 不重试，超时=如实失败）
        return self._req("POST", "/api/conversations", body,
                         timeout_s=float(os.environ.get(
                             "FAS_COLLAB_CREATE_TIMEOUT_S", "60")))

    def run(self, conversation_id: str) -> dict:
        """POST /{id}/run —— 后台起跑；已在跑 → 409 Conflict。"""
        return self._req(
            "POST", f"/api/conversations/{conversation_id}/run", {})

    def get_conversation(self, conversation_id: str) -> dict:
        return self._req("GET", f"/api/conversations/{conversation_id}")

    # 真实状态枚举（openhands-agent-server 1.62.0，sdk/conversation/state.py
    # ConversationExecutionStatus——wheel 源码级核对，2026-11-18）
    EXEC_STATUSES = ("idle", "running", "paused", "waiting_for_confirmation",
                     "finished", "error", "stuck", "deleting")

    @staticmethod
    def conv_state(info: dict) -> str:
        """解析会话状态。1.62.0 实际字段=execution_status
        （ConversationInfo，wheel 源码核对）；旧字段名做兼容读取兜底，
        全部缺失→unknown（绝不伪装）。"""
        if not isinstance(info, dict):
            return "unknown"
        v = info.get("execution_status") or info.get("status") \
            or info.get("state")
        if isinstance(v, str) and v:
            return v
        inner = info.get("state") or {}
        if isinstance(inner, dict):
            v = inner.get("execution_status") or inner.get("status")
            if isinstance(v, str) and v:
                return v
        return "unknown"

    def final_response(self, conversation_id: str) -> dict | None:
        """GET /{id}/agent_final_response → AgentResponseResult。
        1.62.0 实际形状 {"response": str}：**空串=尚无最终回复**（源码
        核对 event_service.get_agent_final_response）——空串归 None
        （不伪装成已回复）；404（部分部署无此路由）同样归 None。"""
        try:
            resp = self._req(
                "GET", f"/api/conversations/{conversation_id}"
                       "/agent_final_response")
        except CollabHTTPError as e:
            if e.code == 404:
                return None
            raise
        if isinstance(resp, dict) and not str(resp.get("response") or ""):
            return None                        # 空串=尚无（不伪装）
        return resp

    def pause(self, conversation_id: str) -> dict:
        return self._req("POST",
                         f"/api/conversations/{conversation_id}/pause", {})

    def interrupt(self, conversation_id: str) -> dict:
        return self._req("POST",
                         f"/api/conversations/{conversation_id}/interrupt",
                         {})

    def delete(self, conversation_id: str) -> dict:
        return self._req("DELETE",
                         f"/api/conversations/{conversation_id}")

    # ── R-协作 M4.2：成本观测（usage）──
    # REST API 不暴露 stats（ConversationInfo 无该字段）——usage 只在
    # WS 推送与 server 持久化 events 里。同机部署（默认形态）下从
    # persistence events 读真实观测值；读不到归 None（不可观测——
    # 绝不编造）。LiteLLM 对无价格表条目的自定义 provider 返回
    # completion_cost=0 → accumulated_cost 恒 0（M4.1 实锤）：
    # **token 用量可观测 ≠ 费用可计算 ≠ 预算闸生效**，三层分开报告。
    def get_usage(self, conversation_id: str) -> dict | None:
        """读取会话累计 token 用量（server 端真实观测）。
        返回 {prompt_tokens, completion_tokens, total_tokens,
        accumulated_cost, max_budget_per_run, cost_observable} 或 None。
        accumulated_cost 恒 0 时 cost_observable=False（费用不可计算）。"""
        import glob as _glob
        root = self.cfg.server_root
        if not root:
            return None
        cid = str(conversation_id)
        # M4.2 实锤：REST 返回 UUID 带连字符，events 目录名是
        # uuid4().hex（无连字符）——两种形式都试
        cid_forms = [cid, cid.replace("-", "")]
        ev_dir = None
        for c in cid_forms:
            d = os.path.join(root, "conversations", c, "events")
            if os.path.isdir(d):
                ev_dir = d
                break
        if not ev_dir:
            return None
        # events 按 event-NNNNN-uuid.json 序号递增——倒序扫，找到
        # 最近的 stats 快照即返回（ConversationStateUpdateEvent）
        for p in sorted(_glob.glob(os.path.join(ev_dir, "*.json")),
                        reverse=True):
            try:
                with open(p, encoding="utf-8") as f:
                    e = json.load(f)
            except Exception:                  # noqa: BLE001
                continue
            if e.get("kind") == "ConversationStateUpdateEvent" \
                    and e.get("key") == "stats":
                m = ((e.get("value") or {}).get("usage_to_metrics") or {})
                met = next(iter(m.values()), None) if m else None
                if not isinstance(met, dict):
                    return None
                tu = met.get("accumulated_token_usage") or {}
                pt = int(tu.get("prompt_tokens") or 0)
                ct = int(tu.get("completion_tokens") or 0)
                cost = float(met.get("accumulated_cost") or 0.0)
                return {"prompt_tokens": pt, "completion_tokens": ct,
                        "total_tokens": pt + ct,
                        "accumulated_cost": cost,
                        "max_budget_per_run":
                            met.get("max_budget_per_task"),
                        "cost_observable": cost > 0.0,
                        "source": "server_events"}
        return None


# ── Bridge 层（FAS 侧语义：提案→起跑→台账→结果）────────────────────
@dataclass
class CollabTask:
    task_id: str
    brief: str
    workspace_dir: str
    agent: str = "openhands"
    state: str = "created"                 # created/running/paused/finished/
    created_ts: float = field(default_factory=time.time)   # interrupted/unknown
    updated_ts: float = field(default_factory=time.time)
    last_error: str = ""

    def touch(self, state: str = None):
        if state:
            self.state = state
        self.updated_ts = time.time()


class CollaborationBridge:
    """FAS 侧语义层：start_task/status/result/pause/interrupt + 内存台账。
    M0 有意不接认知图/生活循环（边界见文件头）——tasks_store 注入式
    （测试可传 dict），后续接 Haru 时换持久化即可，接口不变。"""

    def __init__(self, client: AgentServerClient = None,
                 config: CollabConfig = None, tasks_store: dict = None):
        self.cfg = config or CollabConfig()
        self.client = client or AgentServerClient(self.cfg)
        self._tasks: dict = tasks_store if tasks_store is not None else {}

    # ── 提案→起跑 ──
    def start_task(self, brief: str, *, workspace_dir: str = None,
                   agent_spec=None, task_id: str = None) -> CollabTask:
        """创建会话并提交 run。create 幂等（重复 start 同 id → 200），
        run 撞 409 → 任务记 already_running 并如实返回（不视为失败）。"""
        info = self.client.create_conversation(
            agent_spec=agent_spec,
            workspace_dir=workspace_dir or self.cfg.workspace_dir,
            conversation_id=task_id)
        cid = str((info.get("conversation_id") or info.get("id")
                   or task_id or ""))
        if not cid:
            raise CollabError("create_conversation 未返回 conversation_id",
                              body=info)
        t = CollabTask(task_id=cid, brief=str(brief or ""),
                       workspace_dir=workspace_dir or self.cfg.workspace_dir)
        t.touch(self.client.conv_state(info))
        try:
            self.client.run(cid)
            t.touch("running")
        except CollabConflictError as e:
            t.touch("running")                 # 已在跑＝目标状态已达
            t.last_error = "already_running"
        except CollabError as e:
            t.touch("created")
            t.last_error = f"{type(e).__name__}: {e}"
        self._tasks[cid] = t
        return t

    # ── 状态/结果 ──
    def status(self, task_id: str, *, refresh: bool = True) -> CollabTask:
        t = self._tasks[task_id]               # KeyError=未知任务（如实）
        if refresh:
            try:
                t.touch(self.client.conv_state(
                    self.client.get_conversation(task_id)))
                t.last_error = ""
            except CollabError as e:
                t.last_error = f"{type(e).__name__}: {e}"
        return t

    def result(self, task_id: str) -> dict:
        """{task, response, state}。response=None 表示尚无最终回复
        （不伪装、不编造）。"""
        t = self.status(task_id)
        resp = self.client.final_response(task_id)
        text = None
        if isinstance(resp, dict):
            text = (resp.get("response") or resp.get("final_response")
                    or resp.get("text"))
        return {"task": t, "response": text, "raw": resp}

    # ── 生命周期控制 ──
    def pause_task(self, task_id: str) -> CollabTask:
        self.client.pause(task_id)
        t = self.status(task_id)
        t.touch("paused") if t.state == "unknown" else t.touch()
        return t

    def interrupt_task(self, task_id: str) -> CollabTask:
        self.client.interrupt(task_id)
        t = self.status(task_id)
        t.touch("interrupted") if t.state in ("unknown", "running") \
            else t.touch()
        return t

    def delete_task(self, task_id: str) -> None:
        self.client.delete(task_id)
        self._tasks.pop(task_id, None)

    def list_tasks(self) -> list:
        return list(self._tasks.values())
