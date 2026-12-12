# -*- coding: utf-8 -*-
"""Feedback-Guided Action Adaptation 验收（R-协作 M3.2，2026-11-20）。

三层区分：action_guidance（建议）→ planned_action（initial_message 进
台账 steps_log）→ executed_action（Mock 收到的指令 + final_response）。
Mock 侧**捕获 initial_message**——Guidance 真实改变 Agent 收到的指令
（执行级证据）。全隔离 tmp、零 LLM、零生产写入。
运行：python tests/test_collab_action_adaptation.py
"""
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _r)
_cog = os.environ.get("FAS_COG_ROOT") or os.path.join(
    os.path.dirname(_r), "FAS-Cognitive")
if os.path.isdir(_cog) and _cog not in sys.path:
    sys.path.insert(0, _cog)
sys.path.insert(0, os.path.join(_cog, "experiments", "general_loop"))
sys.stdout.reconfigure(encoding="utf-8")

from collab_eval import adapt_collab_action, judge_adopted
from agent_env import AgentTaskEnv
from collab_bridge import AgentServerClient, CollabConfig

FAILURES = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + (f" | {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


FB_SUPPORTED = [{"node_id": "Collab_s1", "kind": "supported",
                 "summary": "模块X 有 2 个函数无单元测试",
                 "task_id": "t1"}]
FB_CONTRA = [{"node_id": "Collab_c1", "kind": "contradicted",
              "summary": "模块X 缺口已被后续工作补齐", "task_id": "t2"}]
FB_UNRES = [{"node_id": "Collab_u1", "kind": "unresolved",
             "summary": "模块X 上次结果未经核验", "task_id": "t3"}]
FB_IRREL = [{"node_id": "Collab_i1", "kind": "supported",
             "summary": "厨房调料分类完成", "task_id": "t4"}]


# ══ 1 adapt_collab_action 四类反馈 → 行动指导 ════════════════════
ad_s = adapt_collab_action(feedbacks=FB_SUPPORTED)
check("1a supported → 检查优先行动指导",
      any("重新确认" in g for g in ad_s["action_guidance"]),
      str(ad_s["action_guidance"]))
check("1b adaptation_basis 可追溯（fb 节点 id）",
      ad_s["adaptation_basis"][0]["from"] == "Collab_s1")

ad_c = adapt_collab_action(feedbacks=FB_CONTRA)
check("1c contradicted → avoidance 指导（先确认现状不沿用旧结论）",
      any("不直接执行基于旧判断的修改" in a
          for a in ad_c["avoidance_guidance"]), str(ad_c))

ad_u = adapt_collab_action(feedbacks=FB_UNRES,
                           brief="检查模块X的函数测试覆盖",
                           verify_retry_cap=1)
check("1d unresolved → 独立验证要求 + verify_retry_cap 提升",
      ad_u["verification_requirements"]
      and ad_u["verify_retry_cap_override"] == 2, str(ad_u)[:150])

ad_none = adapt_collab_action(feedbacks=[])
check("1e 无反馈 → 零适应（不强行改变行动）",
      not ad_none["action_guidance"] and not ad_none["avoidance_guidance"]
      and not ad_none["initial_message_append"])

ad_i = adapt_collab_action(feedbacks=FB_IRREL, brief="检查模块X的函数测试覆盖")
check("1f 无关反馈不产生相关指导（词面不同零命中）",
      not ad_i["action_guidance"], str(ad_i["action_guidance"]))

# F 冲突并存 → 当前状态确认步骤（不偏向任何一方）
ad_f = adapt_collab_action(feedbacks=FB_SUPPORTED + FB_CONTRA)
check("1g supported/contradicted 并存 → 当前状态确认步骤",
      any("支持与推翻并存" in g for g in ad_f["action_guidance"]),
      str(ad_f["action_guidance"])[:200])

# G fresh evidence 覆盖历史建议
ad_g = adapt_collab_action(feedbacks=FB_SUPPORTED, fresh_evidence=True)
check("1h fresh_evidence 覆盖（不重复检查）",
      not any("重新确认" in g for g in ad_g["action_guidance"]),
      str(ad_g["action_guidance"]))

# ══ 2 Mock（捕获 initial_message——executed 级证据）══════════════
class MockAgentServer:
    def __init__(self):
        self.convos = {}
        self.received_initial = []          # 捕获 Agent 实际收到的指令
        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), self._make_h())
        self._srv.daemon_threads = True
        self.port = self._srv.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self._srv.serve_forever, daemon=True,
                         name="mock-m32").start()

    def _make_h(self):
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                payload = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self):
                p = self.path
                if p == "/":
                    self._send(200, {"name": "mock"})
                elif p.startswith("/api/conversations/"):
                    cid = p.rsplit("/", 1)[-1]
                    c = outer.convos.get(cid)
                    self._send(200 if c else 404,
                               {"id": cid,
                                "execution_status": (c or {}).get(
                                    "execution_status", "idle")})
                else:
                    self._send(404, {"error": "no route"})

            def do_POST(self):
                ln = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(ln) or b"{}")
                p = self.path
                if p == "/api/conversations":
                    im = (body.get("initial_message") or {}).get(
                        "content", [{}])
                    text = im[0].get("text", "") if im else ""
                    outer.received_initial.append(text)
                    import uuid
                    cid = f"uuid-{uuid.uuid4().hex[:8]}"
                    outer.convos[cid] = {"execution_status": "idle",
                                         "final": "已按指令执行并给出结果。"}
                    self._send(201, {"id": cid, "execution_status": "idle"})
                elif p.endswith("/run"):
                    cid = p.split("/")[3]
                    c = outer.convos.get(cid)
                    if c is not None:
                        c["execution_status"] = "finished"
                        c["final"] = "已按指令执行并给出结果。"
                    self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "no route"})

        return H

    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


mock = MockAgentServer()
client = AgentServerClient(CollabConfig(base_url=mock.base))


def mk_env(guidance, brief="检查模块X的函数测试覆盖并生成报告"):
    return AgentTaskEnv(client, brief, "E:/_m32_ws",
                        poll_deadline_s=3.0, poll_interval_s=0.1,
                        guidance_append=guidance)


# ══ 3 执行级验证：guidance 真实改变 Agent 收到的指令 ══════════════
BASE_GUID = ""
env_base = mk_env(BASE_GUID)
env_base.execute({"name": "submit_agent_task", "args": {}})
base_received = mock.received_initial[-1]
check("2a 基线：Agent 收到原始 brief（无追加段）",
      "[经验指导]" not in base_received and "模块X" in base_received,
      base_received[:80])

GUID_S = ("\n[经验指导] 先重新确认此前发现的缺口现状（历史任务曾核验同类"
          "缺口），确认仍存在后再执行修改")
env_s = mk_env(GUID_S)
env_s.execute({"name": "submit_agent_task", "args": {}})
received_s = mock.received_initial[-1]
check("2b supported 指导真实进入 Agent 指令（执行级证据）",
      "[经验指导]" in received_s
      and "重新确认此前发现的缺口现状" in received_s,
      received_s[:120])

# Agent 回复体现指导 → adopted=True；未体现 → False（不虚构）
judge_hit = judge_adopted(GUID_S, "我先确认了缺口现状，发现仍在，再执行的修改。")
judge_miss = judge_adopted(GUID_S, "已经把所有函数都改完了。")
check("2c 采纳判定：回复体现指导 → adopted=True",
      judge_hit["adopted"] is True, str(judge_hit))
check("2d 未采纳如实记录（不虚构适应成功）",
      judge_miss["adopted"] is False, str(judge_miss))

# ══ 4 Control / Treatment / Negative 对照（同 brief 异反馈）═══════
ad_ctl = adapt_collab_action(feedbacks=[], brief="检查模块X")
ad_trt = adapt_collab_action(feedbacks=FB_SUPPORTED, brief="检查模块X")
ad_neg = adapt_collab_action(feedbacks=FB_IRREL, brief="检查模块X")
env_ctl = mk_env(ad_ctl["initial_message_append"])
env_ctl.execute({"name": "submit_agent_task", "args": {}})
ctl_msg = mock.received_initial[-1]
env_trt = mk_env(ad_trt["initial_message_append"])
env_trt.execute({"name": "submit_agent_task", "args": {}})
trt_msg = mock.received_initial[-1]
env_neg = mk_env(ad_neg["initial_message_append"])
env_neg.execute({"name": "submit_agent_task", "args": {}})
neg_msg = mock.received_initial[-1]
check("3a Control（无反馈）与 Treatment（supported）指令不同",
      ctl_msg != trt_msg and "[经验指导]" in trt_msg
      and "[经验指导]" not in ctl_msg)
check("3b Negative（无关反馈）与 Control 指令一致",
      neg_msg == ctl_msg, f"{neg_msg[:60]} vs {ctl_msg[:60]}")

# ══ 5 能力缺口如实（J 场景）═════════════════════════════════════
ad_gap = adapt_collab_action(
    feedbacks=FB_UNRES,
    reasoning={"judgment": "需要运行测试验证", "approach_adjustment": ""},
    brief="模块X 运行测试验证", verify_retry_cap=1)
check("5a 验证要求为指令传递（Agent 侧自主采纳，非 TaskLoop 可核验步骤）",
      any("可核验证据" in v for v in ad_gap["verification_requirements"]))
check("5b 如实标注：采纳情况为声明级，不伪装成执行事实",
      any("Agent 是否采纳由终态评价判定" in b.get("effect", "")
          for b in ad_gap["adaptation_basis"]), str(ad_gap["adaptation_basis"])[:200])

mock.close()

print(f"\n{'ALL PASS' if not FAILURES else 'HAS FAILURES'} "
      f"({TOTAL[0] - len(FAILURES)}/{TOTAL[0]})")
sys.exit(1 if FAILURES else 0)
