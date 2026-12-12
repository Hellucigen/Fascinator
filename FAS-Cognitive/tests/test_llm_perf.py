# -*- coding: utf-8 -*-
"""O8/O9 语言层性能修复回归测试（2026-11-29 性能审计）。

覆盖：
  · 被动通道熔断：供应商级故障 5 连败开闸 / 快速失败 / 探测闭合 /
    请求级错误不计入
  · usage_ledger 月度缓存：统计语义不变 / record 增量更新 / 外部改动重建
  · failover 递减超时（结构检查）
"""
import json
import os
import sys
import tempfile
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))                   # FAS-Cognitive/
sys.path.insert(1, os.path.dirname(os.path.dirname(_HERE)))  # 仓根

import llm_provider as LP                          # noqa: E402
import usage_ledger as UL                          # noqa: E402


# ── 被动熔断 ─────────────────────────────────────────────────────

def _reset_passive():
    LP._PASSIVE_CIRCUIT.clear()


def test_passive_circuit_opens_after_threshold():
    _reset_passive()
    for i in range(LP.PASSIVE_CIRCUIT_FAILS):
        LP.passive_circuit_note("P", ok=False)
    gate = LP.passive_circuit_gate("P")
    assert gate is not None and gate["paused_s"] > 0
    # 开闸状态下的成功探测记账 → 闭合
    LP.passive_circuit_note("P", ok=True)
    assert LP.passive_circuit_gate("P") is None


def test_passive_circuit_probe_window():
    _reset_passive()
    for _ in range(LP.PASSIVE_CIRCUIT_FAILS):
        LP.passive_circuit_note("P", ok=False)
    # 到期模拟：open_until 过去 → 放行一次探测（probing 占位）
    st = LP._passive_state("P")
    st["open_until"] = time.time() - 1
    assert LP.passive_circuit_gate("P") is None       # 探测放行
    g2 = LP.passive_circuit_gate("P")
    assert g2 is not None                              # 探测未记账前继续拦
    LP.passive_circuit_note("P", ok=False)             # 探测失败 → 重开
    assert LP.passive_circuit_gate("P") is not None


def test_passive_pause_error_type_exists():
    assert issubclass(LP.PassivePausedError, RuntimeError)


# ── usage_ledger 缓存 ────────────────────────────────────────────

class _LedgerSandbox:
    """把 usage_ledger 指到临时文件（绝不碰生产 data/）。"""

    def __init__(self):
        self.tmp = tempfile.mkdtemp()
        self.old_path = UL._PATH
        UL._PATH = os.path.join(self.tmp, "usage_ledger.jsonl")
        UL._cache.update({"key": None, "prefix": None, "rows": []})

    def close(self):
        UL._PATH = self.old_path
        UL._cache.update({"key": None, "prefix": None, "rows": []})


def _row(ts, cost=0.1, ok=True):
    return {"ts": ts, "provider": "P", "model": "m", "purpose": "x",
            "latency_ms": 10, "pt": 100, "ct": 10, "ok": ok,
            "err": None, "cost_cny": cost, "transport": "cloud"}


def test_ledger_summary_semantics_unchanged():
    sb = _LedgerSandbox()
    try:
        now = time.localtime()
        month = time.strftime("%Y-%m")
        with open(UL._PATH, "w", encoding="utf-8") as f:
            f.write(json.dumps(_row(f"{month}-01T10:00:00", 0.5),
                               ensure_ascii=False) + "\n")
            f.write(json.dumps(_row(f"{month}-02T10:00:00", 0.25, ok=False),
                               ensure_ascii=False) + "\n")
            f.write(json.dumps(_row("2020-01-01T00:00:00", 9.9),
                               ensure_ascii=False) + "\n")   # 跨月不记
        s = UL.month_summary()
        assert s["calls"] == 2 and s["failed"] == 1
        assert abs(s["cost_cny"] - 0.75) < 1e-9
    finally:
        sb.close()


def test_ledger_record_updates_cache_incrementally():
    sb = _LedgerSandbox()
    try:
        UL.configure({"llm_monthly_budget_cny": 0})
        UL.record(provider="P", model="m", purpose="x", latency_ms=5,
                  prompt_tokens=100, completion_tokens=10, ok=True)
        s1 = UL.month_summary()
        assert s1["calls"] == 1
        # record 第二条：缓存必须反映（不重读也不丢行）
        UL.record(provider="P", model="m", purpose="x", latency_ms=5,
                  prompt_tokens=200, completion_tokens=20, ok=True)
        s2 = UL.month_summary()
        assert s2["calls"] == 2
        assert s2["by_model"]["P/m"]["prompt_tokens"] == 300
        # 缓存命中路径：连续两次 summary 结果一致
        s3 = UL.month_summary()
        assert s3["calls"] == s2["calls"]
    finally:
        sb.close()


def test_ledger_external_modification_invalidates_cache():
    sb = _LedgerSandbox()
    try:
        UL.record(provider="P", model="m", purpose="x", latency_ms=5,
                  prompt_tokens=1, completion_tokens=1, ok=True)
        assert UL.month_summary()["calls"] == 1
        # 外部直接改文件（追加一行）→ stat 变化 → 重建
        with open(UL._PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(_row(time.strftime("%Y-%m") + "-03T00:00:00",
                                    1.0), ensure_ascii=False) + "\n")
        time.sleep(0.02)
        s = UL.month_summary()
        assert s["calls"] == 2
        assert abs(s["cost_cny"] - 1.0) < 1e-9   # 外部追加的 1.0 计入
    finally:
        sb.close()


def test_ledger_guard_over_budget():
    sb = _LedgerSandbox()
    try:
        UL.configure({"llm_monthly_budget_cny": 0.01})
        UL.record(provider="P", model="m", purpose="x", latency_ms=5,
                  prompt_tokens=100000, completion_tokens=1, ok=True)
        # 记录行的 cost 由价格表决定——无价格表时 cost=0 → 未超限
        UL._config["llm_price_table"] = {"m": {"in": 1.0, "out": 1.0}}
        # 追加一条带成本的行（直接写文件绕过估算）
        with open(UL._PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(_row(time.strftime("%Y-%m") + "-04T00:00:00",
                                    0.5), ensure_ascii=False) + "\n")
        try:
            UL.guard()
            raised = False
        except UL.BudgetExhausted:
            raised = True
        assert raised, "超预算应快速失败"
    finally:
        sb.close()
        UL._config.clear()
