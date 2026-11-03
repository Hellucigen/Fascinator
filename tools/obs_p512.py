# tools/obs_p512.py — P5.12 自然观察窗取样器（只读旁路，不写图谱/不发 LLM 调用）
# 运行: E:/Miniforge.envs/Fascinator/python.exe -X utf8 tools/obs_p512.py --loop 100 --every 5
import io
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SINCE = "2026-11-02 09:51"          # 部署完成、新代码加载时刻
OUT = os.path.join(ROOT, "logs", "p512_obs.jsonl")

TEXT_PATTERNS = {
    "intent_formed": r"\[CC\] 意图形成: CI_",
    "twin_suppressed": r"意图形成抑制（近窗已有同 basis",
    "veto_fp_skip": r"同材料近窗已弃权",
    "fail_fp_skip": r"同材料调用失败退避",
    "call_failed": r"主动表达调用失败",
    "denied": r"调用失败\(provider_denied",
    "paused": r"调用失败\(circuit_paused",
    "generic_fail": r"调用失败\(call_failed",
    "empty_resp": r"主动表达空返回",
    "echo_veto": r"主动表达弃权（回声",
    "hub_veto": r"主动表达弃权（纯枢纽|hub_only",
    "quota_veto": r"主动表达弃权（整条都是无出处",
    "semrep_veto": r"语义重复暂缓",
    "expressed": r"\[CC\] 主动表达: CI_",
    "delivered": r"送达|delivery_settled|note_delivery",
}
EVENT_KEYS = {
    "llm_finished": ("llm", "llm_call_finished"),
    "llm_failed": ("llm", "llm_call_failed"),
    "circuit_opened": ("llm", "llm_circuit_opened"),
    "circuit_closed": ("llm", "llm_circuit_closed"),
    "proactive_paused": ("llm", "llm_proactive_paused"),
    "failover_ok": ("llm", "llm_failover_succeeded"),
    "failover_fail": ("llm", "llm_failover_attempt_failed"),
}


def _lines(path):
    if not os.path.exists(path):
        return []
    with io.open(path, encoding="utf-8", errors="replace") as f:
        return f.read().splitlines()


def _jsonl(path):
    for line in _lines(path):
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except Exception:
            continue


def sample(textlog):
    out = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "since": SINCE}
    body = _lines(textlog)
    cut = next((i for i, l in enumerate(body) if l[:16] >= SINCE[:16]), len(body))
    win = "\n".join(body[cut:])
    for k, p in TEXT_PATTERNS.items():
        out[k] = len(re.findall(p, win))

    events = {"llm": _jsonl(os.path.join(ROOT, "logs", "llm.jsonl")),
              "cognition": _jsonl(os.path.join(ROOT, "logs", "cognition.jsonl"))}
    for k, (ch, ev) in EVENT_KEYS.items():
        out[k] = sum(1 for r in events[ch]
                     if str(r.get("ts", "")) >= SINCE and r.get("event") == ev)

    verd = {}
    for r in events["cognition"]:
        if str(r.get("ts", "")) < SINCE or r.get("event") != "express_eval":
            continue
        d = r.get("data") or {}
        key = "%s/%s" % (d.get("verdict"), d.get("reason"))
        verd[key] = verd.get(key, 0) + 1
    out["express_eval"] = verd
    out["express_eval_total"] = sum(verd.values())

    ledger = list(_jsonl(os.path.join(ROOT, "data", "usage_ledger.jsonl")))
    recent = [r for r in ledger if str(r.get("ts", r.get("time", ""))) >= SINCE]
    out["ledger_rows_in_window"] = len(recent)
    out["ledger_ok"] = sum(1 for r in recent if r.get("ok"))
    out["ledger_fail"] = sum(1 for r in recent if not r.get("ok"))

    mem = [l for l in body[cut:] if "[Obs] 内存采样" in l]
    out["obs_samples"] = len(mem)
    out["obs_last"] = mem[-1][-160:] if mem else None
    return out


def main():
    textlog = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else \
        os.path.join(ROOT, "data", "_fas_restart_p512.log")
    loop, every = 1, 5
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--loop":
            loop = int(args[i + 1])
        elif a == "--every":
            every = int(args[i + 1])
    for n in range(loop):
        s = sample(textlog)
        with io.open(OUT, "a", encoding="utf-8") as f:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
        print(json.dumps(s, ensure_ascii=False)[:220])
        if n + 1 < loop:
            time.sleep(every * 60)


if __name__ == "__main__":
    main()
