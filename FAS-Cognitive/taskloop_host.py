# taskloop_host.py — 通用任务闭环的生产宿主粘合层（阶段 B/C）
# ============================================================================
# 被 FAS-Companion app.py 的 process_nlp 在门控内调用（handle(text, ctx)）。
# 职责：意图→parse_goal→校验→按谓词命名空间路由到环境适配器→TaskLoop
# 每拍至多一个可核验行动→台账读取回答（进度不经 LLM 猜测）。
# 铁律：默认全关（config.taskloop.enabled=False → handle 立即 None=旧路径）；
# 路由不过滤即不执行；解析 reject/ask 绝不下发行动；适配器无匹配返回
# None（保持原路径，**不**错误路由到沙盒/文件）；恢复用台账的目标/约束，
# 与传入不符即拒（TaskLoop 内建）；新路径异常→如实报错，不回退到可能
# 违约束的旧执行器。
# ============================================================================
import hashlib
import json
import logging
import os
import re
import sys
import time

import taskloop as TL

logger = logging.getLogger("taskloop_host")

_EXP = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "experiments", "general_loop")
if _EXP not in sys.path:
    sys.path.insert(0, _EXP)

# 谓词命名空间 → 适配器（命名空间级路由，非关键词/任务硬编码）
NS_ROUTER = {"sandbox": ("at:agent", "at:", "have:", "slot:", "powered:",
                         "linked:", "exists:", "exists_fixture:"),
             "files": ("loc:", "dir_exists:"),
             "reading": ("read:", "next:", "reading_done"),
             # OpenHands 委派域（R-协作 M0.5 垂直切片 2026-11-20）：
             # 生命周期谓词经 agent_env 适配器接入，委派内容走 constraints.brief
             "agent": ("agent:submitted", "agent:responded")}

# 并发保护（2026-10-13 验收轮）：index/台账是读-改-写。回合线程 handle
# 与 poller idle_step 可能对同一任务并发步进 → 互相覆盖 env_state 与
# 台账。任务操作毫秒级（LLM 解析在回合线程不持锁等待……为简单与正确
# 取舍：整段 handle/idle_step/propose/drain 串行——写任务本就低频）。
import threading as _threading
_IO_LOCK = _threading.RLock()


def _cfg(ctx):
    return ((ctx or {}).get("config") or {}).get("taskloop") or {}


def _task_id(adapter, spec, utterance: str = ""):
    # M5.3 实锤：agent 域同类任务（preds 相同）在 brief 于批准时才
    # 注入 constraints 的设计下，propose 时 hash 无内容区分度——
    # 第二个同类委派永远 dupe（Agent 根本不执行）。加入 utterance
    # 成分：不同任务不同 id；同一 utterance 重试保持幂等。
    h = hashlib.sha256(json.dumps(
        [adapter, sorted(spec["preds"]), spec.get("constraints"),
         str(utterance or "")],
        ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:10]
    return "task-" + adapter + "-" + h


def _index_path(ctx):
    return _cfg(ctx).get("index_path", "data/taskloop_tasks.json")


def _load_index(ctx):
    from json_store import load_json
    return load_json(_index_path(ctx), default=None) or {}


def _save_index(ctx, idx):
    from json_store import atomic_write_json
    atomic_write_json(_index_path(ctx), idx)


# ── 适配器工厂（state 持久化在 index 里；重建=确定性重建）──────────

def _route(spec):
    """所有目标谓词的命名空间必须一致命中单一适配器，否则不路由。"""
    hits = set()
    for p in spec["preds"]:
        ns = p.split(":")[0]
        for name, prefixes in NS_ROUTER.items():
            if any(p.startswith(x) for x in prefixes):
                hits.add(name)
                break
        else:
            return None, "unknown-namespace"
    if len(hits) != 1:
        return None, ("ambiguous" if hits else "none")
    return next(iter(hits)), "ok"


def _report_reply(rep):
    """回答只由台账/观测报告组装——零 LLM 猜测。"""
    st = rep["status"]
    line = {
        "active": "任务进行中",
        "completed": "任务完成（全部目标经观测核验）",
        "blocked": "任务受阻：当前环境与约束下无法继续",
        "partial": "部分完成：步数预算用尽，仍有未满足条件",
    }.get(st, st)
    return (f"{line}；已核验 {rep['met_by_observation']}/{rep['goals']} 项目标"
            + (f"；未满足：{rep['unmet'][:4]}" if rep["unmet"] else "")
            + f"；本任务累计行动 {rep['steps']} 步、"
            f"重规划 {rep['replans']} 次、无效 {rep['invalid_actions']} 次、"
            f"未核验 {rep['verify_misses']} 次")


_PROGRESS_RE = re.compile(r"任务(进度|状态|到哪)")
_CONTINUE_RE = re.compile(r"^继续任务")
_CANCEL_RE = re.compile(r"^(取消|停止|放弃)任务")
_APPROVE_RE = re.compile(r"^(批准|允许|同意)任务")
# MC 显式域（前缀与 sandbox 的 have: 有交集，自动路由会 ambiguous——
# 真实 MC 桥接入前，minecraft 域只走显式触发，不冒充通用路由已就绪）
_MC_RE = re.compile(r"^minecraft任务[：:]")
# 任务样预闸（P0 修复 2026-10-13）：此前每条聊天消息都付一次
# goal_parse LLM 调用（生产日志实锤，还有闲聊被解析成任务截胡回复）。
# 只有命中"祈使/行动+对象"特征的消息才值得结构化；漏报可接受
# （用户可换说法或显式前缀），误报由解析的 reject/ask 兜住。
_TASKLIKE_RE = re.compile(
    r"^(把|将|帮|请|麻烦|去|将)"
    r"|(搬到|移到|移动到|挪到|放到|复制到|归档|整理|改名|创建|下载到"
    r"|收集|采集|清点|移到|移入|移出)"
    r"|^(任务|新任务|minecraft任务)[：:]")


def _set_status(ctx, idx, tid, status, ledger_path):
    """取消/批准共用：index 与台账同步改状态（不新增第二处存储）。"""
    from json_store import load_json, atomic_write_json
    idx[tid]["status"] = status
    data = load_json(ledger_path, default=None) or {}
    if tid in data:
        data[tid]["status"] = status
        atomic_write_json(ledger_path, data)
    _save_index(ctx, idx)


def _open_task(idx, status="active"):
    tids = [k for k, v in idx.items() if v.get("status") == status]
    return tids[0] if tids else None     # FIFO：先开的任务先推进


def handle(text, ctx):
    """返回 None=本模块不介入（旧路径原样）；dict=已处理。"""
    cfg = _cfg(ctx)
    if not cfg.get("enabled"):
        return None
    try:
        with _IO_LOCK:
            return _handle(text, ctx, cfg)
    except Exception as e:
        # 新路径故障绝不静默回退旧执行器（可能违约束）——如实报错
        return {"kind": "error",
                "reply": "任务闭环内部故障（未回退旧路径）: " + repr(e)[:160]}


def _handle(text, ctx, cfg):
    from json_store import load_json, atomic_write_json
    t = str(text or "").strip()
    ledger_path = cfg.get("ledger_path", "data/taskloop_ledger.json")
    idx = _load_index(ctx)
    allowed_adapters = set(cfg.get("adapters") or [])

    # 0) 取消任务（用户主权：取消后不再推进，也不"顺手复活"）
    if _CANCEL_RE.match(t):
        tid = _open_task(idx, "active") or _open_task(idx, "pending_approval")
        if not tid:
            return {"kind": "progress", "reply": "没有进行中的任务可取消。"}
        _set_status(ctx, idx, tid, "cancelled", ledger_path)
        return {"kind": "cancelled", "task_id": tid,
                "reply": "好，任务已取消，不再推进。"}

    # 0b) 批准任务（propose 的候选只有经批准才进入执行）
    if _APPROVE_RE.match(t):
        # 对话前景原则：批准的是她**最近向你提出**的候选，不是积压最久的
        _pend = [k for k, v in idx.items()
                 if v.get("status") == "pending_approval"]
        tid = _pend[-1] if _pend else None
        if not tid:
            return {"kind": "progress", "reply": "没有等待批准的任务。"}
        entry = idx[tid]
        if entry.get("adapter") == "agent" and entry.get("spec") is not None:
            # agent 域：委派内容=候选 utterance（宿主登记通道；parse_goal
            # 的 constraints 白名单不含自由文本，brief 不靠猜）
            entry["spec"]["constraints"] = dict(
                entry["spec"].get("constraints") or {})
            entry["spec"]["constraints"].setdefault(
                "brief", entry.get("utterance") or "")
        if entry.get("spec"):
            # propose 而来的任务：批准时才构建环境并登记台账（构造本身
            # 有建立工作目录等副作用，绝不在未批准时发生）
            spec = entry["spec"]
            if entry.get("adapter") not in set(
                    (cfg.get("adapters") or [])):
                return {"kind": "blocked",
                        "reply": "批准失败：所需执行域『%s』未启用。"
                                 % entry.get("adapter")}
            env = _build_env(entry["adapter"], spec, ctx)
            if env is None:
                idx[tid]["status"] = "blocked"
                _save_index(ctx, idx)
                return {"kind": "blocked",
                        "reply": "批准失败：环境构建不成（不猜测执行）。"}
            _tl_sub = dict((ctx.get("config") or {}).get("taskloop") or {})
            _aa_vrc = ((idx.get(tid) or {}).get("action_adaptation") or {}).get(
                "verify_retry_cap_override")
            if _aa_vrc:
                _tl_sub["verify_retry_cap"] = int(_aa_vrc)
            TL.TaskLoop(env, tid, ledger_path, spec["preds"],
                        spec.get("constraints"),
                        config={"taskloop": _tl_sub})
            entry["env_state"] = _env_state(env)
            # M3.2：行动适应登记（guidance/planned 可追溯；adopted 由
            # 终态评价回填）。_adapt 从 env 对象读取（_build_env 内定义）
            _adapt = getattr(env, "_adaptation", None)
            if _adapt:
                entry["action_adaptation"] = {
                    "action_guidance": _adapt["action_guidance"],
                    "verification_requirements":
                        _adapt["verification_requirements"],
                    "avoidance_guidance": _adapt["avoidance_guidance"],
                    "adaptation_basis": _adapt["adaptation_basis"],
                    "verify_retry_cap_override":
                        _adapt.get("verify_retry_cap_override"),
                    "planned": "brief+guidance via initial_message",
                    "adopted": None}
        # 用户显式批准=授权自主步进；autopilot 总闸关时仅放行带此标的任务
        # （直接命令型任务没有此标，维持"回合内步进"的旧行为）
        entry["approved_by_user"] = True
        _set_status(ctx, idx, tid, "active", ledger_path)
        return {"kind": "approved", "task_id": tid,
                "reply": "收到批准，任务开始推进（下一拍一步）。"}

    # 1) 进度查询：读台账，零 LLM
    if _PROGRESS_RE.search(t):
        tid = _open_task(idx, "active") or _open_task(
            idx, "pending_approval")
        if not tid:
            return {"kind": "progress", "reply": "没有进行中的任务。"}
        if idx[tid].get("status") == "pending_approval":
            return {"kind": "progress",
                    "reply": "有一个待批准的任务：%s（说「批准任务」开始）"
                             % str((idx[tid].get("utterance") or ""))[:60]}
        rec = (load_json(ledger_path, default=None) or {}).get(tid)
        if not rec:
            return {"kind": "progress",
                    "reply": "台账缺失（索引与账本不一致，已如实报告）"}
        env = _rebuild_env(idx[tid], ctx)
        if env is None:
            return {"kind": "progress",
                    "reply": "任务台账在，但执行环境暂无法重建"
                             "（适配器缺状态恢复；不谎报）。"}
        loop = TL.TaskLoop(env, tid, ledger_path, rec["goals"],
                           rec.get("constraints"), config=ctx["config"])
        return {"kind": "progress", "reply": _report_reply(loop.report())}

    # 2) 继续任务：恢复正确 task_id/目标/约束 → 一拍一步
    if _CONTINUE_RE.match(t):
        tid = _open_task(idx, "active")
        if not tid:
            return {"kind": "progress", "reply": "没有待续任务。"}
        rec = (load_json(ledger_path, default=None) or {}).get(tid)
        env = _rebuild_env(idx[tid], ctx)
        if env is None:
            return {"kind": "blocked",
                    "reply": "无法从台账重建执行环境（不重复盲执行）。"}
        loop = TL.TaskLoop(env, tid, ledger_path, rec["goals"],
                           rec.get("constraints"), config=ctx["config"])
        d = None
        for _ in range(max(1, int(cfg.get("max_actions_per_turn", 1)))):
            d = loop.step()
            if d in ("COMPLETED", "BLOCKED", "PARTIAL"):
                break
        idx[tid]["status"] = ("active" if d in ("CONTINUE", "REPLAN")
                              else loop.rec["status"])
        # env_state 必须回写（2026-10-13 修复：此前不写→每次"继续任务"都
        # 回滚到旧环境重放，永远走不完多步任务——见测试 T5b）
        idx[tid]["env_state"] = _env_state(env)
        _save_index(ctx, idx)
        return {"kind": "task", "task_id": tid,
                "status": loop.rec["status"],
                "terminal": loop.rec["status"] in ("completed", "blocked",
                                                   "partial"),
                "report": loop.report(),
                "reply": _report_reply(loop.report())}

    # 3) 新任务：预闸 → 异步通道排队（语音/回合不阻塞）或同步处理（文本）
    #    （P0 2026-10-13：无预闸时每条聊天都付一次 goal_parse 调用，
    #     且有闲聊被解析成任务后截胡回复——只放行"任务样"消息。
    #     P0.8：goal_parse 30-70s，绝不进语音回合的同步路径。）
    mc_explicit = bool(_MC_RE.match(t))
    if not mc_explicit and not _TASKLIKE_RE.search(t):
        return None
    if not cfg.get("parse_enabled") or ctx.get("nlp") is None:
        return None
    if ctx.get("queue_async"):
        return _enqueue_goal(t, ctx)
    return _start_new_task(t, ctx, cfg, mc_explicit)


def _start_new_task(t, ctx, cfg, mc_explicit=False):
    """新任务处理核：解析→校验→路由→起步（同步一步）。"""
    _start_expected, _ch = None, []
    from json_store import load_json
    ledger_path = cfg.get("ledger_path", "data/taskloop_ledger.json")
    idx = _load_index(ctx)
    allowed_adapters = set(cfg.get("adapters") or [])
    parse_input = t.split("：", 1)[-1] if mc_explicit else t

    def _call(u):
        return ctx["nlp"].ask("goal_parse", u)
    spec, verdict, errs = TL.parse_goal(_call, parse_input)
    if verdict == "reject":
        return {"kind": "reject",
                "reply": "无法把这句话安全结构化为任务目标（"
                         + "；".join(errs) + "），不执行。"}
    if verdict == "ask":
        return {"kind": "ask", "reply": "需要先确认："
                 + "；".join(spec["questions"])}
    if mc_explicit:
        # 显式域：谓词必须全部落在 mc 词表，否则拒绝（不借道其它域）
        if not all(p.split(":")[0] in ("have", "block", "table")
                   for p in spec["preds"]):
            return {"kind": "reject",
                    "reply": "minecraft任务的目标谓词不在该域词表内，不执行。"}
        adapter, why = "minecraft", "ok"
    else:
        adapter, why = _route(spec)
    if adapter is None:
        return None if why == "unknown-namespace" else {
            "kind": "ask", "reply": "这条指令同时匹配多个执行域，请澄清。"}
    if adapter == "reading":
        return {"kind": "blocked", "reply": "阅读任务请使用阅读通道"
                                            "（『继续读』/reader 台账）。"}
    if adapter not in allowed_adapters:
        return {"kind": "blocked",
                "reply": f"该任务需要『{adapter}』执行域，当前未启用"
                         f"（config.taskloop.adapters），不擅自执行。"}
    if adapter == "agent":
        # 与批准分支对称：用户祈使直接起步的委派任务，brief=用户原话
        spec.setdefault("constraints", {})
        spec["constraints"].setdefault("brief", parse_input)
        # R-协作 M2：用户目标同样自动回忆（expected.origin=user）
        try:
            from collab_eval import recall_collab_experience,                 merge_expected_from_recall, recall_collab_experience_full,                 build_reasoning
            _rec = recall_collab_experience(ctx.get("kg"), parse_input)
            _exp, _ch = merge_expected_from_recall({}, _rec, origin="user")
            _cur, _sup, _fbs = recall_collab_experience_full(
                ctx.get("kg"), parse_input)
            _exp["reasoning"] = build_reasoning(parse_input, _cur, _sup,
                                                feedbacks=_fbs)
            if _ch or _exp.get("reasoning", {}).get("judgment"):
                _start_expected = _exp
        except Exception as _re:                   # noqa: BLE001
            logger.debug("[TaskLoop] 用户目标经验回忆失败：%r", _re)
            _exp, _ch, _start_expected = None, [], None
    env = _build_env(adapter, spec, ctx)
    if env is None:
        return {"kind": "blocked",
                "reply": f"『{adapter}』执行域已启用但环境构建失败"
                         f"（不猜测执行）。"}
    tid = _task_id(adapter, spec, spec.get("constraints", {}).get(
        "brief") or t)
    loop = TL.TaskLoop(env, tid, ledger_path, spec["preds"],
                       spec.get("constraints"), config=ctx["config"])
    d = None
    for _ in range(max(1, int(cfg.get("max_actions_per_turn", 1)))):
        d = loop.step()
        if d in ("COMPLETED", "BLOCKED", "PARTIAL"):
            break
    rep = loop.report()
    idx[tid] = {"adapter": adapter, "status": rep["status"],
                "env_state": _env_state(env)}
    if _start_expected:
        idx[tid]["expected"] = _start_expected
        if _ch:
            _start_new_task_last_changes = _ch
    _save_index(ctx, idx)
    return {"kind": "task", "task_id": tid, "status": rep["status"],
            "terminal": rep["status"] in ("completed", "blocked", "partial"),
            "report": rep, "recalled_changes": _ch,
            "reply": _report_reply(rep)}


# ── 环境构造/重建（状态可持久 = index 里 env_state）───────────

def _build_env(adapter, spec, ctx):
    cfg = _cfg(ctx)
    if adapter == "files":
        from file_env import FileEnv
        root = cfg.get("files_workspace", "data/task_workspace")
        dirs = sorted({p.split(":")[2] for p in spec["preds"]
                       if p.startswith("loc:") and len(p.split(":")) == 3}
                      | {"inbox"})
        return FileEnv.from_disk(root, dirs)
    if adapter == "sandbox":
        from sandbox_env import RoomWorld
        sd = cfg.get("sandbox_def") or {}
        return RoomWorld(rooms=sd.get("rooms", ["entry", "storage",
                                                "workshop"]),
                         links=sd.get("links", {"entry": ["storage"],
                                                "storage": ["workshop"]}),
                         items=sd.get("items", {}),
                         capacity=int(sd.get("capacity", 3)),
                         fixtures=sd.get("fixtures"))
    if adapter == "minecraft":
        from mc_env import McTaskEnv
        kw = _mc_kwargs(spec, cfg)
        env = McTaskEnv(**kw)
        env._haru_kw = kw          # env_state 需携带构造参数供恢复
        return env
    if adapter == "agent":
        # OpenHands 委派域（R-协作 M0.5 垂直切片，2026-11-20）：Bridge
        # 生命周期包装为可核验环境。brief 经 constraints.brief 传入
        # （agent: 谓词只表达生命周期，委派内容是约束不是目标），
        # workspace 由宿主配置指定，绝不指向 FAS 生产目录。
        from agent_env import AgentTaskEnv
        from collab_bridge import AgentServerClient, CollabConfig
        cons = spec.get("constraints") or {}
        brief = str(cons.get("brief") or "")
        if not brief.strip():
            return None                  # 无 brief 不委派（不猜内容）
        ccfg = CollabConfig(
            base_url=str(cfg.get("agent_server_url") or CollabConfig.base_url),
            api_key=str(cfg.get("agent_server_key") or ""),
            workspace_dir=str(cfg.get("agent_workspace")
                              or "data/task_workspace"),
            # M4.2：usage 观测根（server 持久化目录；空=不可观测）
            server_root=str(cfg.get("agent_server_root")
                            or CollabConfig.server_root))
        # R-协作 M3.2：历史反馈 → 行动适应（guidance 追加进 brief——
        # Agent 收到的指令真实不同；验证耐心可调）。零反馈=零追加。
        _adapt = None
        try:
            from collab_eval import adapt_collab_action
            _adapt = adapt_collab_action(
                reasoning=(spec.get("constraints") or {}).get("reasoning"),
                feedbacks=(spec.get("constraints") or {}).get("feedbacks"),
                brief=brief,
                fresh_evidence=bool(cons.get("fresh_evidence")),
                verify_retry_cap=int(cfg.get("verify_retry_cap", 1)))
        except Exception as _ae:                   # noqa: BLE001
            logger.debug("[TaskLoop] 行动适应失败（原行为执行）：%r", _ae)
        # R-协作 M5.1：画像 → 实际指导内容（E3 Treatment 通道——
        # 低置信/冲突/无历史类别追加验证要求；历史支持充分不追加）。
        # 与 M3.2 经验指导并存；预算不受影响。
        _profile_guidance = ""
        try:
            from collab_model import profile_guidance as _pg51
            _cref = cons.get("collaborator_ref") or {}
            if _cref.get("category") is not None:
                _profile_guidance = _pg51(
                    {"capability": {_cref["category"]: _cref.get("cap")}},
                    _cref["category"])
        except Exception as _pe:                   # noqa: BLE001
            logger.debug("[TaskLoop] 画像指导生成失败：%r", _pe)
        # M5.2 部署安全：agent_settings.llm.api_key 可为空占位——
        # 运行时从 FAS 已授权密钥文件补齐（生产配置不含凭据）
        _aset = cfg.get("agent_settings")
        if isinstance(_aset, dict):
            _allm = _aset.get("llm") or {}
            if _allm.get("model") and not _allm.get("api_key"):
                try:
                    import json as _cjson
                    _sp = os.path.join(os.path.dirname(
                        os.path.dirname(os.path.abspath(__file__))),
                        "data", "llm_secret.json")
                    with open(_sp, encoding="utf-8") as _sf:
                        _allm["api_key"] = (_cjson.load(_sf) or {}).get(
                            "api_key") or ""
                except Exception:              # noqa: BLE001
                    pass
        _cap, _bmode = _resolve_budget(cfg)
        _env = AgentTaskEnv(
            AgentServerClient(ccfg), brief, ccfg.workspace_dir,
            poll_deadline_s=float(cfg.get("agent_poll_deadline_s", 120.0)),
            max_budget_per_run=(float(cfg["agent_max_budget_per_run"])
                                if cfg.get("agent_max_budget_per_run")
                                else None),
            guidance_append=(((_adapt or {}).get("initial_message_append",
                                                 "") or "")
                             + (("\n" + _profile_guidance)
                                if _profile_guidance else "")),
            agent_spec=cfg.get("agent_spec"),
            agent_settings=cfg.get("agent_settings"),
            max_tokens_per_run=_cap, budget_mode=_bmode)
        _env._adaptation = _adapt            # 供 approve 分支读取（作用域传递）
        return _env

    if adapter == "reading":
        return None    # 阅读走 reader 台账通道（宿主 reader 块），
                       # 不在本层重复建设取单元执行器
    return None


def _mc_kwargs(spec, cfg):
    """minecraft 域构造参数：目标物品/世界方块来自 spec，起始物品
    来自 constraints（白名单语义：不虚构补给）。"""
    items, blocks = [], []
    for p in spec["preds"]:
        if p.startswith("have:"):
            items.append(p.split(":")[1].split("#")[0])
        elif p.startswith("block:"):
            blocks.append(p.split(":")[1])
    cons = spec.get("constraints") or {}
    md = cfg.get("mc_def") or {}
    return {"target": items[0] if items else None,
            "seed_items": list(cons.get("seed_items")
                               or md.get("seed_items") or ()),
            "blocks": blocks or md.get("blocks") or []}


def _env_state(env):
    st = env.state() if hasattr(env, "state") else None
    kw = getattr(env, "_haru_kw", None)
    return {"kw": kw, "st": st} if kw is not None else st


# ── R-协作 M4.4：默认安全预算 ────────────────────────────────────────
# 依据真实样本（M4.1-M4.3 会话）：正常完成的简单修复任务 8-16 万
# tokens；失控跑法（同一任务无指导跑 4.5 分钟）~60 万。默认档取正常
# 中位数的 ~2 倍——正常任务有余量完成，失控跑法被截停并成为资源
# 经验（下次提案参考）。显式关闭必须写 "off"（可识别配置行为），
# None/缺失 = 默认档（默认安全，不绕过）。
DEFAULT_TOKENS_CAP = 300000


def _resolve_budget(cfg):
    """解析任务预算：(cap, mode)。
    mode: custom（显式数值）/ default（缺省档）/ off（显式关闭）。"""
    raw = cfg.get("agent_max_tokens_per_run")
    if isinstance(raw, str) and \
            raw.strip().lower() in ("off", "disabled", "none"):
        return None, "off"
    if raw is None:
        return int(cfg.get("agent_default_tokens_per_run")
                   or DEFAULT_TOKENS_CAP), "default"
    try:
        return int(raw), "custom"
    except (TypeError, ValueError):
        return int(cfg.get("agent_default_tokens_per_run")
                   or DEFAULT_TOKENS_CAP), "default"


def _rebuild_env(entry, ctx):
    adapter = entry.get("adapter")
    st = entry.get("env_state")
    if adapter == "sandbox" and st is not None:
        from sandbox_env import RoomWorld
        base = (_cfg(ctx).get("sandbox_def") or {})
        return RoomWorld.restore(base, st)
    if adapter == "files" and st is not None:
        from file_env import FileEnv
        return FileEnv.restore(st)
    if adapter == "minecraft" and isinstance(st, dict) \
            and st.get("kw") is not None and st.get("st") is not None:
        from mc_env import McTaskEnv
        env = McTaskEnv.restore(st["kw"], st["st"])
        env._haru_kw = st["kw"]          # 保 kw，后续步进回写不丢
        return env
    if adapter == "agent" and isinstance(st, dict):
        from agent_env import AgentTaskEnv
        from collab_bridge import AgentServerClient, CollabConfig
        # 连接信息不持久化（api_key 不入 env_state）——恢复时由宿主
        # 配置重建 client（R-协作试点修复：否则落默认端口拒绝连接）
        _t_cfg = _cfg(ctx)
        _ccfg = CollabConfig(
            base_url=str(_t_cfg.get("agent_server_url")
                         or CollabConfig.base_url),
            api_key=str(_t_cfg.get("agent_server_key") or ""),
            workspace_dir=str(st.get("workspace_dir")
                              or _t_cfg.get("agent_workspace") or ""),
            server_root=str(_t_cfg.get("agent_server_root")
                            or CollabConfig.server_root))
        env = AgentTaskEnv.restore(
            st, client=AgentServerClient(_ccfg))
        # M5.2 部署安全：env_state 里 agent_settings 已脱敏（无 key）
        # ——宿主从配置注入真实 settings（身份字段与脱敏值一致）
        if _t_cfg.get("agent_settings"):
            env.agent_settings = _t_cfg.get("agent_settings")
        # R-协作 M4.4：恢复任务的预算继承（默认安全——不允许通过
        # 恢复路径意外绕过）：
        #   off（显式关闭）→ 保持无闸
        #   custom（创建时指定）→ 用创建时的值（env_state 持久化）
        #   default 或旧任务（无 mode 记录）→ 应用当前默认档
        #     ——旧任务（M4.4 前创建、max_tokens=None）不再无限执行
        if env is not None:
            _rc, _rm = _resolve_budget(_t_cfg)
            if st.get("budget_mode") == "off" or _rm == "off":
                env.max_tokens_per_run = None
                env.budget_mode = "off"
            elif st.get("budget_mode") == "custom" and \
                    st.get("max_tokens_per_run"):
                env.max_tokens_per_run = int(st["max_tokens_per_run"])
                env.budget_mode = "custom"
            else:
                env.max_tokens_per_run = _rc
                env.budget_mode = "default"
        return env
    return None


# ── 自主候选目标（P1）与背景步进（P0）───────────────────────────────

def propose_goal(ctx, utterance, source="haru", expected: dict = None):
    """自主模块（生活循环/认知层）提交候选目标：走**同一条**
    解析/校验/路由/白名单管线，但只进入 pending_approval——未经用户
    批准绝不执行任何行动（权限边界不因来源改变）。

    expected（R-协作 M1，2026-11-20）：Haru 对这份工作的**自主预期**——
    {understanding（对目标的理解）, why（值得解决的原因）, expected
    （预期结果列表）, limits（预期限制）, approach（初步方案）}。
    存 index（任务状态的唯一真源，不复制进台账——TaskLoop 不动）。
    origin 由调用方标注（haru=自主提出 / user=用户目标）——终态评价
    据此区分"Haru 自己的预期"与"用户转述的目标"。

    R-协作 M2（2026-11-20）自动回忆：expected 未传时自动检索相关
    collab_experience 并注入 expected（字段级可追溯，verdict 分级措辞，
    失败不阻断）。调用方显式传 expected 时不覆盖（显式优先）。

    返回 None=不该出现（模块关）；dict=结果（proposed/skipped/dupe）。"""
    cfg = _cfg(ctx)
    recalled_changes = []
    resource_est = None
    collab_ref = None
    try:
        # R-协作 M4.4：资源感知回忆（零 LLM 规则统计）——相似任务的
        # 历史 token 消耗/完成率/预算中断率 → 提案参考（经验是参考，
        # 不是规则；低样本标注低置信度）。失败不阻断提案。
        from collab_eval import recall_resource_experience
        resource_est = recall_resource_experience(ctx.get("kg"), utterance)
    except Exception as _rre:                  # noqa: BLE001
        logger.debug("[TaskLoop] 资源回忆失败（不阻断）：%r", _rre)
        resource_est = None
    try:
        # R-协作 M5.0：协作者画像检索（零 LLM）——当前协作者的五维
        # 认识 + 本任务类别的能力措辞。参考信息，不替代实时核验、
        # 不自动改预算。失败不阻断提案。
        from collab_model import (recall_collaborator,
                            capability_note, task_category as _tc50)
        _cb_views = recall_collaborator(ctx.get("kg"), utterance)
        if _cb_views:
            _cb = _cb_views[0]
            _note = capability_note(_cb, _tc50(utterance))
            collab_ref = {"collaborator_id": _cb.get("collaborator_id"),
                          "provider": _cb.get("provider"),
                          "model": _cb.get("model"),
                          "confidence": (_cb.get("uncertainty") or {})
                          .get("confidence"),
                          "capability_note": _note,
                          "matched": _cb.get("matched_categories")}
    except Exception as _cre:                  # noqa: BLE001
        logger.debug("[TaskLoop] 协作者画像检索失败（不阻断）：%r", _cre)
        collab_ref = None
    if expected is None or not expected:
        try:
            from collab_eval import recall_collab_experience,                 merge_expected_from_recall, recall_collab_experience_full,                 build_reasoning
            _rec = recall_collab_experience(ctx.get("kg"), utterance)
            expected, recalled_changes = merge_expected_from_recall(
                {}, _rec, origin=("haru" if source == "haru" else "user"))
            # R-协作 M3（2026-11-20）：经验参与判断——结构化判断载体
            # expected["reasoning"]（规则化；非一般语义推理）。无相关
            # 经验 → judgment=None（经验不改变判断——允许不采用）。
            _cur, _sup, _fbs = recall_collab_experience_full(
                ctx.get("kg"), utterance)
            expected["reasoning"] = build_reasoning(utterance, _cur, _sup,
                                                    feedbacks=_fbs)
        except Exception as _re:                   # noqa: BLE001
            logger.debug("[TaskLoop] 经验回忆失败（不阻断提案）：%r", _re)
            expected = None
    if not cfg.get("enabled") or not cfg.get("parse_enabled") \
            or ctx.get("nlp") is None:
        return None
    try:
        def _call(u):
            return ctx["nlp"].ask("goal_parse", u)
        spec, verdict, errs = TL.parse_goal(_call, utterance)
        if verdict != "ok":
            return {"kind": "propose_skipped", "why": verdict,
                    "errs": errs[:2]}
        adapter, why = _route(spec)
        if adapter is None or adapter == "reading":
            return {"kind": "propose_skipped",
                    "why": "route:" + str(why or "reading")}
        if adapter not in set(cfg.get("adapters") or []):
            return {"kind": "propose_skipped",
                    "why": "adapter_not_allowed:" + adapter}
        tid = _task_id(adapter, spec, utterance)
        idx = _load_index(ctx)
        if tid in idx:
            return {"kind": "propose_dupe", "task_id": tid,
                    "status": idx[tid].get("status")}
        idx[tid] = {"adapter": adapter, "status": "pending_approval",
                    "source": str(source)[:40],
                    "utterance": str(utterance)[:200],
                    "spec": {"preds": spec["preds"],
                             "constraints": spec.get("constraints") or {}},
                    "env_state": None}
        if expected:
            # R-协作 M1：Haru 预期随候选登记（键名前缀 haru_ 标明归属）。
            # 预期是推测（epistemic=inference），评价器终态时对照台账核验。
            idx[tid]["expected"] = {
                "understanding": str(expected.get("understanding") or "")[:200],
                "why": str(expected.get("why") or "")[:160],
                "expected": [str(x)[:80]
                             for x in (expected.get("expected") or [])[:5]],
                "limits": str(expected.get("limits") or "")[:400],
                "approach": str(expected.get("approach") or "")[:300],
                "origin": str(expected.get("origin")
                              or ("haru" if source == "haru" else "user")),
                # R-协作 M3：判断载体透传（M1 白名单曾把它丢弃）
                "reasoning": expected.get("reasoning")}
        if resource_est and resource_est.get("sample_n"):
            # R-协作 M4.4：资源经验随提案登记（可追溯；预算本身由
            # 配置决定，这里是参考信息——不自动改预算）
            idx[tid]["resource_estimate"] = resource_est
        if collab_ref:
            # R-协作 M5.0：协作者画像随提案登记（参考信息——不绕过
            # 预算保护、不替代实时核验）。同时写进 constraints——
            # M5.1：approve 时画像可转化为**实际指导内容**（E3
            # Treatment 通道——低置信/冲突类别追加验证要求）
            idx[tid]["collaborator_ref"] = collab_ref
            try:
                from collab_model import (get_collaborator_model as _gcm,
                                          task_category as _tc51)
                _view51 = _gcm(ctx.get("kg"), collab_ref.get(
                    "collaborator_id")) or {}
                _cat51 = _tc51(utterance)
                collab_ref["category"] = _cat51
                collab_ref["cap"] = (_view51.get("capability") or {}).get(
                    _cat51)
                spec.setdefault("constraints", {})[
                    "collaborator_ref"] = {
                        "category": _cat51, "cap": collab_ref["cap"],
                        "model": collab_ref.get("model")}
                idx[tid]["spec"]["constraints"] = spec["constraints"]
            except Exception as _c51:              # noqa: BLE001
                logger.debug("[TaskLoop] 画像指导通道准备失败：%r", _c51)
        _save_index(ctx, idx)
        _res_note = ""
        if resource_est and resource_est.get("sample_n"):
            _notes = (resource_est.get("notes") or [])[:1]
            _res_note = ("（资源参考，%s置信度，样本 %d：%s）"
                         % (resource_est.get("confidence"),
                            resource_est.get("sample_n"),
                            _notes[0][:80] if _notes else "无显著模式"))
        _cb_note = ""
        if collab_ref:
            _cb_note = "（协作者 %s：%s）" % (
                collab_ref.get("model") or "unknown",
                str(collab_ref.get("capability_note"))[:100])
        return {"kind": "proposed", "task_id": tid, "adapter": adapter,
                "preds": spec["preds"],
                "recalled_changes": recalled_changes,
                "resource_estimate": resource_est,
                "collaborator_ref": collab_ref,
                "reply": "我想试个任务：%s——说「批准任务」我就开始，"
                         "说「取消任务」就作罢。%s%s"
                         % (str(utterance)[:60], _res_note, _cb_note)}
    except Exception as e:                        # noqa: BLE001
        return {"kind": "propose_error", "why": repr(e)[:120]}


def idle_step(ctx):
    """空闲一拍：把最早的活动任务推进**一步**（由宿主 poller 调用）。

    硬闸：taskloop.enabled；步进资格=autopilot_enabled（全量自主，默认关
    =新权限不擅自打开）**或**该任务被用户显式批准过（approved_by_user——
    批准即授权，批准了的候选必须在空闲拍真正跑起来，否则"收到批准"是空头
    支票）。ctx["busy"]() 真（用户交互中）→ 让位不推进。
    有界性由 TaskLoop 自身保证（step_cap/失败拉黑/重规划计数）。
    返回 None=无事发生；dict=本拍报告（terminal 标记供宿主做经验写回
    与分享，频率天然受"只在终态"限制）。"""
    cfg = _cfg(ctx)
    if not cfg.get("enabled"):
        return None
    busy = ctx.get("busy")
    if callable(busy) and busy():
        return None
    try:
        from json_store import load_json
        idx = _load_index(ctx)
        autopilot = bool(cfg.get("autopilot_enabled"))
        tid = None
        for k, v in idx.items():                     # FIFO：先开的先推进
            if v.get("status") == "active" and (
                    autopilot or v.get("approved_by_user")):
                tid = k
                break
        if not tid:
            return None
        ledger_path = cfg.get("ledger_path", "data/taskloop_ledger.json")
        rec = (load_json(ledger_path, default=None) or {}).get(tid)
        env = _rebuild_env(idx[tid], ctx)
        if not rec or env is None:
            idx[tid]["status"] = "blocked"
            idx[tid]["status_reason"] = "idle_rebuild_failed"
            _save_index(ctx, idx)
            return {"kind": "step", "task_id": tid, "decision": "BLOCKED",
                    "terminal": True,
                    "reply": "环境/台账不可重建，任务已置为受阻（不盲跑）。",
                    "report": None}
        loop = TL.TaskLoop(env, tid, ledger_path, rec["goals"],
                           rec.get("constraints"), config=ctx["config"])
        d = loop.step()
        idx[tid]["status"] = ("active" if d in ("CONTINUE", "REPLAN")
                              else loop.rec["status"])
        idx[tid]["env_state"] = _env_state(env)
        _save_index(ctx, idx)
        return {"kind": "step", "task_id": tid, "decision": d,
                "terminal": d in ("COMPLETED", "BLOCKED", "PARTIAL"),
                "reply": _report_reply(loop.report()),
                "report": loop.report()}
    except Exception as e:                        # noqa: BLE001
        return {"kind": "step_error", "reply": repr(e)[:160]}


# ── 异步任务队列（P0.8：goal_parse 30-70s，绝不进语音/聊天回合的同步路径）──

def _queue_path(ctx):
    return _cfg(ctx).get("queue_path", "data/taskloop_queue.json")


def _enqueue_goal(t, ctx):
    """把任务样消息排入后台队列，立即返回轻量确认（不解析、不执行）。
    用户明确交代 = 授权来源：drain 时校验通过即进 active，无需再批准
    （与自主候选 propose→pending_approval 的权限层级不同）。"""
    from json_store import load_json, atomic_write_json
    q = load_json(_queue_path(ctx), default=None) or []
    q.append({"text": str(t)[:300], "ts": time.time(), "status": "pending"})
    atomic_write_json(_queue_path(ctx), q)
    return {"kind": "queued", "task_id": None, "terminal": False,
            "reply": "好，这个任务我记下了——先想清楚怎么做，进展我随时跟你说。"}


def drain_queue(ctx):
    """宿主 poller 调用：消费一条排队目标（解析=LLM 调用，一拍一条限速）。

    返回处理结果列表（宿主据此做经验写回/澄清分享）；队列文件里该条
    标 done+result（幂等，重启不重解析）。"""
    cfg = _cfg(ctx)
    if not cfg.get("enabled"):
        return []
    with _IO_LOCK:
        from json_store import load_json, atomic_write_json
        qp = _queue_path(ctx)
        q = load_json(qp, default=None) or []
        todo = next((x for x in q if x.get("status") == "pending"), None)
        if todo is None:
            return []
        todo["status"] = "processing"
        atomic_write_json(qp, q)
        text = str(todo.get("text", ""))
        mc = bool(_MC_RE.match(text))
        try:
            res = _start_new_task(text, ctx, cfg, mc)
        except Exception as e:                    # noqa: BLE001
            res = {"kind": "error", "terminal": False,
                   "reply": "后台起步失败（不重试风暴）：" + repr(e)[:120]}
        # 起步后连推至终态（上限 drain_max_steps，默认 4）：否则
        # autopilot 关着时"核验完成"这类只差一步确认的任务会永远挂
        # active，等用户手动续——队列起步本就该交付一个交代。
        if (res or {}).get("kind") == "task" and not res.get("terminal"):
            from json_store import load_json as _lj
            tid = res["task_id"]
            ledger_path = cfg.get("ledger_path", "data/taskloop_ledger.json")
            idx = _load_index(ctx)
            rec = (_lj(ledger_path, default=None) or {}).get(tid)
            env = _rebuild_env(idx.get(tid, {}), ctx)
            if rec and env is not None:
                loop = TL.TaskLoop(env, tid, ledger_path, rec["goals"],
                                   rec.get("constraints"))
                for _ in range(max(0, int(cfg.get("drain_max_steps", 4)) - 1)):
                    d = loop.step()
                    if d in ("COMPLETED", "BLOCKED", "PARTIAL"):
                        break
                idx[tid]["status"] = ("active" if d in ("CONTINUE", "REPLAN")
                                      else loop.rec["status"])
                idx[tid]["env_state"] = _env_state(env)
                _save_index(ctx, idx)
                rep = loop.report()
                res = {"kind": "task", "task_id": tid, "status": rep["status"],
                       "terminal": rep["status"] in ("completed", "blocked",
                                                     "partial"),
                       "report": rep, "reply": _report_reply(rep)}
        todo["status"] = "done"
        todo["result_kind"] = (res or {}).get("kind")
        atomic_write_json(qp, q)
        if res is not None:
            res["from_queue"] = True
            return [res]
    return []
