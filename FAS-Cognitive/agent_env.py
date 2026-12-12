# -*- coding: utf-8 -*-
"""agent_env — OpenHands 委派域的 TaskLoop 环境适配器（2026-11-20）。

把 CollaborationBridge（M0 的 Agent Server REST 客户端）包装成 TaskLoop
的**可核验环境**（file_env/sandbox_env 同款协议），让既有任务闭环骨架
（parse_goal→路由→批准→一拍一步→台账→终态经验写回）无需改动即可驱动
外部 Agent 委派任务。

谓词域（agent:）——委派生命周期三态，全部由**实时观测**真值化：
    agent:submitted   会话已创建且已提交 run
    agent:responded   final_response 非空（Agent 产出了最终回复）
算子（STRIPS 已接地）：
    submit_agent_task   pre: 无           add: [agent:submitted]
    await_agent_result  pre: [agent:submitted]  add: [agent:responded]
目标默认 ["agent:responded"]；brief 经 initial_message 交给 Agent（不进
谓词——Agent 侧做什么不是 FAS 核验对象，FAS 只核验"它回话了"）。

await 的轮询窗口（deadline_s）：真实 Agent 执行分钟级，单步在窗口内
轮询至 responded 或超时；超时回执 ok=False → TaskLoop 按 verify/REPLAN
机制重试（step_cap 提供总界）——不在适配器里自造等待语义。

安全边界：适配器只提交 brief 里**已批准**的内容（批准流在
taskloop_host.propose_goal/用户祈使层，本层不新建授权）；workspace 由
宿主配置指定（默认指向 data/task_workspace），绝不指向 FAS 生产目录。
"""
from __future__ import annotations

import time

from collab_bridge import (AgentServerClient, CollabConfig,
                           CollabConflictError)


class AgentTaskEnv:
    """委派域环境：TaskLoop env 协议（snapshot/ops/execute/state）。

    恢复协议：state() 携带 conversation_id/brief/workspace；restore()
    确定性重建 client（API 无状态）——跨进程恢复不丢委派上下文。
    """

    def __init__(self, client, brief: str, workspace_dir: str,
                 conversation_id: str = None, *, poll_deadline_s: float = 120.0,
                 poll_interval_s: float = 2.0, max_budget_per_run: float = None,
                 guidance_append: str = "", agent_spec: dict = None,
                 agent_settings: dict = None, max_tokens_per_run: int = None,
                 budget_mode: str = None):
        self.client = client
        self.brief = str(brief or "")
        # R-协作 M3.2：行动适应指导追加到 brief（planned_action 载体——
        # 进台账 steps_log 的 args，Agent 收到的指令真实不同）
        self.guidance_append = str(guidance_append or "")
        self.workspace_dir = str(workspace_dir or "")
        self.conversation_id = conversation_id
        # R-协作 M4.2：真实 Agent 执行分钟级（M4.1 实测 65-70s）——
        # 45s 固定期限是误判源。默认 120s + 宿主可配置；deadline 只是
        # 单步轮询窗口（REPLAN 再续），不是执行上限。
        self.poll_deadline_s = float(poll_deadline_s)
        self.poll_interval_s = float(poll_interval_s)
        self.max_budget_per_run = max_budget_per_run
        # R-协作 M4.1：Agent 构造配置透传 create_conversation——
        # agent_spec=裸 SDK Agent dict（默认只有 FinishTool）；
        # agent_settings=server 端全工具构建（CodeActAgent+terminal/
        # file_editor 等，官方 REST 示例通道）。真实 Server 必须用后者。
        self.agent_spec = agent_spec
        self.agent_settings = agent_settings
        # R-协作 M4.2：独立 token 预算闸（不依赖 OpenHands 内部
        # accumulated_cost——litellm 对无价格表条目的自定义 provider
        # 恒算 0，内置 MaxBudgetReached 永不触发，实锤见 M4.2 报告）。
        # tokens 是 server 真实观测；超限 → interrupt + 终局标注。
        # R-协作 M4.4：budget_mode 记录预算语义（default/custom/off）
        # ——恢复时按语义继承，None/缺失不再意外绕过（默认安全）。
        self.max_tokens_per_run = (int(max_tokens_per_run)
                                   if max_tokens_per_run else None)
        self.budget_mode = str(budget_mode or (
            "custom" if self.max_tokens_per_run else "unset"))
        self.budget_stopped = False
        # M4.2：最后观测到的累计 token（真实观测值——轮询时随手记录，
        # 经 state 持久化 → 终态经验节点落图；成本=估算另算，绝不冒充）
        self.usage_last = None
        # M4.4：完整 usage 观测（input/output 分开——经验节点资源字段）
        self.usage_info = None
        # M4.4：执行时长（submit → responded 的真实秒数）
        self.submitted_ts = None
        self.execution_duration = None
        # M4.3：usage 可观测性安全停止——读取失败不能等于"闸关闭"
        # （否则观测链故障 = 无限执行）。seen=曾读到过值；none_streak=
        # 连续读取 None 次数。规则：
        #   曾有值后连续 ≥2 次 None → 统计中断，安全停止
        #   从未有值连续超过宽限期（默认 30 拍≈60s）→ 观测链不通，安全停止
        #   （宽限是给 agent 首次 LLM 调用前的"尚无 stats"留的——不算故障）
        self._usage_seen = False
        self._usage_none_streak = 0
        self.usage_grace_polls = 30          # 从未可观测的宽限拍数（2s/拍≈60s）
        self.log = []                       # 审计留痕（同 file_env 范式）
        self.received_initials = []          # M3.4：Agent 实际收到的指令

    # ── 观测：真值来自真实 API（绝不本地编造谓词）──
    def _observe(self) -> dict:
        if not self.conversation_id:
            return {"submitted": False, "responded": False, "state": "none"}
        try:
            info = self.client.get_conversation(self.conversation_id)
        except Exception:                    # noqa: BLE001  观测失败=不可知
            return {"submitted": True, "responded": False, "state": "unknown"}
        st = AgentServerClient.conv_state(info)
        responded = False
        if st in ("finished", "paused", "error", "stuck", "idle"):
            try:
                resp = self.client.final_response(self.conversation_id)
                responded = bool(resp and str(resp.get("response") or "").strip())
            except Exception:                # noqa: BLE001
                responded = False
        return {"submitted": True, "responded": responded, "state": st}

    def snapshot(self) -> set:
        obs = self._observe()
        s = set()
        if obs["submitted"]:
            s.add("agent:submitted")
        if obs["responded"]:
            s.add("agent:responded")
        return s

    def ops(self) -> list:
        # STRIPS 正确用法：算子集**静态完整**（顺序依赖由 pre 表达），
        # 不随当前状态裁剪——否则规划器在初始快照下永远看不到 await
        # 算子，submit→await 链"不可达"（2026-11-20 BLOCKED 实锤）。
        # 未满足前置时 TaskLoop.step 的前置核验自然拦（REPLAN）。
        return [
            {"name": "submit_agent_task",
             "args": {"brief": self.brief[:120]},
             "pre": [],
             "add": ["agent:submitted"], "del": [],
             "template": "submit_agent_task"},
            {"name": "await_agent_result",
             "args": {"deadline_s": self.poll_deadline_s},
             "pre": ["agent:submitted"],
             "add": ["agent:responded"], "del": [],
             "template": "await_agent_result"},
        ]

    # ── 执行：一步 = 一次 Bridge 交互 ──
    def execute(self, action) -> dict:
        name = action.get("name")
        if name == "submit_agent_task":
            if self.conversation_id:
                return {"ok": True, "reason": "already_submitted"}
            try:
                full_brief = self.brief + (
                    chr(10) + self.guidance_append
                    if self.guidance_append else "")
                t = self.client.create_conversation(
                    workspace_dir=self.workspace_dir or None,
                    agent_spec=self.agent_spec,
                    agent_settings=self.agent_settings,
                    initial_message={"role": "user", "content": [
                        {"type": "text", "text": full_brief}]}
                    if full_brief else None,
                    max_budget_per_run=self.max_budget_per_run)
                cid = str(t.get("id") or t.get("conversation_id") or "")
                if not cid:
                    return {"ok": False, "reason": "no_conversation_id"}
                self.conversation_id = cid
                # M4.1 实锤（2026-11-21）：指令记录必须在 run 之前——
                # run 失败不影响"Agent 实际收到了这条指令"（server 端
                # initial_message 已持久化）；否则 run 异常路径下
                # externally_observed 证据层静默丢失
                self.received_initials.append(full_brief)
                self.submitted_ts = time.time()   # M4.4：时长计时起点
                try:
                    self.client.run(cid)
                except CollabConflictError:
                    # M4.1 实锤（2026-11-21）：带 initial_message 的会话
                    # server 端自动开跑——run 的 409 = "已在跑"，即提交
                    # 已生效（幂等成功语义，不是失败）
                    pass
                self.log.append({"action": "submit", "ok": True,
                                 "conversation_id": cid})
                return {"ok": True, "reason": ""}
            except Exception as e:           # noqa: BLE001
                self.log.append({"action": "submit", "ok": False,
                                 "reason": repr(e)[:120]})
                return {"ok": False, "reason": repr(e)[:120]}
        if name == "await_agent_result":
            if not self.conversation_id:
                return {"ok": False, "reason": "not_submitted"}
            if self.budget_stopped:
                # 预算截停是终局——重试只会重复消耗，如实拒绝
                return {"ok": False, "reason": "budget_tokens_exceeded"}
            deadline = time.time() + self.poll_deadline_s
            last = "unknown"
            while time.time() < deadline:
                obs = self._observe()
                last = obs["state"]
                if obs["responded"]:
                    # M4.2：完成时刻记录最终用量（真实观测；不可观测
                    # 归 None——如实，不编造）
                    self.usage_last = self._usage_total()
                    self.usage_info = self._usage_info()
                    if self.submitted_ts:
                        # M4.4：真实执行时长（submit → responded）
                        self.execution_duration = round(
                            time.time() - self.submitted_ts, 1)
                    self.log.append({"action": "await", "ok": True,
                                     "state": last})
                    return {"ok": True, "reason": ""}
                if last in ("error", "stuck", "cancelled"):
                    self.log.append({"action": "await", "ok": False,
                                     "state": last})
                    return {"ok": False, "reason": "agent_" + last}
                # R-协作 M4.2/M4.3：独立 token 预算闸（基于 server 真实
                # usage 观测）。M4.3 补强：
                #   超限 → interrupt + **验证真实停止**（不假装）
                #   usage 不可观测 → 安全停止（观测链故障 ≠ 闸关闭）
                if self.max_tokens_per_run:
                    u = self._usage_total()
                    if u is not None:
                        self.usage_last = u
                        self.usage_info = self._usage_info()
                        self._usage_seen = True
                        self._usage_none_streak = 0
                        if u > self.max_tokens_per_run:
                            confirmed = self._stop_and_verify()
                            self.budget_stopped = True
                            self.log.append({"action": "budget_stop",
                                             "ok": True, "tokens": u,
                                             "interrupt_confirmed":
                                                 confirmed})
                            _r = (f"budget_tokens_exceeded"
                                  f"({u}>{self.max_tokens_per_run})"
                                  + ("" if confirmed
                                     else ";interrupt_unconfirmed"))
                            return {"ok": False, "reason": _r}
                    else:
                        # M4.3：观测失败 ≠ 闸关闭——安全停止语义
                        self._usage_none_streak += 1
                        if self._usage_seen and \
                                self._usage_none_streak >= 2:
                            # 曾有值后中断：统计链故障，立即安全停止
                            confirmed = self._stop_and_verify()
                            self.budget_stopped = True
                            self.log.append({"action": "budget_stop",
                                             "ok": True,
                                             "usage_unobservable": True,
                                             "interrupt_confirmed":
                                                 confirmed})
                            return {"ok": False,
                                    "reason": "budget_usage_unobservable"
                                              "(after_data)"}
                        if not self._usage_seen and \
                                self._usage_none_streak > \
                                self.usage_grace_polls:
                            # 从未可观测（宽限期已过）：观测链不通，
                            # 无监督的执行不可接受——安全停止
                            confirmed = self._stop_and_verify()
                            self.budget_stopped = True
                            self.log.append({"action": "budget_stop",
                                             "ok": True,
                                             "usage_unobservable": True,
                                             "interrupt_confirmed":
                                                 confirmed})
                            return {"ok": False,
                                    "reason": "budget_usage_unobservable"
                                              "(never_observable)"}
                time.sleep(self.poll_interval_s)
            self.log.append({"action": "await", "ok": False,
                             "state": last, "reason": "deadline"})
            # 窗口内没等到：回执失败 → TaskLoop REPLAN 再来一次 await
            # （**不视为终局失败**——running 状态如实标注，真实 Agent
            # 执行分钟级；M4.2 实锤 65-70s 任务靠 REPLAN 续等完成）
            return {"ok": False,
                    "reason": f"poll_deadline({last or 'unknown'})"}
        return {"ok": False, "reason": "op_not_in_universe"}

    def _usage_total(self):
        """会话累计 token（server 真实观测）；不可观测归 None。"""
        try:
            u = self.client.get_usage(self.conversation_id)
        except Exception:                      # noqa: BLE001
            return None
        if not isinstance(u, dict):
            return None
        return int(u.get("total_tokens") or 0)

    def _usage_info(self):
        """M4.4：完整 usage 观测（input/output/observable——真实值，
        绝不估算成本）。不可观测归 None。"""
        try:
            u = self.client.get_usage(self.conversation_id)
        except Exception:                      # noqa: BLE001
            return None
        if not isinstance(u, dict):
            return None
        return {"token_input": int(u.get("prompt_tokens") or 0),
                "token_output": int(u.get("completion_tokens") or 0),
                "token_total": int(u.get("total_tokens") or 0),
                "usage_observable": True}

    def _stop_and_verify(self) -> bool:
        """M4.3：interrupt + **验证真实停止**（不假装已停）。
        返回 True=观测到会话已离开 running；False=停止未确认
        （如实记录——本地 budget_stopped 仍生效，防止重试烧 token，
        但绝不声称 server 端已停）。"""
        stopped = False
        try:
            self.client.interrupt(self.conversation_id)
        except Exception as e:                 # noqa: BLE001
            self.log.append({"action": "interrupt", "ok": False,
                             "reason": repr(e)[:120]})
        for _ in range(3):                     # 最多 3 拍验证（~3s）
            time.sleep(1.0)
            obs = self._observe()
            if obs["state"] in ("paused", "idle", "finished",
                                "error", "stuck"):
                stopped = True
                break
        self.log.append({"action": "interrupt", "ok": stopped,
                         "state": obs.get("state") if stopped else "running?"})
        return stopped

    # ── 持久化/恢复 ──
    def _redacted_settings(self, aset):
        """M5.2 部署安全：env_state 只存身份字段（model/base_url/
        endpoint），api_key 绝不落盘——恢复时由宿主从配置注入真实
        settings（与连接信息不持久化同一纪律）。"""
        if not isinstance(aset, dict):
            return aset
        llm = aset.get("llm") or {}
        return {"agent_kind": aset.get("agent_kind"),
                "llm": {"model": llm.get("model"),
                        "base_url": llm.get("base_url")}}

    def state(self) -> dict:
        return {"conversation_id": self.conversation_id,
                "brief": self.brief,
                "guidance_append": self.guidance_append,
                "received_initials": list(self.received_initials),
                "workspace_dir": self.workspace_dir,
                "poll_deadline_s": self.poll_deadline_s,
                "max_budget_per_run": self.max_budget_per_run,
                "agent_spec": self.agent_spec,
                "agent_settings": self._redacted_settings(self.agent_settings),
                "max_tokens_per_run": self.max_tokens_per_run,
                "budget_mode": self.budget_mode,
                "budget_stopped": self.budget_stopped,
                "usage_last": self.usage_last,
                "usage_info": self.usage_info,
                "submitted_ts": self.submitted_ts,
                "execution_duration": self.execution_duration}

    @classmethod
    def restore(cls, st: dict, client=None):
        """从 env_state 恢复。连接信息（base_url/api_key）**不持久化**
        ——由宿主注入 client（taskloop_host._rebuild_env 从 ctx 配置
        构造）；无注入时按 st.base_url 或默认地址重建（测试用）。"""
        if not isinstance(st, dict) or not st.get("brief"):
            return None
        if client is None:
            cfg = CollabConfig(base_url=str(st.get("base_url")
                                            or CollabConfig.base_url),
                               api_key=str(st.get("api_key") or ""),
                               workspace_dir=str(st.get("workspace_dir") or ""))
            client = AgentServerClient(cfg)
        env = cls(client, st["brief"],
                  st.get("workspace_dir") or "",
                  conversation_id=st.get("conversation_id"),
                  poll_deadline_s=float(st.get("poll_deadline_s") or 30.0),
                  max_budget_per_run=st.get("max_budget_per_run"),
                  guidance_append=str(st.get("guidance_append") or ""),
                  agent_spec=st.get("agent_spec"),
                  agent_settings=st.get("agent_settings"),
                  max_tokens_per_run=st.get("max_tokens_per_run"))
        env.received_initials = list(st.get("received_initials") or [])
        env.budget_stopped = bool(st.get("budget_stopped"))
        env.usage_last = st.get("usage_last")
        env.usage_info = st.get("usage_info")
        env.execution_duration = st.get("execution_duration")
        env.submitted_ts = st.get("submitted_ts")
        return env

    def universe(self):
        return {"predicate": sorted({"agent:submitted", "agent:responded"})}
