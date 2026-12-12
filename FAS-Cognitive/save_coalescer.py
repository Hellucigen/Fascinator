# -*- coding: utf-8 -*-
"""save_coalescer — 合并式后台保存器（P0-2，2026-11-29 性能审计）。

解决的两个生产问题：
  1. cc 认知线程 `force=True` 同步等待整份 185MB 图写完（P50 10s/P95 226s，
     57/67 保存窗口认知脉冲零启动）；
  2. 旧节流把窗口内的非 force 请求**整单丢弃**（30s 内的图谱变更可能
     一直等不到下一次触发）。

语义（与旧 writer 逐条对齐，仅去掉等待与丢弃）：
  · enqueue(force=False)：非阻塞投递；min_interval_s 窗口内的请求由
    one-shot Timer 幂等合并，**推迟而非丢弃**；
  · enqueue(force=True, wait=True)：绕过节流立即写，调用方阻塞到本轮
    （含折叠补写）完成——API/退出路径的"返回即落盘"契约保留；
  · 单写线程串行 + 折叠：写盘期间新到的请求合并为一次补写，
    "旧快照覆盖新快照"由此天然排除；
  · write_fn() 返回 False/抛异常 → _last_ok 不推进 → 窗口内可重试
    （与旧 _last_save_time 语义一致）。
零依赖（纯标准库），认知层可直接单测。
"""
import threading
import time


class SaveCoalescer:
    def __init__(self, write_fn, min_interval_s=30.0, logger=None):
        self._write_fn = write_fn
        self._min_iv = max(0.0, float(min_interval_s))
        self._log = logger
        self._cv = threading.Condition()
        self._again = False          # 有待写请求（写盘中到达的折叠到这里）
        self._busy = False           # 写盘进行中（含节流等待外的写阶段）
        self._force_req = False      # force 请求越过节流
        self._last_ok = 0.0          # 上次成功写盘时刻（0=从未，首写不限）
        self._defer_timer = None
        self._thread = None

    # ------------------------------------------------ 对外 ----

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._loop, daemon=True, name="save-coalescer")
            self._thread.start()

    def enqueue(self, force=False, wait=False):
        """投递一次保存请求。

        force=True 且 wait=True 时阻塞到本轮（含折叠补写）写完；
        其余情况立即返回（认知线程专用路径 force=False, wait=False）。
        """
        now = time.time()
        if not force and self._last_ok and \
                now - self._last_ok < self._min_iv:
            self._defer()
            return
        with self._cv:
            self._again = True
            if force:
                self._force_req = True
            if not self._busy:
                self._busy = True
            self._cv.notify()
            if force and wait:
                while self._again or self._busy:
                    self._cv.wait()

    def flush_wait(self):
        """退出路径：强制写一次并等待完成。"""
        self.enqueue(force=True, wait=True)

    @property
    def pending(self):
        with self._cv:
            return bool(self._again) or bool(self._busy)

    # ------------------------------------------------ 内部 ----

    def _defer(self):
        """窗口内的非 force 请求 → 排一个窗口结束后的补写（幂等合并）。"""
        with self._cv:
            if self._defer_timer is not None:
                return
            remaining = self._min_iv - (time.time() - self._last_ok)
        t = threading.Timer(max(0.05, remaining), self._defer_fire)
        t.daemon = True
        with self._cv:
            if self._defer_timer is not None:
                return
            self._defer_timer = t
        t.start()

    def _defer_fire(self):
        with self._cv:
            self._defer_timer = None
        self.enqueue(force=False)

    def _loop(self):
        while True:
            with self._cv:
                while not self._again:
                    self._cv.wait()
                self._again = False
                force_now = self._force_req
                self._force_req = False
            # 节流：非 force 时推迟到窗口结束再写（期间持续响应新 force）
            if not force_now and self._last_ok:
                while True:
                    gap = self._min_iv - (time.time() - self._last_ok)
                    if gap <= 0:
                        break
                    with self._cv:
                        if self._force_req:
                            force_now = True
                            self._force_req = False
                            break
                        self._cv.wait(min(gap, 0.5))
            while True:
                with self._cv:
                    self._again = False
                ok = False
                try:
                    ok = bool(self._write_fn())
                except Exception as e:               # noqa: BLE001
                    if self._log:
                        self._log.exception("[SaveCoalescer] 写盘异常: %r", e)
                    ok = False
                if ok:
                    self._last_ok = time.time()
                with self._cv:
                    if not self._again:
                        self._busy = False
                        self._cv.notify_all()        # 唤醒 force 等待者
                        break
                    # 写盘期间又有请求 → 循环补写最新状态
