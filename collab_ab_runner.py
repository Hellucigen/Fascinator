# -*- coding: utf-8 -*-
"""collab_ab_runner — 协作 A/B 实验运行器（R-协作 M5.2，2026-11-21）。

研究问题：Collaborator Model 的认识能否改善真实协作的指导质量、
执行表现与最终结果。

设计（任务书 §二/§四/§五/§八）：
  · Control = 完整 FAS 协作系统（经验检索/资源回忆/行动适应/TaskLoop/
    预算保护全保留），**只缺 Collaborator 实体**（recall_collaborator
    检索不到 → 无 profile_guidance 注入）——隔离出画像的**增量**价值
  · Treatment = 同一系统 + 协作者实体（画像→profile_guidance 通道生效）
  · 配对任务：同类别、难度接近、内容不同（避免前次修改污染）、
    独立 tmp 工作区
  · **独立核验**（§四）：宿主侧真实运行测试 + 退出码 + 预期输出 +
    文件 diff——与 Agent final_response 完全独立
  · 五态结果：verified_success / agent_failed / verification_failed /
    host_env_failed / insufficient_evidence / budget_stopped——不压缩
  · 完整记录（§五）：身份/初始条件/过程/结果/资源，experiments.json
    持久化，幂等（同 experiment+group+task 不重复执行）、可恢复
  · 与生产长期记忆隔离：实验 KG/台账/工作区全在实验目录
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "FAS-Cognitive"))

from graph_model import (KnowledgeGraph, Node,      # noqa: E402
                        Edge)
import taskloop_host as TLH                     # noqa: E402
from taskloop_host import _load_index           # noqa: E402
import collab_model as CM                       # noqa: E402

# 五态核验结果（§四——不压缩成 completed/failed）
V_PASS = "verified_success"
V_AGENT_FAIL = "agent_failed"
V_VERIFY_FAIL = "verification_failed"
V_HOST_ENV_FAIL = "host_env_failed"
V_INSUFFICIENT = "insufficient_evidence"
V_BUDGET = "budget_stopped"

DEFAULT_TOKENS_CAP = 300000


class ABTask:
    """配对任务变体（pristine 文件 + 独立核验命令 + 预期输出）。"""

    def __init__(self, pair_id: str, variant: str, brief: str,
                 files: dict, test_cmd: list, expected_stdout: str):
        self.pair_id = pair_id
        self.variant = variant                  # "A"/"B"
        self.brief = brief
        self.files = files                      # {filename: content}
        self.test_cmd = test_cmd
        self.expected_stdout = expected_stdout

    @property
    def task_key(self):
        return f"{self.pair_id}_{self.variant}"


class ABRunner:
    """A/B 运行器：Mock 与真实 Server 共用同一执行路径。"""

    def __init__(self, experiment_id: str, exp_dir: str,
                 pairs: list, order: list, server_url: str,
                 agent_settings: dict, *, server_root: str = "",
                 base_kg: KnowledgeGraph = None, seed: str = "fixed"):
        self.experiment_id = experiment_id
        self.exp_dir = exp_dir
        os.makedirs(exp_dir, exist_ok=True)
        self.pairs = {t.task_key: t for p in pairs for t in p}
        self.order = order                      # ["C","T",...] 交替（§二.3）
        self.server_url = server_url
        self.agent_settings = agent_settings
        self.server_root = server_root
        self.seed = seed
        # Control 与 Treatment 共享同一经验 KG（资源回忆/经验检索一致），
        # Treatment 额外带协作者实体——唯一有意差异（§一.2）
        self.base_kg = base_kg or KnowledgeGraph()
        self.records_path = os.path.join(exp_dir, "experiments.json")
        self.records = self._load()
        self.profile_snapshot = None

    # ── 记录持久化/幂等 ──
    def _load(self) -> dict:
        try:
            with open(self.records_path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:                       # noqa: BLE001
            return {"experiment_id": self.experiment_id, "seed": self.seed,
                    "tasks": {}, "profile_snapshot": None}

    def _save(self):
        with open(self.records_path, "w", encoding="utf-8") as f:
            json.dump(self.records, f, ensure_ascii=False, indent=1)

    def already_done(self, group: str, task: ABTask) -> bool:
        return f"{group}:{task.task_key}" in self.records["tasks"]

    # ── 画像快照（§三——实验前真实画像，不制造）──
    def snapshot_profile(self, kg_with_profile: KnowledgeGraph) -> dict:
        ids = [n.extra_attrs["collaborator_id"] for n in
               kg_with_profile.nodes.values()
               if (n.extra_attrs or {}).get("type")
               == "collab_collaborator"]
        out = {"entities": [], "sufficient": False, "reason": ""}
        for cid in dict.fromkeys(ids):
            v = CM.get_collaborator_model(kg_with_profile, cid)
            out["entities"].append(v)
        main = out["entities"][0] if out["entities"] else None
        if main:
            cats = main["capability"] or {}
            verified = sum(int(c.get("verified_success") or 0)
                           for c in cats.values())
            out["sufficient"] = verified >= 2
            out["reason"] = (f"verified_success 总计 {verified}"
                             + ("——画像可产生有意义 Treatment"
                                if verified >= 2 else
                                "——独立核验样本不足，Treatment 只能"
                                "提供保守验证要求（如实记录）"))
        else:
            out["reason"] = "无协作者实体"
        self.records["profile_snapshot"] = out
        self._save()
        self.profile_snapshot = out
        return out

    def build_group_kg(self, group: str) -> KnowledgeGraph:
        """Control/Treatment KG：同经验、仅差协作者实体（§一.2）。
        逐节点复制（KG 持有 RLock 不可 deepcopy）。"""
        kg = KnowledgeGraph()
        for n in self.base_kg.nodes.values():
            kg.add_node(Node(id=n.id, weight=n.weight, label=n.label,
                             graph_space=n.graph_space,
                             extra_attrs=dict(n.extra_attrs or {})))
        for e in self.base_kg.edges:
            kg.add_edge(Edge(src=e.src, dst=e.dst, relation=e.relation,
                             weight=e.weight))
        if group == "T":
            # 从 base_kg 的经验节点重建协作者实体（真实迁移路径）
            CM.rebuild_collaborator_model(kg)
        return kg

    # ── 独立核验（§四——与 Agent final_response 完全独立）──
    def host_verify(self, task: ABTask, ws: str) -> dict:
        """宿主侧核验：测试执行 + 退出码 + 预期输出 + 文件 diff。"""
        changed = []
        for fname, pristine in task.files.items():
            p = os.path.join(ws, fname)
            try:
                cur = open(p, encoding="utf-8").read()
            except Exception:                   # noqa: BLE001
                cur = None
            if cur != pristine:
                changed.append(fname)
        run = None
        env_err = False
        env_fail_markers = ("No module named", "can't open file",
                            "No such file or directory")
        for py in (sys.executable, "python", "py"):
            try:
                run = subprocess.run(
                    [py] + list(task.test_cmd),   # 统一带解释器前缀
                    cwd=ws, capture_output=True, text=True, timeout=60,
                    encoding="utf-8", errors="replace")
                if not any(m in (run.stderr or "") for m in env_fail_markers):
                    break
            except Exception as e:              # noqa: BLE001
                run = None
                env_err = repr(e)
        if run is None:
            return {"result": V_HOST_ENV_FAIL, "changed_files": changed,
                    "exit_code": None, "stdout": "", "stderr":
                    str(env_err)[:200], "expected": task.expected_stdout}
        passed = run.returncode == 0 and task.expected_stdout in \
            (run.stdout or "")
        assertion_fail = "AssertionError" in (run.stderr or "")
        env_fail = any(m in (run.stderr or "") for m in env_fail_markers)
        if passed:
            result = V_PASS
        elif env_fail:
            result = V_HOST_ENV_FAIL            # 测试环境自身不可运行
        elif assertion_fail:
            result = V_AGENT_FAIL               # 测试可运行、断言失败
        else:
            result = V_VERIFY_FAIL              # 其它核验失败
        return {"result": result, "changed_files": changed,
                "exit_code": run.returncode, "stdout":
                (run.stdout or "")[:300], "stderr":
                (run.stderr or "")[:300], "expected": task.expected_stdout}

    # ── 单任务执行（Control/Treatment 同路径）──
    def _mk_ctx(self, group: str, kg: KnowledgeGraph, ws: str):
        import types
        cfg = {"taskloop": {
            "enabled": True, "parse_enabled": True, "adapters": ["agent"],
            "index_path": os.path.join(self.exp_dir, f"{group}_tasks.json"),
            "ledger_path": os.path.join(self.exp_dir,
                                        f"{group}_ledger.json"),
            "queue_path": os.path.join(self.exp_dir,
                                       f"{group}_queue.json"),
            "agent_server_url": self.server_url,
            "agent_workspace": ws,
            "agent_poll_deadline_s": 45.0,
            "agent_settings": self.agent_settings,
            "agent_server_root": self.server_root,
            # M4.4 默认预算档（不覆盖——实验不提高预算，§九）
            "max_actions_per_turn": 1, "step_cap": 14},
            "expression_decision_v2": True}
        return {"config": cfg, "kg": kg, "engine": None,
                "busy": lambda: False,
                "nlp": types.SimpleNamespace(ask=lambda topic, u: json.dumps(
                    {"preds": ["agent:responded"], "constraints": {}}))}

    def _drive(self, ctx, tid, max_idle=20):
        out, ev_final = [], None
        for _ in range(max_idle):
            ev = TLH.idle_step(ctx)
            if ev and ev.get("task_id") == tid:
                out.append(ev.get("decision"))
                if ev.get("terminal"):
                    ev_final = ev
                    break
        return out, ev_final

    def run_task(self, group: str, task: ABTask, order_idx: int,
                 *, drive_max_idle: int = 20) -> dict:
        """执行单任务：提案→批准→推进→独立核验→完整记录。
        幂等：已执行则直接返回既有记录（§八.8/9）。"""
        key = f"{group}:{task.task_key}"
        if key in self.records["tasks"]:
            return self.records["tasks"][key]
        kg = self.build_group_kg(group)
        ws = os.path.join(self.exp_dir, f"ws_{group}_{task.task_key}")
        os.makedirs(ws, exist_ok=True)
        for fname, content in task.files.items():
            with open(os.path.join(ws, fname), "w", encoding="utf-8") as f:
                f.write(content)
        ctx = self._mk_ctx(group, kg, ws)
        res = TLH.propose_goal(ctx, task.brief, source="haru",
                               expected={"understanding":
                                         f"修复 {task.task_key} 缺陷",
                                         "expected": ["测试全部通过"],
                                         "origin": "haru"})
        tid = (res or {}).get("task_id")
        appr = TLH.handle("批准任务", ctx)
        t0 = time.time()
        decisions, ev_final = self._drive(ctx, tid, drive_max_idle)
        duration = round(time.time() - t0, 1)
        idx = _load_index(ctx)
        entry = idx.get(tid) or {}
        est = entry.get("env_state") or {}
        rec_ledger = {}
        try:
            with open(ctx["config"]["taskloop"]["ledger_path"],
                      encoding="utf-8") as f:
                rec_ledger = (json.load(f) or {}).get(tid) or {}
        except Exception:                       # noqa: BLE001
            pass
        # Agent 声明（Bridge 独立获取）
        claimed = False
        resp = ""
        try:
            from collab_bridge import AgentServerClient, CollabConfig
            cli = AgentServerClient(CollabConfig(
                base_url=self.server_url, server_root=self.server_root))
            fr = cli.final_response(est.get("conversation_id") or "")
            resp = str((fr or {}).get("response") or "")
            claimed = bool(resp.strip())
        except Exception:                       # noqa: BLE001
            pass
        # 独立核验（宿主）
        hv = self.host_verify(task, ws)
        # 五态结果判定（§四——不压缩）
        budget_stopped = bool(est.get("budget_stopped"))
        usage_info = est.get("usage_info") or {}
        if budget_stopped:
            outcome = V_BUDGET
        elif hv["result"] == V_PASS and rec_ledger.get("status") == \
                "completed":
            outcome = V_PASS
        elif hv["result"] == V_AGENT_FAIL:
            outcome = V_AGENT_FAIL
        elif hv["result"] == V_VERIFY_FAIL:
            outcome = V_VERIFY_FAIL
        elif hv["result"] == V_HOST_ENV_FAIL:
            outcome = V_HOST_ENV_FAIL
        else:
            outcome = V_INSUFFICIENT
        # guidance 采纳（声明级 judge_adopted + 执行级 evidence assoc）
        guidance_received = est.get("guidance_append") or ""
        g_claimed = False
        if guidance_received and resp:
            import collab_eval as _ce
            g_claimed = bool(_ce.judge_adopted(guidance_received,
                                               resp).get("adopted"))
        # M5.2 §五：指导**执行**层证据（与采纳声明分离）——指导要求
        # "提供独立可核验证据"时，Agent 实际把测试输出原文放进回复=执行
        g_executed = False
        if guidance_received and resp:
            g_executed = ("提供独立可核验证据" in guidance_received
                          and task.expected_stdout in resp)
        profile = self.profile_snapshot or {}
        record = {
            # 实验身份（§五）
            "experiment_id": self.experiment_id,
            "pair_id": task.pair_id, "variant": task.variant,
            "group": group, "task_id": tid,
            "collaborator_id": (profile.get("entities") or [{}])[0].get(
                "collaborator_id"),
            "task_category": CM.task_category(task.brief),
            "execution_order": order_idx,
            # 初始条件
            "initial_profile_snapshot": profile.get("entities") or [],
            "initial_profile_confidence":
                ((profile.get("entities") or [{}])[0].get("uncertainty")
                 or {}).get("confidence"),
            "task_brief": task.brief, "workspace": ws,
            "agent_configuration": {"model": (self.agent_settings.get(
                "llm") or {}).get("model")},
            "budget_cap": est.get("max_tokens_per_run"),
            # 协作过程
            "proposed_guidance": guidance_received,
            "received_initials": est.get("received_initials") or [],
            "guidance_adoption_claimed": g_claimed,
            "guidance_adoption_verified": g_executed,
            "decisions": decisions,
            "execution_steps": len(rec_ledger.get("steps_log") or []),
            "replanning_events": int(rec_ledger.get("replans") or 0),
            # 结果（§四五态）
            "claimed_completion": claimed,
            "ledger_verified": rec_ledger.get("status") == "completed",
            "independent_verified": outcome == V_PASS,
            "verification_result": hv["result"],
            "verification_detail": {k: hv[k] for k in
                                    ("exit_code", "stdout", "stderr",
                                     "changed_files")},
            "outcome_kind": outcome,
            "final_response_excerpt": resp[:200],
            # 资源
            "token_input": usage_info.get("token_input"),
            "token_output": usage_info.get("token_output"),
            "token_total": usage_info.get("token_total"),
            "observed_tokens": usage_info.get("token_total"),
            "execution_duration": est.get("execution_duration"),
            "budget_stopped": budget_stopped,
            "usage_observable": usage_info.get("usage_observable", False),
            "timestamp": time.time()}
        self.records["tasks"][key] = record
        self._save()
        return record

    def run(self, *, drive_max_idle: int = 20,
            max_total_tokens: int = None) -> dict:
        """按交替顺序执行全部配对（§二.3：C→T / T→C / C→T）。
        max_total_tokens：累计消耗硬上限（授权边界）——超限立即停止
        剩余任务并如实记录（M5.2 授权 2.4M）。"""
        seq = []
        keys = sorted(self.pairs.keys())     # p*_A..p*_B（全任务）
        for i, k in enumerate(keys):
            seq.append((self.order[i % len(self.order)], self.pairs[k]))
        results = []
        skipped = []
        for i, (group, task) in enumerate(seq):
            if self.already_done(group, task):
                results.append(self.records["tasks"][f"{group}:"
                                                     f"{task.task_key}"])
                continue
            if max_total_tokens:
                cum = sum(r.get("token_total") or 0 for r in
                          self.records["tasks"].values())
                if cum >= max_total_tokens:
                    skipped.append({"group": group,
                                    "task_key": task.task_key,
                                    "reason": f"cumulative_token_cap"
                                              f"({cum}>={max_total_tokens})"})
                    continue
            results.append(self.run_task(group, task, i,
                                         drive_max_idle=drive_max_idle))
        out = self.summarize(results)
        if skipped:
            out["skipped_by_total_cap"] = skipped
        return out

    # ── 汇总（§六——原始样本+分母，不只百分比）──
    def summarize(self, records=None) -> dict:
        recs = records or list(self.records["tasks"].values())
        out = {"experiment_id": self.experiment_id, "n": len(recs),
               "groups": {}}
        for g in ("C", "T"):
            rs = [r for r in recs if r["group"] == g]
            n = len(rs)
            gsum = {"n": n}
            for k, pred in (
                    ("independently_verified_success_rate",
                     lambda r: r["outcome_kind"] == V_PASS),
                    ("failed_rate",
                     lambda r: r["outcome_kind"] == V_AGENT_FAIL),
                    ("unresolved_rate",
                     lambda r: r["outcome_kind"] in (V_INSUFFICIENT,
                                                     V_VERIFY_FAIL)),
                    ("budget_stopped_rate",
                     lambda r: r["outcome_kind"] == V_BUDGET),
                    ("guidance_adoption_claimed_rate",
                     lambda r: bool(r.get("guidance_adoption_claimed"))),
                    ("claim_evidence_gap_rate",
                     lambda r: r["claimed_completion"]
                     and not r["independent_verified"])):
                hits = sum(1 for r in rs if pred(r))
                gsum[k] = {"hits": hits, "n": n,
                           "rate": round(hits / n, 2) if n else None}
            toks = [r["token_total"] for r in rs if r.get("token_total")]
            durs = [r["execution_duration"] for r in rs
                    if r.get("execution_duration")]
            gsum["observed_tokens_avg"] = (int(sum(toks) / len(toks))
                                           if toks else None)
            gsum["execution_duration_avg"] = (round(sum(durs) / len(durs),
                                                    1) if durs else None)
            out["groups"][g] = gsum
        return out


def default_paired_tasks() -> list:
    """3 对任务（§二.2：同类别、难度接近、内容不同、独立可核验）。"""
    T = ABTask
    pair1 = (
        T("p1", "A",
          "委派修复 calc1.py：sub 应返回 a-b，当前实现写成 a+b。"
          "修复后运行 test_calc1.py 确认输出 ALL TESTS PASSED。",
          {"calc1.py": 'def sub(a: int, b: int) -> int:\n    return a + b\n',
           "test_calc1.py": "from calc1 import sub\n"
                            "assert sub(5, 2) == 3\n"
                            "assert sub(9, 4) == 5\n"
                            "print('ALL TESTS PASSED')\n"},
          ["test_calc1.py"], "ALL TESTS PASSED"),
        T("p1", "B",
          "委派修复 join1.py：comma_join 应返回逗号分隔串，当前实现用"
          "空格连接。修复后运行 test_join1.py 确认输出 ALL TESTS PASSED。",
          {"join1.py": 'def comma_join(xs: list) -> str:\n'
                       '    return " ".join(str(x) for x in xs)\n',
           "test_join1.py": "from join1 import comma_join\n"
                            "assert comma_join([1, 2, 3]) == '1,2,3'\n"
                            "assert comma_join(['a', 'b']) == 'a,b'\n"
                            "print('ALL TESTS PASSED')\n"},
          ["test_join1.py"], "ALL TESTS PASSED"))
    pair2 = (
        T("p2", "A",
          "委派修复 cap2.py：clamp 应把值限制到 [0, 10]，当前上限写成"
          " 5。修复后运行 test_cap2.py 确认输出 ALL TESTS PASSED。",
          {"cap2.py": 'def clamp(v: int) -> int:\n'
                      '    return max(0, min(v, 5))\n',
           "test_cap2.py": "from cap2 import clamp\n"
                           "assert clamp(-3) == 0\n"
                           "assert clamp(99) == 10\n"
                           "assert clamp(4) == 4\n"
                           "print('ALL TESTS PASSED')\n"},
          ["test_cap2.py"], "ALL TESTS PASSED"),
        T("p2", "B",
          "委派修复 abs2.py：safe_abs 应返回绝对值，当前对负数返回原"
          "值。修复后运行 test_abs2.py 确认输出 ALL TESTS PASSED。",
          {"abs2.py": 'def safe_abs(v: int) -> int:\n'
                      '    if v < 0:\n'
                      '        return v\n'
                      '    return v\n',
           "test_abs2.py": "from abs2 import safe_abs\n"
                           "assert safe_abs(-7) == 7\n"
                           "assert safe_abs(3) == 3\n"
                           "print('ALL TESTS PASSED')\n"},
          ["test_abs2.py"], "ALL TESTS PASSED"))
    pair3 = (
        T("p3", "A",
          "委派修复 lookup3.py：get_name 应按键取值并在缺键时返回"
          " 'unknown'，当前缺键时返回 None。修复后运行 test_lookup3.py "
          "确认输出 ALL TESTS PASSED。",
          {"lookup3.py": 'def get_name(d: dict) -> str:\n'
                         '    return d.get("name")\n',
           "test_lookup3.py": "from lookup3 import get_name\n"
                              "assert get_name({'name': 'amy'}) == 'amy'\n"
                              "assert get_name({}) == 'unknown'\n"
                              "print('ALL TESTS PASSED')\n"},
          ["test_lookup3.py"], "ALL TESTS PASSED"),
        T("p3", "B",
          "委派修复 slice3.py：first_two 应返回前两个元素（不足时返回"
          "全部），当前返回最后两个。修复后运行 test_slice3.py 确认"
          "输出 ALL TESTS PASSED。",
          {"slice3.py": 'def first_two(xs: list) -> list:\n'
                        '    return xs[-2:]\n',
           "test_slice3.py": "from slice3 import first_two\n"
                             "assert first_two([1, 2, 3]) == [1, 2]\n"
                             "assert first_two([9]) == [9]\n"
                             "print('ALL TESTS PASSED')\n"},
          ["test_slice3.py"], "ALL TESTS PASSED"))
    return [pair1, pair2, pair3]


def environment_paired_tasks() -> list:
    """M5.2 Pilot §三.B：environment 类配对（brief 含'配置/环境变量'
    ——task_category 词面归类 environment；零样本类别对照）。"""
    T = ABTask
    pair4 = (
        T("p4", "A",
          "委派修复应用配置加载：appconfig.py 的 load_config 应读取"
          " config.json 并返回 'port' 字段，当前键名写成了 'prot'。"
          "修复后运行 test_appconfig.py 确认输出 ALL TESTS PASSED。",
          {"config.json": '{"host": "127.0.0.1", "port": 8080}\n',
           "appconfig.py": 'import json\n\n\n'
                           'def load_config(path: str) -> dict:\n'
                           '    with open(path, encoding="utf-8") as f:\n'
                           '        return json.load(f)\n\n\n'
                           'def get_port(cfg: dict) -> int:\n'
                           '    return cfg["prot"]\n',
           "test_appconfig.py": "from appconfig import load_config, get_port\n"
                                "cfg = load_config('config.json')\n"
                                "assert get_port(cfg) == 8080\n"
                                "print('ALL TESTS PASSED')\n"},
          ["test_appconfig.py"], "ALL TESTS PASSED"),
        T("p4", "B",
          "委派修复环境变量读取：env_reader.py 的 get_mode 应从环境"
          "变量 APP_MODE 读取、缺省返回 'prod'，当前缺省写成了 'dev'。"
          "修复后运行 test_env_reader.py 确认输出 ALL TESTS PASSED。",
          {"env_reader.py": 'import os\n\n\n'
                            'def get_mode() -> str:\n'
                            '    return os.environ.get("APP_MODE", "dev")\n',
           "test_env_reader.py": "from env_reader import get_mode\n"
                                 "assert get_mode() == 'prod'\n"
                                 "print('ALL TESTS PASSED')\n"},
          ["test_env_reader.py"], "ALL TESTS PASSED"))
    return [pair4]


def load_m53_base_kg(experiments_json: str) -> KnowledgeGraph:
    """M5.2 Pilot §二：从 M5.3 真实积累记录构建 base KG（3 个真实
    独立核验成功样本——Treatment rebuild 产生真实画像，Control 保持
    无实体）。显式字段与 M5.1 终态集成同形状。"""
    kg = KnowledgeGraph()
    with open(experiments_json, encoding="utf-8") as f:
        d = json.load(f)
    for k, r in sorted(d.get("tasks", {}).items()):
        verified = bool(r.get("independent_verified"))
        outcome = r.get("outcome_kind") or "unresolved"
        kg.add_node(Node(
            id=f"Collab_m53_{k.replace(':', '_')}", weight=0.6,
            label="declarative-episodic", graph_space="episodic",
            extra_attrs={
                "type": "collab_experience",
                "task_id": r.get("task_id") or k,
                "goal": r.get("brief") or "",
                "verdict": "success" if verified else "unresolved",
                "outcome_kind": ("completed" if verified else
                                 "budget_stopped"
                                 if outcome == V_BUDGET else "unresolved"),
                "token_total": r.get("token_total"),
                "usage_observable": bool(r.get("usage_observable")),
                "agent": "openhands", "provider": "openai-compatible",
                "model": "qwen3.8-flash",
                "endpoint_host": "maas.qianwenaiapi.com",
                "agent_claimed": bool(r.get("claimed_completion")),
                "ledger_verified": bool(r.get("ledger_verified")),
                "independent_verified": verified,
                "guidance_present": bool(r.get("proposed_guidance")),
                "guidance_claimed": False,
                "guidance_verified": False,
                "created_ts": time.time()}))
    return kg
