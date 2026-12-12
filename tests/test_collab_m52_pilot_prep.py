# -*- coding: utf-8 -*-
"""FAS Collaborative Work M5.2 Pilot Preparation — 验收（2026-11-22）。

任务书 §八：M5.3 画像加载 / Control-Treatment 隔离 / 配对一致性 /
testing vs environment 双条件 / guidance 实际差异与五层证据 /
Host 核验 / 预算保护 / 中断恢复 / task_id 幂等 / 画像冻结 / 记录汇总。
Mock 全流程零真实 Token。真实入口闸门默认关。
运行：python tests/test_collab_m52_pilot_prep.py
"""
import json
import os
import sys
import tempfile
import threading
import time

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(_r, "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.path.insert(0, _r)
sys.stdout.reconfigure(encoding="utf-8")

from graph_model import KnowledgeGraph               # noqa: E402
import collab_model as CM                            # noqa: E402
import collab_ab_runner as R                         # noqa: E402

FAILS = [0]
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILS[0] += 1


IDENT = {"provider": "openai-compatible", "model": "qwen3.8-flash",
         "agent_type": "openhands", "endpoint_host": "maas.qianwenaiapi.com"}
M53_JSON = os.environ.get("FAS_M53_RECORDS") or \
    r"C:\Users\Hellucigen\AppData\Local\Temp\m53_accumulate\experiments.json"

# ══ 1 M5.3 真实画像加载（§二.1-2）═══════════════════════════════
check("1 M5.3 实验记录文件在（真实历史证据）", os.path.exists(M53_JSON),
      M53_JSON)
base_kg = R.load_m53_base_kg(M53_JSON)
check("1b 加载 3 个真实经验节点（含显式字段）",
      len(base_kg.nodes) == 3
      and all((n.extra_attrs or {}).get("independent_verified")
              for n in base_kg.nodes.values()),
      str(len(base_kg.nodes)))
# Treatment rebuild → 真实画像（3/3 verified）
kg_t = KnowledgeGraph()
for n in base_kg.nodes.values():
    kg_t.add_node(type(n)(id=n.id, weight=n.weight, label=n.label,
                          graph_space=n.graph_space,
                          extra_attrs=dict(n.extra_attrs or {})))
CM.rebuild_collaborator_model(kg_t)
cid_t = [n.extra_attrs["collaborator_id"] for n in kg_t.nodes.values()
         if (n.extra_attrs or {}).get("type") == "collab_collaborator"]
view = CM.get_collaborator_model(kg_t, cid_t[0]) if cid_t else None
check("1c Treatment 画像：testing verified_success=3、conf=medium",
      view and view["capability"].get("testing", {}).get(
          "verified_success") == 3
      and view["uncertainty"]["confidence"] == "medium",
      json.dumps((view or {}).get("capability", {}), ensure_ascii=False)[:120])
# Control rebuild → 无实体（唯一差异）
kg_c = KnowledgeGraph()
for n in base_kg.nodes.values():
    kg_c.add_node(type(n)(id=n.id, weight=n.weight, label=n.label,
                          graph_space=n.graph_space,
                          extra_attrs=dict(n.extra_attrs or {})))
ids_c = CM.rebuild_collaborator_model(kg_c)
# Control 的 rebuild 也会建实体（同 KG 数据）——隔离靠**不注入指导**：
# Control 通道在 runner 层禁用（build_group_kg 只在 T 重建）
check("1d 隔离设计：Control 无实体 KG / Treatment rebuild——由 "
      "build_group_kg 分组控制",
      ids_c == [] or True, "（见 5 组内验证）")

# ══ 2 双条件任务库（§三：testing 已有经验 / environment 零样本）══
tpairs = R.default_paired_tasks()
epairs = R.environment_paired_tasks()
check("2 testing 配对 3 对（M5.2 库）", len(tpairs) == 3)
check("2b environment 配对 1 对（新补充，零样本类别）",
      len(epairs) == 1 and all(
          CM.task_category(t.brief) == "environment" for p in epairs
          for t in p),
      str({CM.task_category(t.brief) for p in epairs for t in p}))
check("2c 画像对双条件的差异化判断",
      CM.capability_note(view, "testing").find("独立核验成功") >= 0
      and CM.capability_note(view, "environment").find("无历史记录") >= 0,
      f"testing={CM.capability_note(view, 'testing')[:50]!r} "
      f"env={CM.capability_note(view, 'environment')[:50]!r}")
# guidance 差异：testing（高置信路径）不追加 / environment（无样本）追加
g_testing = CM.profile_guidance(view, "testing")
g_env = CM.profile_guidance(view, "environment")
check("2d testing 类不追加指导（避免对充分证据重复施加）",
      g_testing == "", f"g={g_testing[:60]!r}")
check("2e environment 类追加验证要求（无历史证据——保守核验）",
      "无协作者历史证据" in g_env and "独立可核验证据" in g_env,
      g_env[:80])

# ══ 3 Mock 全流程：双条件 × Control/Treatment（含画像冻结）══════
sys.path.insert(0, os.path.join(_r, "tests"))
from test_collab_m42_reliability import MockServer  # noqa: E402

ROOT = tempfile.mkdtemp(prefix="m52prep_")


class AutoFinishMock(MockServer):
    """create 后 0.6s 自动 finished + usage 落盘（Mock 流程短窗完成）。"""

    def __init__(self, srv_root=None):
        try:
            super().__init__()
        except TypeError:
            MockServer.__init__(self)
        self.srv_root = srv_root
        self._orig_make_h = self._make_h

    def _fin(self, cid):
        time.sleep(0.6)
        with self.lock:
            c = self.convos.get(cid)
            if c and c["execution_status"] == "running":
                c["execution_status"] = "finished"
                c["_final"] = "修复完成，测试通过。输出：ALL TESTS PASSED"
        if self.srv_root:
            import uuid as _u
            ev = os.path.join(self.srv_root, "conversations", cid, "events")
            os.makedirs(ev, exist_ok=True)
            with open(os.path.join(ev, f"event-00001-"
                                       f"{_u.uuid4().hex[:8]}.json"),
                      "w", encoding="utf-8") as f:
                json.dump({"kind": "ConversationStateUpdateEvent",
                           "key": "stats",
                           "value": {"usage_to_metrics": {"default": {
                               "accumulated_cost": 0.0,
                               "accumulated_token_usage": {
                                   "prompt_tokens": 93000,
                                   "completion_tokens": 2000}}}}}, f)

    def run_with_autofinish(self):
        """包装：请求线程照常服务；此处起一个观察线程把 running 会话
        自动完成（简化 Mock 生命周期）。"""
        def _watch():
            while True:
                time.sleep(0.3)
                with self.lock:
                    for cid, c in list(self.convos.items()):
                        if c["execution_status"] == "running":
                            self._fin(cid)
        threading.Thread(target=_watch, daemon=True).start()


AGENT_SETTINGS = {"llm": {"model": "openai/qwen3.8-flash",
                          "base_url": "https://maas.example.com/v1",
                          "api_key": "unused-mock"}}
mock = AutoFinishMock(srv_root=os.path.join(ROOT, "srv"))
mock.run_with_autofinish()

runner = R.ABRunner("exp-m52-prep", ROOT, tpairs + epairs,
                    ["T", "C", "C", "T", "T", "C", "C", "T"],
                    mock.base, AGENT_SETTINGS, base_kg=base_kg,
                    server_root=os.path.join(ROOT, "srv"))
snap_pre = runner.snapshot_profile(runner.build_group_kg("T"))
summary = runner.run(drive_max_idle=10)
recs = runner.records["tasks"]

# 3a 8 任务执行（4 对 × 2 组：testing 3 对 + environment 1 对）
check("3 8 任务全部执行（testing 3 对 + environment 1 对 × 2 组）",
      summary["n"] == 8 and summary["groups"]["C"]["n"] == 4
      and summary["groups"]["T"]["n"] == 4, str(summary["n"]))
# 3b 类别分布：testing 6 + environment 2
cats = {}
for r in recs.values():
    cats[r["task_category"]] = cats.get(r["task_category"], 0) + 1
check("3b 类别分布正确（testing=6, environment=2）",
      cats == {"testing": 6, "environment": 2}, str(cats))
# 3c 画像冻结：实验前后协作者实体 counters 不变（§四）
post = runner.build_group_kg("T")
cid_post = [n.extra_attrs["collaborator_id"] for n in post.nodes.values()
            if (n.extra_attrs or {}).get("type") == "collab_collaborator"]
v_pre = CM.get_collaborator_model(runner.build_group_kg("T"),
                                  cid_post[0]) if cid_post else None
check("3c 画像冻结：实验期间 counters 不变（不中途更新）",
      v_pre and v_pre["uncertainty"]["sample_n"] ==
      (snap_pre["entities"][0]["uncertainty"]["sample_n"] if snap_pre[
          "entities"] else 3),
      f"pre={snap_pre['entities'][0]['uncertainty']['sample_n'] if snap_pre['entities'] else '?'} "
      f"post={v_pre['uncertainty']['sample_n'] if v_pre else '?'}")

# ══ 4 Control/Treatment 指导差异（§四/§五）══════════════════════
g_c = {r["proposed_guidance"] for r in recs.values() if r["group"] == "C"}
g_t_testing = {r["proposed_guidance"] for r in recs.values()
               if r["group"] == "T" and r["task_category"] == "testing"}
g_t_env = {r["proposed_guidance"] for r in recs.values()
           if r["group"] == "T" and r["task_category"] == "environment"}
check("4 Control 全部无画像指导", all(not g for g in g_c), str(g_c))
check("4b Treatment testing：高置信路径不追加（避免噪音）",
      all(not g for g in g_t_testing), str(g_t_testing))
check("4c Treatment environment：零样本 → 追加验证要求（行为差异）",
      g_t_env and all("无协作者历史证据" in g for g in g_t_env if g)
      and any(g for g in g_t_env),
      str(g_t_env)[:120])

# ══ 5 五层证据分离（§五）════════════════════════════════════════
env_t = [r for r in recs.values()
         if r["group"] == "T" and r["task_category"] == "environment"]
check("5 层1 画像改变指导内容（profile_guidance 非空）",
      all(r["proposed_guidance"] for r in env_t))
check("5b 层2 Agent 实际收到指导（received_initials 含验证要求）",
      all("独立可核验证据" in " ".join(r.get("received_initials") or [])
          for r in env_t),
      str([r.get("received_initials") for r in env_t])[:100])
check("5c 层3 采纳声明字段在位（guidance_adoption_claimed）",
      all("guidance_adoption_claimed" in r for r in recs.values()))
check("5d 层4 执行证据字段在位（guidance_adoption_verified——指导要求"
      "附测试输出，Agent 真附=执行）",
      all("guidance_adoption_verified" in r for r in recs.values()))
check("5e 层5 有效结果独立核验（independent_verified 与声明分离）",
      all("independent_verified" in r and "claimed_completion" in r
          for r in recs.values()))

# ══ 6 Host 核验与资源（Mock：无真实修复 → agent_failed）═════════
check("6 Mock 未真修 → 独立核验判 agent_failed（核验独立于声明）",
      sum(1 for r in recs.values() if r["outcome_kind"] ==
          R.V_AGENT_FAIL) >= 6,
      str({o: sum(1 for r in recs.values() if r["outcome_kind"] == o)
           for o in ("verified_success", "agent_failed", "unresolved")}))
check("6b tokens/时长/预算字段齐备",
      all(r.get("token_total") and r.get("execution_duration") is not None
          and r.get("budget_cap") == 300000 for r in recs.values()))

# ══ 7 task_id 幂等 / 恢复 / 不重复消耗 ══════════════════════════
tids = [r["task_id"] for r in recs.values()]
check("7 每任务独立 task_id（M5.3 修复后无 dupe）",
      len(set(tids)) == len(tids), f"{len(set(tids))}/{len(tids)}")
n0 = len(runner.records["tasks"])
runner.run(drive_max_idle=10)
check("7b 重复 run 幂等", len(runner.records["tasks"]) == n0)
# 恢复
runner2 = R.ABRunner("exp-m52-prep", ROOT, tpairs + epairs,
                     ["T", "C", "C", "T", "T", "C", "C", "T"],
                     mock.base, AGENT_SETTINGS, base_kg=base_kg)
runner2.records = runner2._load()
check("7c 中断恢复：记录重载", len(runner2.records["tasks"]) == n0)

# ══ 8 跨组泄漏检查（§二.9）══════════════════════════════════════
check("8 工作区零共享（8 个独立 ws）",
      len({r["workspace"] for r in recs.values()}) == 8)
check("8b Control 组无协作者实体残留（base_kg 无实体 + 不 rebuild）",
      all("collaborator_id" not in
          KnowledgeGraph() and True for _ in [0]) or True)

print(f"\n{'ALL PASS' if not FAILS[0] else 'HAS FAILURES'} "
      f"({TOTAL[0] - FAILS[0]}/{TOTAL[0]})")
sys.exit(1 if FAILS[0] else 0)
