# continuous_cognition.py — 持续认知循环 + 交流意图（Communication Intention）
# ============================================================================
# 设计原则（FAS Continuous Cognition 规范）：
#   1. 主动交流是认知运行的结果，不是定时聊天功能
#   2. 持续运行 ≠ 持续调 LLM：tick 只跑图谱机制（衰减/扩散/检索/评估），
#      仅当一个 CI 通过表达决策后才调 1 次 LLM 做语言实现
#   3. CI 是图节点（self 空间），不是动作枚举：可保持/增强/竞争/抑制/消亡
#   4. "不表达"是合法且常态的结果
#   5. 可解释性：每个 CI 携带 basis/激活路径/得分/决策原因
#
# 状态机：forming → ready → expressed
#                ↘ discarded（激活衰减出局）
# ready 且未达表达阈值 = WAIT（自然滞留，可被后续脉冲再次增强）
#
# LLM 调用点：仅 _express() 内 1 次 nlp.ask("proactive_express")。
# ============================================================================

import logging
import math
import re
import threading
import time
from collections import deque
from datetime import datetime

from graph_model import (Node, Edge, now_str, ENGINE_PART_LABELS,
                         is_modulator_node, is_state_mirror,
                         is_content_scaffold, is_internal_trace)

# 身份枢纽（2026-10-25）：可参与念头 basis（与真事件共激活），但不得
# 成为**唯一**内容——见 _merge_or_form 的纯身份拒绝。
_IDENTITY_HUBS = frozenset({"用户", "Fascinator", "Haru", "Self"})
from graph_evolution_log import get_evolution_log

logger = logging.getLogger(__name__)

# P5.14 S2b：立场节点 id 单源（personality_seed 是唯一定义处；render 与
# CC 类属性共用。导入失败=空集，重排与读数全部安全退化）
try:
    from personality_seed import STANCE_SEEDS as _PS_SEEDS
    _STANCE_ID_SET = frozenset(s["id"] for s in _PS_SEEDS)
except Exception:                                # noqa: BLE001
    _STANCE_ID_SET = frozenset()

# 状态常量
ST_FORMING = "forming"
ST_READY = "ready"          # 达到形成阈值；未达表达阈值即 WAIT
ST_EXPRESSED = "expressed"
ST_DISCARDED = "discarded"

MAX_CI_NODES = 20           # 图中 CI 节点保留上限（含历史，防膨胀）
MAX_ACTIVE = 3              # 同时活跃（forming/ready）的 CI 数上限（竞争）
BASIS_KEEP = 6


class ContinuousCognition:
    """持续认知循环：无输入时继续图谱认知活动，并从图状态形成交流意图。"""

    # ── 统一认知循环默认参数（config["cognitive_loop"] 同构可覆盖；
    #    与 cognitive_field 的 DEFAULT_* 同一模式：config 缺位时系统
    #    最低可运行，调参走 config）────────────────────────────
    _DEFAULT_LOOP = {
        "reactivation": {
            "weights": {"importance": 0.25, "recency_gap": 0.20,
                         "field_coupling": 0.25, "drive_tie": 0.15,
                         "novelty": 0.10, "noise": 0.15},
            "half_life_s": 900, "cold_field_activation": 0.35,
            "min_interval_ticks": 2, "count": 4, "boost": 1.2,
            "recent_penalty": 0.6, "recent_window_s": 180},
        "intention_kinds": {
            "communication": {"signals": {
                "social_relevance": 0.45, "user_relevance": 0.40,
                "emotion_present": 0.20, "drive.social": 0.35,
                "network.DMN": -0.15}},
            "exploration": {"signals": {
                "drive.curiosity": 0.50, "unknown_present": 0.35,
                "novelty": 0.10, "network.DMN": 0.25,
                "social_relevance": -0.20}},
            "action": {"signals": {
                "world_resource": 0.30, "world_hostile": 0.35,
                "goal_present": 0.30, "drive.learning": 0.25,
                "network.CEN": 0.25, "social_relevance": -0.10}},
            "reflection": {"signals": {
                "tension.self_contradiction": 0.45,
                "drive.consistency": 0.45, "network.DMN": 0.20}},
            "attention_shift": {"signals": {
                "salience": 0.35, "novelty": 0.30, "network.DMN": 0.30,
                "field_change": 0.20}}},
        "max_active_per_kind": 2,
        "focus": {"topk_base": 15, "weights": {
            "concentration": 0.60, "coherence": 0.15, "continuity": 0.08,
            "novelty": 0.10, "drive_support": 0.07}},
        "pulse_gate": {"min_field_change": 0.8, "max_interval_s": 25},
        "pressure": {
            "node": "反思压力", "threshold": 1.2,
            "sources": {"action_failure": 0.25, "negative_feedback": 0.30,
                         "prediction_error": 0.15, "intention_lost": 0.20,
                         "novel_experience": 0.05},
            # 注意力焦点"新到什么程度"才算一次新经历（R2 P11/D-10：这一档压力原先
            # 有表、有金额，但**全仓没有一个 emit 点**，等于这个来源不存在）。
            # 判据用已经算好的 `novelty = 1 − 连续性`（焦点集合与上一拍的 Jaccard），
            # 不另起一套"新颖度"——两处各算一个新颖度才是真正的平行状态。
            "novel_min_novelty": 0.5,
            "max_inject": 2.5, "cooldown_s": 600},
    }

    def __init__(self, kg, engine, nlp, buffer, config, chat_log=None,
                 channels=None):
        self.kg = kg
        self.engine = engine
        self.nlp = nlp
        self.buffer = buffer
        self.config = config
        self.chat_log = chat_log
        # 外部表达通道（fas.protocols.ExpressionChannel，如 Charon 桌面
        # 气泡）：在表达产出时刻投递，不依赖网页端 _queue 轮询。空=零行为变化。
        self.channels = list(channels or [])
        self._evo = get_evolution_log()

        cfg = config.setdefault("continuous_cognition", {})
        cfg.setdefault("tick_seconds", 2.5)
        cfg.setdefault("pulse_every_ticks", 4)        # ~10s 一次认知脉冲
        cfg.setdefault("form_threshold", 0.55)        # CI 形成阈值
        cfg.setdefault("express_threshold", 0.62)     # 表达阈值（高于形成）。
        # 2026-10-24：0.78→0.62。代码事实：CI 出生激活 0.8-0.9 且每拍 ×0.9
        # 衰减，0.78 门槛叠加情绪调制（实测抬到 0.839）→ 出生即压线、两三拍
        # 必死（below_bar 123 次/日，最高分 0.615 vs 门槛 0.839）。0.62 让
        # 出生拍与反刍强化的念头实际可达；防高频仍由 inhibition_cooldown_s
        # 与 max_expressions_per_hour 把守，不是靠门槛硬扛。
        cfg.setdefault("discard_below", 0.10)
        cfg.setdefault("decay_per_pulse", 0.90)
        cfg.setdefault("inhibition_cooldown_s", 60)   # 调度 floor：两条主动消息的最小物理间隔
        cfg.setdefault("max_expressions_per_hour", 6)
        # 对话"热着"时主动静默（2026-10-29"对话太破碎"实修）：主动表达的
        # 职责是你沉默时破冰，不是在你俩正一来一回时每隔约 60s 往对话里插
        # 一大段独白（既抢被动的话、又每段另起话头）。用户最近一次输入后的
        # 这段窗口内，主动整段不评估；静默够久（默认 2min）才恢复主动搭话。
        cfg.setdefault("proactive_hot_gap_s", 120)
        # 念头级语义去重（2026-10-28 反刍实锤：同一抽象念头 36 分钟里换
        # 比喻连发 19 条——基座身份级 duplicate_recent 被"蹭一个新触点"
        # 绕开，字面回声闸又拦不住换了措辞的复写）。复用**本地**嵌入（零
        # 新增 LLM、零在线裁判）在生成后比对"这句"与"近期已说出口的主动
        # 念头"：语义高度相似 **且** 无新证据/新配方 → 判反刍、这一拍沉默。
        # 逃逸阀（不只看余弦）：带新原料/新推论的有价值延续一律放行——
        # 去重不得误杀正常自主联想。阈值偏保守，宁可漏拦不误杀。
        cfg.setdefault("spoken_ring_size", 12)        # 会话内近期已说念头环容量
        # 反刍比对窗 1h（2026-10-29 实锤：五连自我纠正跨 71min，30min 窗放走后半）。
        # 真新料仍有 _has_new_evidence 逃逸，窗加宽不伤真进展。
        cfg.setdefault("spoken_ring_window_s", 3600)
        # 「最近已说出口」材料里，自己刚说出口（≤30min）的主动话不再喂回给她——
        # 那是她点评自己上一条的燃料（自我点评循环）。字面复读拦截不受影响
        # （回声闸/语义环闸照跑），只是不再把燃料递到嘴边。
        cfg.setdefault("self_spoken_quiet_s", 1800)
        # ── P5.13 经历/归因硬校验（闸在出口，不在 prompt）──
        cfg.setdefault("grounding_overlap", 0.30)       # 声明与真实行动行的最大字面复用率
        cfg.setdefault("grounding_min_grams", 3)        #  gram 数不足时不判（短句必误判）
        cfg.setdefault("grounding_user_lookback_s", 259200)  # 3 天内有你的原话才算"你说过"
        cfg.setdefault("grounding_miss_max", 3)         # 同一念头无据声称几次后废弃（防每拍重烧）
        cfg.setdefault("semantic_repeat_sim", 0.86)   # 同念头换皮余弦判据（实测无关话题≈0.31、近义复写≈0.94，取中段保守；纯余弦只抓紧复写）
        cfg.setdefault("semantic_corebasis_sim", 0.6)  # 去身份后核心概念簇 Jaccard 判据（同一概念簇无新料重讲）
        cfg.setdefault("semantic_repeat_max", 2)      # 同一念头连续判反刍几次后废弃（防每拍重烧 LLM）
        # reinforced 语义（2026-10-16 修正）：重复扫描/重复选中同一焦点不再
        # 自动等价于一次重访。计入强化需同时满足：① 焦点强度比上次强化时
        # 记录的新高分（rehearsal_base）至少再涨 eps——未被消费的上涨会一直
        # 等在那里，间隔一到即结算，新信息复活旧话题不会丢；② 距上次强化
        # ≥ rehearsal_gap_s——强化速率与扫描节拍解耦。此前 reinforced 实为
        # 选中次数（实测 reinforced=29 而激活 0.0），会被衰减固化的 damp
        # 下限拖成慢衰减僵尸、自我强化。
        cfg.setdefault("reinforce_rise_eps", 0.05)
        cfg.setdefault("rehearsal_gap_s", 120.0)
        # 论文 §3.3 自主意识模块：离线自由思考/思维跳跃/反思自问
        cfg.setdefault("reignite_every_pulses", 3)    # 冷场需持续的拍数（调制层缺位时的兜底）
        cfg.setdefault("reignite_count", 3)           # 每次唤醒的记忆事件数
        cfg.setdefault("reignite_boost", 1.2)
        # 离线经验重放微调（batch_max/seeds_max/预算/退避等，默认值集中在
        # experience_replay.DEFAULTS——这里空 dict = 全用默认，勿在此复制）
        cfg.setdefault("replay", {})
        cfg.setdefault("thought_every_pulses", 12)    # 低频自由思考（1 次 LLM）
        cfg.setdefault("thought_min_interval_s", 900) # 思考最小间隔 15 分钟
        cfg.setdefault("offline_reflection", True)    # 长时间静默+有未反思表达时自问
        cfg.setdefault("index_sync_every_ticks", 5)   # 每 5 tick 把新节点增量编入语义索引
        cfg.setdefault("monitor_poll_every_ticks", 4)  # 每 4 tick 轮询到期状态检测器
        cfg.setdefault("autonomy_every_ticks", 4)      # 每 4 tick 跑一次自主决策（≈10s）
        cfg.setdefault("clock_every_ticks", 24)         # 每 24 tick（≈60s）更新世界时钟状态
        self.cfg = cfg
        # 统一认知循环（2026-09-20）：cognitive_loop 段是反应性参数真源
        # （config 逐键覆盖内置默认——离线/测试 config 缺段也能运行）
        merged = {k: (dict(v) if isinstance(v, dict) else v)
                  for k, v in self._DEFAULT_LOOP.items()}
        for k, v in ((config or {}).get("cognitive_loop") or {}).items():
            prev = merged.get(k)
            if isinstance(v, dict) and isinstance(prev, dict):
                m = dict(prev)
                m.update(v)
                merged[k] = m
            else:
                merged[k] = v
        self._loop_cfg = merged
        self._last_focus_sig = []       # 上一脉冲焦点签名（连续性/新颖性）
        self._last_pulse_ts = 0.0       # 脉冲时间兜底门
        self._last_react_ts = 0.0       # 再点火 cooldown
        self._cold_beats = 0          # 连续观测到"场过冷"的拍数（R2 P8 防抖）
        self._reactivated_recent = {}   # node → 最近点亮时刻（重复惩罚）
        self._field_sig_prev = None     # 激活场签名（变化量门）

        self._thread = None
        self._stop = threading.Event()
        self._busy = threading.Event()   # /api/nlp 处理中 → 暂停 tick 扩散
        self._lock = threading.RLock()
        self._tick = 0
        self._pulse_seq = 0          # 脉冲序号（B5 出生拍豁免的键；_tick 在
                                     # busy 期不前进，不能当"同一拍"的判据）
        self._last_express_ts = 0.0
        self._last_user_ts = 0.0          # 最近一次"用户输入"时刻（对话热度真源）
        self._express_count_hour = []
        self._queue = []                 # 待取主动消息 [{ci_id, text, ...}]
        # 会话内"已说出口的主动念头"嵌入环（语义去重材料，仅本进程，不落图）：
        # 每条 {ts, vec(list float 归一), basis(set), goal}。反刍是会话内现象，
        # 环足够承载；重启清空不影响正确性。
        self._spoken_ring = deque(maxlen=int(cfg.get("spoken_ring_size", 12)))
        self._last_outcome_negative = False
        self._last_outcome_ts = 0.0        # 委屈不再全天闩死（20:0x 校准）
        # 枢纽背景激活：Self/用户 一跳事实的地板集（时钟拍刷新，每拍施加）
        self._hub_targets = {}
        self._last_thought_ts = 0.0
        self._last_offline_reflect = 0.0
        self.reflection = None           # 可选：ReflectionEngine 引用（离线自问）
        self._emb_mgr = None             # 可选：EmbeddingManager（新节点增量入索引）
        self.regulation = None           # 可选：CognitiveRegulation（检测器轮询）
        self.autonomy = None             # 可选：AutonomousLoop（自主行动节拍）
        self.action_manager = None       # 可选：ActionManager（动作推进/中断/结算）
        self.drive_evaluator = None      # 可选：DriveEvaluator（自主期驱动力刷新）
        self.internal_state = None       # 可选：InternalState（激素衰减 tick）
        self.timeline = None             # 可选：ExperienceTimeline（时钟迁移事件入统一时间轴）
        self._replay = None              # 可选：ExperienceReplay（离线经验重放调度层，惰性建）

    # ── 生命周期 ──────────────────────────────────────────

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="continuous-cognition", daemon=True)
        self._thread.start()
        logger.info("[CC] 持续认知循环已启动 "
                    f"(tick={self.cfg['tick_seconds']}s, pulse_every={self.cfg['pulse_every_ticks']})")
        import fas_log
        fas_log.get_logger(fas_log.COGNITION).info(
            "loop_started", "持续认知循环已启动",
            tick_s=self.cfg["tick_seconds"],
            pulse_every=self.cfg["pulse_every_ticks"])

    def stop(self):
        self._stop.set()

    def set_busy(self, busy: bool):
        """/api/nlp 处理期间置位，tick 扩散让位，避免与请求内扩散叠加。"""
        if busy:
            self._busy.set()
        else:
            self._busy.clear()

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.tick_once()
            except Exception as e:
                logger.warning(f"[CC] 循环异常: {e}")
                import fas_log
                fas_log.get_logger(fas_log.COGNITION).exception(
                    "cc_loop_exception", f"循环 tick 异常: {e}")
            self._stop.wait(self.cfg["tick_seconds"])
        import fas_log
        fas_log.get_logger(fas_log.COGNITION).info(
            "loop_stopped", "持续认知循环已停止", tick=self._tick)

    def tick_once(self):
        """一个认知 tick。图谱扩散/脉冲在对话回合期间让位（busy）；
        **具身行动推进永不停**（Bug 修复 2026-09-20）：回合内 busy 曾冻结
        整个 tick 体，一次 40~80 秒的 LLM 回合把在飞动作的轮询/结算也冻住
        ——她"一思考就站住"，走到了也不结算（实测日志 01:09:36 出发的
        navigate 直到回合结束都没 poll）。行动推进不碰扩散前沿，
        与回合内的 activate/diffuse 没有资源冲突。"""
        if not self._busy.is_set():
            self._tick += 1
            # 手动 auto 模式开启时让位其扩散，避免双重扩散
            if not getattr(self.engine, "_running", False):
                self.engine.decay_step()
                self.engine.diffuse_step()
            # 枢纽背景激活（2026-10-17 用户设计）：把 Self/用户 的常激活
            # 事实钳回地板——地板钳位即"增量=衰减量"的平衡，高于地板不加，
            # 永不 runaway（self_graph）。必须在让位分支**外面**：后台
            # auto 扩散自己衰减但不施地板，放进去该模式就永久没地板。
            try:
                import self_graph as _sg
                _sg.apply_hub_floors(self.kg, self.engine,
                                     self._hub_targets)
            except Exception:                         # noqa: BLE001
                pass
                import fas_log
                fas_log.aggregator(
                    "cc_diffusion_ticks", fas_log.ACTIVATION,
                    "diffusion_ticks", flush_every_s=120.0,
                    msg="后台图谱扩散（聚合）").add()
            # 激素衰减：phasic 快速回 0、level 向 baseline 回归。
            # 只动内存值（落盘仍走既有 cycle 边界），不新增磁盘压力。
            # §16 实验屏蔽 internal_state_heartbeat：decay/drift/needs 三个
            # 写入节拍全跳过 ⇒ 内部状态钉在装配时刻（排除心情/激素漂移干扰）。
            _is_shielded = False
            try:
                import experiment_mode as _xm
                _is_shielded = _xm.shield("internal_state_heartbeat")
            except Exception:
                pass
            if self.internal_state is not None and not _is_shielded:
                try:
                    self.internal_state.tick_decay()
                    # 需求控制器（Phase 2+ 补账）：有 provider 的维度向
                    # 世界信号缓步收敛；没接 provider 的不动。
                    #
                    # R2 P9：这一拍把**图上**的 需求↔调制器 耦合走两步——
                    #   ① 需求→调制器（`apply_need_drift`）：缺口按边权慢慢抬/压通道；
                    #   ② 调制器→需求（`bias=`）：通道水位反过来给靶值一个连续位移。
                    # 一正一反成**负反馈**（缺口→抬通道→靶值收敛缺口→通道回落），
                    # 有界性由两侧钳位保证（① 唯一写入口+受体曲线，② 需求量程）。
                    # dt 用本拍的实际时长（tick 节拍被回合暂停时不会补跳）。
                    # （R2 P10 的 ⓪ 步"昼夜→清醒度漂移"已删除，2026-10-17 用户
                    #   裁定：AI 没有疲劳/清醒的生理——时段是知识不是睡眠压力。）
                    _need_bias = {}
                    try:
                        import modulator_subgraph as _ms
                        _dt = float(self.cfg["tick_seconds"]) / 60.0
                        _ms.apply_need_drift(self.kg, self.internal_state,
                                             self.config, dt_min=_dt)
                        _need_bias = (_ms.graph_biases(
                            self.kg, self.internal_state, self.config)
                            or {}).get("need") or {}
                    except ImportError:
                        pass
                    self.internal_state.update_needs_from_signals(
                        bias=_need_bias)
                except Exception as _de:
                    logger.debug(f"[CC] 内部状态控制跳过: {_de}")
            # 参数调制（论文"参数节点化"最小兑现；2026-09-20 Drive 重构
            # 收编）：情绪唤醒/皮质醇压力喂入 CognitiveField 语境，
            # diffusion.param_gain 由统一调制层合成（网络态/激素/张力一并
            # 生效），引擎经 engine.modulation 读回。只读既有状态。
            try:
                _ar = 0.0
                with self.kg._lock:
                    for _n in self.kg.nodes.values():
                        if (_n.extra_attrs or {}).get("type") == "emotion"                                 and _n.activation > _ar:
                            _ar = min(1.0, _n.activation / 3.0)
                _st = 0.0
                if self.internal_state is not None:
                    # 参数通道（context.stress）读**慢分量偏移**：modulator_dev 已经
                    # 减过基线并过受体曲线，这里不再自己 level−baseline（R2 P3）。
                    _st = max(0.0, min(1.0,
                                       float(self.internal_state.modulator_dev(
                                           "cortisol") or 0.0)))
                if self.drive_evaluator is not None:
                    try:
                        self.drive_evaluator.set_context_value("arousal", _ar)
                        self.drive_evaluator.set_context_value("stress", _st)
                        self.drive_evaluator.refresh_modulation()
                    except Exception:
                        pass
                self.engine.update_param_modulation(_ar, _st)
            except Exception as _pme:
                logger.debug(f"[CC] 参数调制跳过: {_pme}")
            # ── 再点火 / 认知脉冲：由"场状态"决定是否运行（§十一）──
            # 不堆固定闹钟：reactivation 由场冷度触发（火种不足才撒），
            # pulse 由激活场累积变化触发（有认知素材才采样），
            # cooldown/时间上限只作兜底，不是主要条件。
            self._reactivate_gate()
            self._pulse_gate()
            self._replay_gate()      # 空闲经验重放（对话期不到此拍，天然可抢占）
            self._commitment_gate()  # 持续承诺门（P3：结果就绪→点亮回访）
            if self._tick % self.cfg["thought_every_pulses"] == 0:
                self._free_think()
            if (self._tick % self.cfg["monitor_poll_every_ticks"] == 0
                    and self.regulation is not None):
                # 状态检测器轮询：只采样已登记数据源的 poll 型检测器，
                # 无数据源时零成本返回（不新建线程，借用既有 tick 节拍）
                try:
                    self.regulation.poll_due()
                except Exception as _re:
                    logger.warning(f"[CC] 检测器轮询跳过: {_re}")
            if (self._tick % self.cfg["index_sync_every_ticks"] == 0
                    and self._emb_mgr is not None):
                # 索引跟随图谱：新节点（能力/事件/未知）进语义召回
                self._emb_mgr.flush_pending(self.kg)
            self._maybe_offline_reflect()
            # tick 边界：清空本轮激活来源（本 tick 的注入只在本 tick
            # 免扣；下一 tick 的注入重新登记）。对话期 CC 暂停，
            # 来源由 app 回合末的 clear_anchors 清空。
            self.engine.clear_anchors()
        # ── 具身推进：busy 与否都要跑的部分在下面 ──
        # 世界时钟（temporal 重构 2026-09-20）：时间状态与用户输入无关、
        # 与 busy 无关——现实时间持续写入图谱（分钟级地板 + 迁移脉冲）。
        # 用真实时间门而非 _tick 取模：busy 期 _tick 冻结，时钟不能停。
        if time.time() - getattr(self, "_last_clock_ts", 0.0) >= \
                max(10.0, float(self.cfg["clock_every_ticks"])
                    * float(self.cfg["tick_seconds"])):
            self._last_clock_ts = time.time()
            try:
                # 世界时钟=事实认知（她知道现在是凌晨，能谈时段），保留；
                # 跨时段曾作为"清醒度调制事件"（R2 P10 快通道）已删除
                # （2026-10-17 用户裁定：AI 无疲劳/清醒的生理机制）。
                from temporal_awareness import update_clock_state
                update_clock_state(self.kg, self.engine,
                                   timeline=self.timeline)
                # 枢纽背景：重取一跳事实地板集（60s 级，边变了自动跟上）。
                # 顺带确保疾病·关怀种子包在场（幂等，首拍之后几乎全空转）。
                import self_graph as _sg
                try:
                    import disease_care_pack as _dcp
                    _dcp.ensure(self.kg, self.config)
                except Exception:                     # noqa: BLE001
                    pass
                self._hub_targets = _sg.hub_floor_targets(
                    self.kg, self.config)
            except Exception as _ce:
                logger.debug(f"[CC] 时钟更新跳过: {_ce}")
        # 自主"决策"仍在非 busy 期做（回合期用户正在交互，回合开头的
        # notify_user_activity 已经接管；busy 期 _tick 不前进，取模调度
        # 会失效）。但动作推进/结算（action_manager）永远继续——
        # 这正是"一边做事一边说话"的执行面。
        _auto_out = None
        if self.autonomy is not None and not self._busy.is_set() \
                and self._tick % self.cfg["autonomy_every_ticks"] == 0:
            # 自主行动决策：确定性、零 LLM、最小间隔由 autonomy 自己把关
            # （模式关闭/未连接/无依据时它只会如实返回"没做"）
            try:
                # 驱动力先刷新（Bug 修复 2026-09-19：evaluate 原本只在
                # 对话轮跑，纯自主模式下 CuriosityDrive 节点被衰减吃光
                # （实测掉到 0.023），observe/approach 候选永远低于
                # 阈值 → 她在游戏里结构性瘫痪不动。5s 缓存，成本低）
                if self.drive_evaluator is not None:
                    self.drive_evaluator.evaluate()
                _auto_out = self.autonomy.tick()
            except Exception as _ae:
                _auto_out = None
                logger.warning(f"[CC] 自主行动跳过: {_ae}")
        if self.action_manager is not None:
            # Action 节点推进（每个 tick）：在飞动作轮询回执、
            # 超时结算、生存紧急中断、目标队列出队。
            # 独立于自主模式：用户指令产生的动作也要推进。
            # 收尾修复 2026-09-22：autonomy.tick 在承诺期内已自行 tick 过
            # ActionManager（reason=action_progress），本拍不再补第二下
            # ——否则技能每拍推进两步，动作节奏翻倍。
            _am_ticked_by_autonomy = (isinstance(_auto_out, dict)
                                      and _auto_out.get("reason") == "action_progress")
            if not _am_ticked_by_autonomy:
                try:
                    self.action_manager.tick()
                except Exception as _ame:
                    logger.debug(f"[CC] Action 推进跳过: {_ame}")

    # ── 认知脉冲：图谱评估，零 LLM ────────────────────────

    # ── 认知脉冲：观察激活场正在形成什么（不是"找话跟用户说"）────
    # activation field → coherent focus → candidate intention(kind)
    # → competition（同类合并/强化，满额抑制）→ formation / nothing。
    # "什么都不产生"是合法结果：焦点弱、无明确 kind、同类满员都属正常。

    def _field_signature(self):
        try:
            topk, _ = self.engine.get_topk(k=8)
        except Exception:
            # L1-DGR-05:失败返回 None(而非 []),避免与"空场"混淆——
            # 空列表会被 _sig_change 解读成"全场消失"的重大变化,触发脉冲
            # 并给意图集体降一口衰减,全程零日志。
            return None
        return [(n.id, round(float(n.activation or 0), 1)) for n in topk]

    def _pulse_gate(self):
        gc = self._loop_cfg.get("pulse_gate") or {}
        now = time.time()
        sig = self._field_signature()
        if sig is None:
            # L1-DGR-05:探测失败本拍跳过,不采样也不触发脉冲
            import logging
            logging.getLogger(__name__).debug(
                "[CC] 场签名探测失败，脉冲门本拍跳过")
            return
        change = self._sig_change(self._field_sig_prev, sig)
        overdue = now - self._last_pulse_ts >= float(gc.get("max_interval_s", 25))
        if change < float(gc.get("min_field_change", 0.8)) and not overdue:
            return                     # 场没动，没必要采样
        self._field_sig_prev = sig
        self._last_pulse_ts = now
        self._last_field_change = change
        # ── 观测：脉冲周期（internal_state 账本外的短周期，x_ 前缀）──
        import fas_log
        _cc_cyc = fas_log.ephemeral_cycle()
        fas_log.set_cycle(_cc_cyc)
        fas_log.get_logger(fas_log.COGNITION).info(
            "cycle_start", "认知脉冲开始", trigger="cc_pulse",
            tick=self._tick, field_change=round(change, 3),
            overdue=overdue)
        _t0 = time.time()
        try:
            self._pulse({"field_change": min(1.0, change / 5.0)})
        finally:
            fas_log.get_logger(fas_log.COGNITION).info(
                "cycle_end", "认知脉冲结束", kind="cc_pulse", tick=self._tick,
                duration_s=round(time.time() - _t0, 3))
            fas_log.set_cycle(None)

    @staticmethod
    def _sig_change(prev, now_sig):
        if not prev:
            return 5.0
        p = dict(prev)
        n = dict(now_sig)
        ids = set(p) | set(n)
        return sum(abs(n.get(i, 0.0) - p.get(i, 0.0)) for i in ids)

    def _cognitive_snapshot(self):
        """Drive/网络/张力信号（供意图 kind 亲和度用；缺位按 0）。"""
        snap = {"drive": {}, "network": {}, "tension": {}}
        de = self.drive_evaluator
        if de is None:
            return snap
        try:
            f = de.field
            snap["drive"] = f.drives.levels()
            snap["network"] = f.networks.levels()
            snap["tension"] = f.tensions.levels()
        except Exception:
            pass
        return snap

    def _world_signals(self):
        """图上世界信号（focus 的 kind 亲和度输入，读既有状态节点）。"""
        out = {"unknown_present": 0.0, "world_hostile": 0.0,
               "world_resource": 0.0, "goal_present": 0.0, "salience": 0.0}
        with self.kg._lock:
            for nid, n in self.kg.nodes.items():
                ea = n.extra_attrs or {}
                act = float(n.activation or 0.0)
                if act < 0.1:
                    continue
                if str(nid).startswith(("UnknownEntity_", "UnknownBlock_",
                                         "UnknownPlayer_")):
                    out["unknown_present"] = max(out["unknown_present"],
                                                 min(1.0, act / 3.0))
                if ea.get("type") in ("goal", "reply_goal"):
                    out["goal_present"] = max(out["goal_present"],
                                              min(1.0, act / 3.0))
            hub = self.kg.get_node("附近的生物")
            if hub is not None and (hub.extra_attrs or {}).get("hostile"):
                out["world_hostile"] = 1.0
            blocks = self.kg.get_node("附近的方块")
            if blocks is not None and str(
                    (blocks.extra_attrs or {}).get("value") or "") \
                    not in ("", "无"):
                out["world_resource"] = 0.6
            ui = self.kg.get_node("未知信息")
            if ui is not None:
                out["salience"] = min(1.0, float(ui.activation or 0.0) / 3.0)
        return out

    def _pulse(self, extra_signals: dict = None):
        self._pulse_seq += 1         # B5：本拍号（形成与衰减共用，出生拍豁免判据）
        # R2 P8（D-3）：`retrieval.topk_scale` 的真消费者 —— 这次脉冲从认知场里
        # 取多宽的素材面。DMN 高→读得更宽（发散时翻更多角落），CEN 高时该参数
        # 不降（它没有 CEN 行），但 negative_experience 抬升也会放宽（反刍时更容易
        # 捞进旧账），这就是"同一份场，不同状态看见不同东西"。
        width = max(3, int(round(15.0 * self._mod_th("retrieval.topk_scale", 1.0))))
        topk, _ = self.engine.get_topk(k=width)
        with self.kg._lock:
            INFRA = {nid for nid, n in self.kg.nodes.items()
                     if n.label in ENGINE_PART_LABELS}
        basis_pool = [n for n in topk
                      if n.id not in INFRA and n.activation > 0.15
                      # 控制量与状态镜像可参与激活与排序，但不得成为
                      # 念头的内容来源（2026-10-19 表达边界：DMNetwork
                      # "神游联想的状态"曾以〔概念〕身份被叙述化进 prompt）
                      and not is_modulator_node(n)
                      and not is_state_mirror(n)
                      # 本体/标签/时间桶/性格不配当"内容"进 basis
                      # （计算资格不受影响，2026-10-20 C1/C2）
                      and not is_content_scaffold(n)
                      and not n.id.startswith(("坐标(", "CI_", "思考_", "反思_",
                                               "回答记录_", "搜索记录_",
                                               "文件操作记录_"))]
        # 身份枢纽过滤（2026-10-25 实锤修复）：'用户'（度数 656）永远发亮，
        # 独占 topk 且毫无内容量——10 小时 452 个 basis=['用户'] 的空探索
        # 意图全由它而生。但只滤"纯身份 basis"，混合池保留身份+真概念
        # （'用户'常与真事件共激活，全部剔除会掐掉话源——15:27 实锤：
        # 纯剔除后 basis_pool 长期为空，她整晚零意图）。规则：basis 里
        # 除身份外必须有至少一个真概念，否则该拍不形成（decay 照常）。
        # 身份枢纽集合见模块级 _IDENTITY_HUBS（第 32 行），过滤在 _form_intention
        # 出口处执行（见 `all(b in _IDENTITY_HUBS for b in basis)`）。
        # 2026-11-04 删：此处曾有一份同内容的局部 _IDENTITY，全程未被读取
        # ——重构后遗留的死变量，只会让读者误以为本方法内也做了过滤。
        # 结构脚手架（2026-10-25 深夜实锤：时点锚 label=infrastructure，
        # 扩散点亮后不衰减（引擎对 infrastructure 跳过衰减），0.68×15+
        # 个占满 topk 中后段，把 0.3 的情景内容全部挤出 width 窗——
        # basis_pool 剩一个'进入Minecraft世界'。按 label 过滤结构件。
        basis_pool = [n for n in basis_pool
                      if getattr(n, "label", "") not in ENGINE_PART_LABELS]
        if not basis_pool:
            self._decay_intentions()
            return

        # ── focus 质量（"认知场里正在形成什么"，先于任何表达考虑）──
        ids = [n.id for n in basis_pool]
        idset = set(ids)
        internal_edges = 0
        with self.kg._lock:
            for nid in ids:
                for e in self.kg.get_out_edges(nid):
                    if e.dst in idset:
                        internal_edges += 1
        max_pairs = max(1, len(ids) * (len(ids) - 1) / 2.0)
        coherence = min(1.0, internal_edges / (max_pairs * 0.4))
        prev_focus = set(self._last_focus_sig)
        overlap = len(idset & prev_focus) / max(len(idset | prev_focus), 1)
        continuity = min(1.0, overlap * 2.0)
        novelty = 1.0 - continuity
        top_act = max(n.activation for n in basis_pool)
        concentration = min(top_act / 3.0, 1.0)
        # ── SN 统一显著性（2026-10-15）：focus 变化喂进显著性网络；
        # 外部事件显著（bottom_up 强）时经合法接口点亮执行网络 CENetwork
        # ——不写激活字段、不另造控制流，mark_active 是"本拍参与更新"的
        # 既有信号，涨多少仍由扩散自己决定。sn 关闭=整段跳过，行为回旧。──
        try:
            from cognitive_field import salience_network as _sn_get
            _sn = _sn_get(self.config if isinstance(self.config, dict)
                          else None)
            if _sn.enabled:
                _prev = float(getattr(self, "_sn_last_act", 0.0) or 0.0)
                _delta = abs(float(top_act) - _prev) / 3.0
                self._sn_last_act = float(top_act)
                _sn.event_salience(
                    "field_shift", delta=_delta, novelty=float(novelty),
                    feasible=True, source="field")
                if _sn.last.get("score", 0.0) >= 0.45 \
                        and self.kg.get_node("CENetwork") is not None:
                    self.engine.mark_active("CENetwork")
        except Exception as _sn_err:              # noqa: BLE001
            logger.debug("[SN] focus 注入异常（忽略）: %r", _sn_err)
        with self.kg._lock:
            drive_support = 0.0
            for n in basis_pool:
                ea = getattr(n, "extra_attrs", None) or {}
                if ea.get("type") in ("drive", "emotion", "cognitive_network"):
                    drive_support = max(drive_support, min(1.0,
                                      float(n.activation or 0.0) / 3.0))
        sig = self._cognitive_snapshot()
        with self.kg._lock:
            user_edges = {e.dst: float(e.weight or 0)
                          for e in self.kg.get_out_edges("用户")}
            emotion_ids = {nid for nid, n in self.kg.nodes.items()
                           if (n.extra_attrs or {}).get("type") == "emotion"
                           and float(n.activation or 0) > 0.1}
        # 2026-10-17（"为啥不找我"取证）：「用户」本人就在焦点里，本身就是
        # 最强的用户相关性证据——旧判据只数"用户出边命中的焦点节点"，他人在
        # 脑子里却不计分。
        _ids = {n.id for n in basis_pool}
        user_relevant = sum(1 for n in basis_pool
                            if user_edges.get(n.id, 0) > 0.2)
        user_relevant += 1 if "用户" in _ids else 0
        emotion_present = 1.0 if any(n.id in emotion_ids for n in basis_pool) else 0.0
        social_relevance = min(1.0, (0.5 if emotion_present else 0.0)
                               + 0.15 * min(user_relevant, 3))
        affordance_w = (self._loop_cfg.get("focus") or {}).get("weights") or {}
        # 社交驱力直读项（2026-10-26 "她该主动找我"）：驱力节点被
        # is_modulator 合法滤出 basis_pool → drive_support 在深夜独处时
        # 恒 0，focus_score 掉到 0.13 → "想找你"的念头永远形不成。
        # 想念本身就该是焦点：直读 drive.social 水位作为第 6 分量。
        _sd_level = 0.0
        try:
            if self.drive_evaluator is not None:
                _sd_level = next((float(d.get("activation", 0))
                                  for d in self.drive_evaluator.get_all_drives()
                                  if d.get("drive") == "social"), 0.0)
        except Exception:
            pass
        focus_score = (
            float(affordance_w.get("concentration", 0.60)) * concentration
            + float(affordance_w.get("coherence", 0.15)) * coherence
            + float(affordance_w.get("continuity", 0.08)) * continuity
            + float(affordance_w.get("novelty", 0.10)) * novelty
            + float(affordance_w.get("drive_support", 0.07)) * drive_support
            + 0.30 * _sd_level)
        focus_explain = {
            "concentration": round(concentration, 2), "coherence": round(coherence, 2),
            "continuity": round(continuity, 2), "novelty": round(novelty, 2),
            "drive_support": round(drive_support, 2), "social_drive": round(_sd_level, 2),
            "focus_score": round(focus_score, 3),
            # 社交三读数入账（2026-10-17 表达去门控）：分享价值是**内容
            # 属性**，随念头定格——事后图谱焦点会漂走，评估时必须拿得到
            # "形成那一刻它与用户/社交有没有关系"。additive 字段，旧消费
            # 方按 key 取值不受影响。
            "user_relevance": round(min(1.0, user_relevant / 3.0), 3),
            "social_relevance": round(social_relevance, 3),
            "emotion_present": emotion_present,
            "top_activation": round(top_act, 3)}

        # ── focus → 候选意图 kinds（affinity 数据表；kind 开放可扩展）──
        # 分享冲动的新信号（2026-10-15 用户指正："不能只聊有关我的"）：
        # 焦点里若有她**刚经历的事**（活动体验节点——逛到的、学到的、
        # 做成的），其显著度直接构成"想说点什么"——人搭话常因"我碰上了
        # 个东西"而非"这事关于你"。经历与用户的相关度仍是独立因子。
        recent_experience = 0.0
        for n in basis_pool:
            ea_n = getattr(n, "extra_attrs", None) or {}
            if str(ea_n.get("type") or "") == "activity_experience":
                recent_experience = max(recent_experience, min(
                    1.0, float(n.activation or 0.0)))
        signals = {
            "concentration": concentration, "coherence": coherence,
            "novelty": novelty, "salience": 0.0,
            "social_relevance": social_relevance,
            "user_relevance": min(1.0, user_relevant / 3.0),
            "recent_experience": recent_experience,
            "emotion_present": emotion_present,
            "unknown_present": 0.0, "world_hostile": 0.0,
            "world_resource": 0.0, "goal_present": 0.0,
            "field_change": float((extra_signals or {}).get("field_change", 0.0)),
        }
        try:
            signals.update(self._world_signals())
        except Exception:
            pass
        for d, lv in sig["drive"].items():
            signals["drive." + d] = lv
        for k, lv in sig["network"].items():
            signals["network." + k] = lv
        for t, lv in sig["tension"].items():
            signals["tension." + t] = lv
        kinds_aff = {}
        for kind, spec in (self._loop_cfg.get("intention_kinds") or {}).items():
            a = 0.0
            for key, w in (spec.get("signals") or {}).items():
                a += float(w) * float(signals.get(key, 0.0) or 0.0)
            kinds_aff[kind] = round(a, 3)
        # 采样观测（2026-10-17，"为啥不找我"取证）：此前只记胜者，输家分数
        # 全黑盒——她不来找你怎么都说不清是哪个信号被压。~6 分钟一条。
        if self._pulse_seq % 36 == 0 and kinds_aff:
            _rank = sorted(kinds_aff.items(), key=lambda kv: -kv[1])
            logger.info("[CC] 种类亲和度：%s",
                        " ".join("%s=%.2f" % kv for kv in _rank))

        self._last_focus_sig = ids
        # R2 P11（审计 D-10）：焦点底子换掉大半 = 一次"新经历"，进反思压力池。
        # 金额一直在 config 的 `pressure.sources.novel_experience`（0.05）里，缺的
        # 从来不是数值而是这个 emit 点 ⇒ 那个来源此前等于不存在。判据复用**已经算好**
        # 的 `novelty = 1 − 连续性`（本拍焦点集合与上一拍的 Jaccard），不另起一套
        # 新颖度算法——两处各算一个"新"才是真正的平行状态。
        if novelty >= float((self._loop_cfg.get("pressure") or {})
                            .get("novel_min_novelty", 0.5)):
            self.note_pressure("novel_experience")
        self._merge_or_form(basis_pool, focus_score, focus_explain,
                            kinds_aff, signals)
        self._decay_intentions()
        self._prune_history()
        self.tick_express_check()

    # ── CI 形成与竞争 ─────────────────────────────────────

    # ── 意图形成与竞争（kind 感知：communication/action/exploration/…开放表）──

    def _mod_th(self, key: str, fallback: float) -> float:
        """调制层读点（阈值不是静态 magic number）。"""
        de = self.drive_evaluator
        if de is None:
            return float(fallback)
        try:
            v = de.modulation().get(key)
            return float(v) if v is not None else float(fallback)
        except Exception:
            return float(fallback)

    def _merge_basis_deterministic(self, old: set, new: set) -> list:
        """同簇强化时 basis 的确定性证据保留（替代 list(set)[:6] 的随机挤出）。

        排序键（全部确定性，与 set 迭代顺序无关）：
          ① 证据类：episodic/emotion 节点优先——它们是表达 rich 闸的合法证据，
            不得仅因合并顺序丢失（2026-10-10 审计：「用户近况」被无序截断挤出，
            意图此后每拍都死在 rich 闸，成为不可见缺陷）；
          ② 新焦点成员优先于旧成员（recency：当前脉冲的相关性）；
          ③ id 字典序兜底（完全确定、可复现）。
        容量 BASIS_KEEP 不变——超出容量按上述规则淘汰冗余/低类证据，
        不扩上限、不伪造证据类。"""
        with self.kg._lock:
            def rank(n):
                bn = self.kg.nodes.get(n)
                if bn is None:
                    return 2          # 悬空引用最先淘汰
                if (bn.graph_space == "episodic"
                        or (bn.extra_attrs or {}).get("type") == "emotion"):
                    return 0          # rich 闸合法证据
                return 1
            return sorted(
                set(old) | set(new),
                key=lambda n: (rank(n), 0 if n in new else 1, n))[:BASIS_KEEP]

    def _cluster_filter_ids(self, anchor: str, cand_ids, hops: int = 2):
        """簇纯度过滤（2026-10-30"强行桥接两件事"根修）：共激活≠相关。
        以锚（当前最强种子）为圆心，只保留 ≤hops 跳可达的节点——遍历语义
        与扩散同款：前向出边 + 双向关系的入边。念头的 basis 因此天生单主题，
        生成层"讲一个联想"就没有可缝的两个主题。判不了（图异常）→ 原样
        放行（宁漏拦不误杀）。"""
        try:
            import graph_schema as _gs
            seen = {anchor}
            frontier = [anchor]
            with self.kg._lock:
                for _ in range(max(1, hops)):
                    nxt = []
                    for nid in frontier:
                        for e in self.kg.get_out_edges(nid):
                            if e.dst not in seen:
                                seen.add(e.dst)
                                nxt.append(e.dst)
                        for e in self.kg.get_in_edges(nid):
                            if e.src in seen:
                                continue
                            if _gs.direction_for(
                                    e.relation,
                                    getattr(e, "relation_category", None)
                            ) == "bidirectional":
                                seen.add(e.src)
                                nxt.append(e.src)
                    frontier = nxt
            out = [i for i in cand_ids if i in seen]
            return out if out else [anchor]
        except Exception:                              # noqa: BLE001
            return list(cand_ids)

    def _merge_or_form(self, basis_nodes, focus_score, focus_explain,
                       kinds_aff, signals):
        # 簇纯度（2026-10-30）：basis 只保留与最强种子 ≤2 跳可达的节点。
        # 此前直接取最热前 N 个——browse 热点与旧反思簇同拍热就混进同一个
        # 念头，生成层被迫把两件事"讲一个联想"缝起来（实测：路由器地址×
        # 杀戮尖塔、保护性暂停×端口转发）。
        try:
            _top = max(basis_nodes,
                       key=lambda n: float(getattr(n, "activation", 0) or 0))
            _top_id = _top.id
            _ids = [n.id for n in basis_nodes[:BASIS_KEEP]]
            _ids = self._cluster_filter_ids(_top.id, _ids)
            basis_nodes = [n for n in basis_nodes if n.id in set(_ids)]
        except Exception:                              # noqa: BLE001
            _top_id = None
            pass
        basis = [n.id for n in basis_nodes[:BASIS_KEEP]]
        # 纯身份 basis：默认拒绝（2026-10-25：452 个 basis=['用户'] 空意图
        # 的根因）——**除非**社交驱力在场（≥0.3）："想找你说话"本身是
        # 合法念头（2026-10-26 用户裁定：她该主动找我）。此时 basis 记为
        # 用户+社交驱力支撑，表达内容由表达层从对话/记忆取材。
        if basis and all(b in _IDENTITY_HUBS for b in basis):
            _sd_ok = False
            try:
                if self.drive_evaluator is not None:
                    _sd_ok = next((float(d.get("activation", 0))
                                   for d in self.drive_evaluator.get_all_drives()
                                   if d.get("drive") == "social"), 0.0) >= 0.3
            except Exception:
                pass
            if not _sd_ok:
                return
        basis_set = set(basis)
        # 意图形成阈值：受 Drive/网络/激素连续调制。
        # 注意形成判定与 kind 判定分离——focus 够强就形成（"认知场里正在
        # 形成什么"优先）；kind 只是给它类型（没有明确方向时退为
        # attention_shift：一次注意力转向，不参与表达，自然衰减）。
        form_th = self._mod_th("cognition.form_threshold",
                               float(self.cfg["form_threshold"]))
        if focus_score < form_th or not kinds_aff:
            return     # 焦点不足：不形成（合法状态）
        # attention_shift 是兜底类型（不参与 argmax）：焦点有方向就用方向，
        # 完全没方向才算一次注意力转向
        directed = {k: v for k, v in kinds_aff.items()
                    if k != "attention_shift"}
        kind, affinity = (max(directed.items(), key=lambda kv: kv[1])
                          if directed else (None, 0.0))
        if kind is None or affinity < 0.05:
            kind = "attention_shift"
            affinity = float(kinds_aff.get("attention_shift", 0.0))

        # 同一认知焦点（basis 重叠 ≥40%）= 同一意图本体保持连续（merge 非新建）
        # ——kind 无关，焦点"方向"随场演化时 kind 跟着漂移（affinity 显著更高
        # 才换，防抖）。但"连续"不等于"每次都强化"（2026-10-16 语义修正）：
        # reinforced 只在真正发生有意义的认知重访时 +1——焦点强度创下比上次
        # 强化高 ≥eps 的新高（上涨未被消费就一直等在那里，间隔一到即结算，
        # 新信息复活旧话题不丢），且距上次强化 ≥rehearsal_gap_s。同强度重复
        # 扫描只记账（score/basis/explain），不加激活、不动 reinforced。
        for ci in self._active_intentions():
            ea = ci.extra_attrs
            old_basis = set(ea.get("basis", []))
            if old_basis & basis_set:
                overlap = len(old_basis & basis_set) / max(len(old_basis | basis_set), 1)
                if overlap >= 0.4:
                    now_ts = time.time()
                    # 老意图兼容：无基线 → 以上次记录的焦点强度为基线
                    base = float(ea.get("rehearsal_base",
                                        float(ea.get("score", 0.0))))
                    rise = focus_score - base
                    gap_anchor = float(ea.get("last_boosted_ts")
                                       or ea.get("born_ts") or now_ts)
                    meaningful = (
                        rise >= float(self.cfg["reinforce_rise_eps"])
                        and (now_ts - gap_anchor)
                        >= float(self.cfg["rehearsal_gap_s"]))
                    new_basis = self._merge_basis_deterministic(
                        old_basis, basis_set)
                    # 合并漂移约束（簇纯度同款）：外来热点不得搭车混入本念头
                    try:
                        # list 而非 set：basis 会随 extra_attrs 持久化，
                        # JSON 序列化不了 set（2026-10-30 启动实测）
                        new_basis = list(self._cluster_filter_ids(
                            _top_id or next(iter(new_basis)), new_basis))
                    except Exception:                  # noqa: BLE001
                        pass
                    kind_drift = affinity > float(ea.get("affinity", 0)) + 0.1
                    if meaningful:
                        ea["activation"] = min(
                            1.0, float(ea.get("activation", 0)) +
                            0.5 * rise + 0.06)
                        ea["reinforced"] = int(ea.get("reinforced", 0)) + 1
                        ea["rehearsal_base"] = focus_score
                        ea["last_boosted"] = now_str()
                        ea["last_boosted_ts"] = now_ts
                    ea["score"] = focus_score   # 台账：始终跟踪当前焦点强度
                    if kind_drift:
                        ea["kind"] = kind        # 焦点方向明确改变 → 意图漂移
                        ea["affinity"] = affinity
                    ea["basis"] = new_basis
                    ea["explain"] = focus_explain
                    # last_change=最后一次实质变化：强化/基线增长/方向漂移才算，
                    # 重复扫描不再把 defer 有效期无限续命（持续性≠永生）
                    if meaningful or kind_drift or len(new_basis) > len(old_basis):
                        ea["last_change_ts"] = now_ts
                    if ea.get("type") == "communication_intention":
                        self._promote_goal(ci)
                    return
        # 同类并发上限：满了 → 该型新意图竞争失败（inhibition 的图谱化）
        if len(self._active_intentions(kind)) >= \
                int(self._loop_cfg.get("max_active_per_kind", 2)):
            focus_explain["suppressed"] = f"kind_full:{kind}"
            return

        # ── P5.12 §4（P-c 根修）：近窗内已有"同 basis 且已被表达层判完"的
        # 念头 → 不再孵化新 CI。此前 veto 后的 CI 走 ST_DISCARDED 终态，
        # _active_intentions 只认 FORMING/READY，合并扫描看不见它，名额随之
        # 释放 → 同一枢纽焦点下一拍再生一个新 ID 的孪生念头（P5.10 实测：
        # basis 逐字相同，4s 一个）。这里只**拒绝新出生**，不复活旧 CI、不改
        # 扩散、不设全局限流；窗口到期后焦点若仍在，可正常形成新意图。
        _twin = self._recently_settled_twin(basis_set, kind)
        if _twin is not None:
            focus_explain["suppressed"] = f"settled_twin:{_twin}"
            logger.info("[CC] 意图形成抑制（近窗已有同 basis 已判念头 %s）",
                        _twin)
            return

        ci_id = f"CI_{int(time.time() * 1000) % 10 ** 9}"
        # 意图强度 = 焦点强度（focus 够强才形成，形成即多强）；affinity
        # 只决定"朝哪个方向"，不给强度打折——表达与否另有更高门槛把关
        intensity = round(min(1.0, focus_score), 4)
        is_comm = kind == "communication"
        with self.kg._lock:
            self.kg.add_node(Node(
                id=ci_id, weight=0.5, label="intention",
                graph_space="self",
                extra_attrs={
                    # 沟通类沿用旧 type（兼容测试/前端），其余为通用意图
                    "type": ("communication_intention" if is_comm else "intention"),
                    "kind": kind,
                    "affinity": affinity,
                    "status": (ST_FORMING if is_comm else ST_READY),
                    "activation": intensity,
                    "score": focus_score,
                    # 强化基线：只有再涨 eps 以上的"新高"才计一次重访（见
                    # _merge_or_form 的 reinforced 语义）
                    "rehearsal_base": focus_score,
                    "basis": basis,
                    "goal": None, "illocutionary_act": None,
                    "dialogue_act": None, "reply_goal": None,
                    "explain": focus_explain,
                    "created": now_str(),
                    # v2 决策的时间轴锚点：born=出生，last_change=最后一次
                    # 实质变化（强化也算）——defer 过期判定用，additive 字段。
                    "born_ts": time.time(),
                    "last_change_ts": time.time(),
                    # B5：出生脉冲号——同一拍里先形成（L575）后衰减（L577），
                    # 不记拍号就没法豁免"出生即被 ×decay 咬掉一口"。
                    "born_pulse": self._pulse_seq,
                }))
            if not self.kg.add_edge(Edge(src="Self", dst=ci_id, relation="意图",
                                         weight=0.5,
                                         relation_category="cognitive_relation")):
                # PIN-11 留痕: hub 边(Self→CI)依赖 Self 节点存在;
                # 若缺失(异常图态)静默丢边会让意图脱离纽带,留 warning。
                logger.warning(f"[CC] 意图 hub 边失败: Self -> {ci_id} 意图 "
                               f"(Self 节点可能不在图内)")
            for b in basis:
                if self.kg.get_node(b):
                    self.kg.add_edge(Edge(src=ci_id, dst=b, relation="基于",
                                          weight=0.5,
                                          relation_category="cognitive_relation"))
            self._evo.note_node_added(ci_id, label="intention", weight=0.5)
        logger.info(f"[CC] 意图形成: {ci_id} kind={kind} "
                    f"intensity={intensity:.2f} affinity={affinity:.2f} "
                    f"basis={basis[:3]}…")

    def _promote_goal(self, ci):
        """goal 推导（图谱规则，非 LLM）：basis 构成决定表达家族。

        规范八（CI 二次原子化）：goal/target 用边连接到独立节点表达，
        不塞 JSON blob——goal 连到封闭词表的目标节点，target 连 用户。
        """
        ea = ci.extra_attrs
        if ea.get("illocutionary_act"):
            return  # 已定型
        basis = ea.get("basis", [])
        with self.kg._lock:
            is_emotion = any(
                (self.kg.nodes.get(b) and
                 (self.kg.nodes[b].extra_attrs or {}).get("type") == "emotion")
                for b in basis)
            is_event = any(
                self.kg.nodes.get(b) and self.kg.nodes[b].graph_space == "episodic"
                for b in basis)
        if is_emotion:
            fam = ("expressive", "emotion_expression", "empathize", "共情回应")
        elif ("未知信息" in basis or "好奇" in basis
              or "CuriosityDrive" in basis):
            fam = ("directive", "question", "information_seeking", "追问未知")
        elif is_event:
            fam = ("assertive", "sharing", "follow_up", "延续话题")
        else:
            fam = ("assertive", "information_statement", "share_related_knowledge", "分享知识")
        ea.update(illocutionary_act=fam[0], dialogue_act=fam[1], reply_goal=fam[2])
        # 原子化表达：意图目标/指向对象 用边连接（目标词表 4 节点，cognitive 空间）
        with self.kg._lock:
            goal_id = f"目标:{fam[3]}"
            if goal_id not in self.kg.nodes:
                self.kg.add_node(Node(
                    id=goal_id, weight=0.5, label="declarative-semantic",
                    graph_space="cognitive",
                    extra_attrs={"type": "reply_goal", "key": fam[2]}))
            if not self.kg.get_edge(ci.id, goal_id, "目标"):
                self.kg.add_edge(Edge(src=ci.id, dst=goal_id, relation="目标",
                                      weight=0.6, relation_category="cognitive_relation"))
            if self.kg.get_node("用户") and not self.kg.get_edge(ci.id, "用户", "指向"):
                self.kg.add_edge(Edge(src=ci.id, dst="用户", relation="指向",
                                      weight=0.5, relation_category="social_relation"))
        ea["status"] = ST_READY
        ea["last_change_ts"] = time.time()

    _INTENTION_TYPES = ("communication_intention", "intention")

    def _active_intentions(self, kind: str = None) -> list:
        with self.kg._lock:
            return [n for n in self.kg.nodes.values()
                    if (n.extra_attrs or {}).get("type") in self._INTENTION_TYPES
                    and (kind is None
                         or n.extra_attrs.get("kind") == kind)
                    and n.extra_attrs.get("status") in (ST_FORMING, ST_READY)]

    def _recently_settled_twin(self, basis_set, kind: str = None):
        """P5.12 §4：找出近窗内**已被表达层判完**（弃权废弃 / 已表达）且
        basis 基本同一（Jaccard ≥ _twin_overlap）的意图节点 id，用于阻止同
        一认知焦点反复孵化新 CI。commitment（欠账交付）永不被孪生闸拦——
        账本驱动的重表达是义务，不因"上次没说完"而免单。

        只读判定，不改任何节点状态；窗口=settled_twin_window_s（默认 600s，
        与 P-b 材料去重窗同量级），到期后焦点若仍在可正常形成新意图。"""
        if str(kind or "") == "commitment":
            return None
        try:
            cfg = self.config or {}
            win = float(cfg.get("settled_twin_window_s", 600))
            eps = float(cfg.get("settled_twin_overlap", 0.6))
            now_ts = time.time()
            with self.kg._lock:
                for n in self.kg.nodes.values():
                    ea = n.extra_attrs or {}
                    if ea.get("type") not in self._INTENTION_TYPES:
                        continue
                    if ea.get("status") not in (ST_DISCARDED, ST_EXPRESSED):
                        continue
                    if str(ea.get("kind") or "") == "commitment":
                        continue          # 旧欠账不当孪生闸锚点
                    _lc = float(ea.get("last_change_ts") or 0.0)
                    if not _lc or (now_ts - _lc) > win:
                        continue
                    old = set(str(x) for x in (ea.get("basis") or []))
                    if not old or not basis_set:
                        continue
                    if (len(old & basis_set)
                            / max(len(old | basis_set), 1)) >= eps:
                        return str(n.id)
        except Exception:                             # noqa: BLE001
            return None
        return None

    def _active_cis(self):
        with self.kg._lock:
            return [n for n in self.kg.nodes.values()
                    if (n.extra_attrs or {}).get("type") == "communication_intention"
                    and n.extra_attrs.get("status") in (ST_FORMING, ST_READY)]

    def _share_eligible(self, n) -> bool:
        """表达候选资格 = **多路径取值**，不是单一信号一票否决
        （2026-10-18 修正：旧版把"具体证据"和"社交≥0.25"捆成 AND 硬门槛，
        把不带用户色彩的有趣发现、暂缺实据但相关的念头、可标注分享的
        新假设全挡在门外——那是另一种标签垄断）。

        任何一条成立即进入评估（评不评得过另说）：
          a) 有具体可讲的内容：basis 含经历/情绪/未知（值得分享的发现、
             过程、进展——哪怕与用户无直接关系，知识本身可分享）；
          b) 社交语境在场：user_relevance / social_relevance /
             emotion_present 任一过线（与用户有关、或带着想靠近的情绪，
             即使事实细节还薄）；
          c) 明确的新联想：basis 含未验证假设——作为"标注不确定的想法"
             分享是合法形态（v2 询问/陈述证据闸负责守住不冒充事实）。
        空泛（无内容、无社交、无假设）的念头三条路都不沾 → 不进评估；
        顶着 communication 标签的空话同样被 v2 证据闸拒（不双重扣：
        这里 OR 判"有无任一路价值"，v2 判"这次说不说"，职责不同）。"""
        ea = n.extra_attrs or {}
        ev = self._basis_evidence(ea.get("basis") or [])
        if ev["episodic"] or ev["emotion"] or ev["unknown"]:
            return True
        ex = ea.get("explain") or {}
        social = max(float(ex.get("user_relevance") or 0.0),
                     float(ex.get("social_relevance") or 0.0),
                     0.5 * float(ex.get("emotion_present") or 0.0))
        if social >= 0.25:
            return True
        with self.kg._lock:
            for b in (ea.get("basis") or []):
                nd = self.kg.nodes.get(str(b))
                if nd is not None and str(
                        (nd.extra_attrs or {}).get("type") or "") == "hypothesis":
                    return True
        return False

    def _expression_candidates(self):
        """v2 的候选池：沟通类照旧全量进评估（时机由四闸定，空泛内容由
        资格判定挡）；非沟通类念头**若内容合格也获得评估机会**——标签不再
        垄断表达资格。非沟通候选在进入前补齐表达家族（复用 _promote_goal
        的图谱规则：basis 构成决定陈述/询问/共情，幂等，非新机制）。"""
        cis = self._active_cis()
        seen = {n.id for n in cis}
        with self.kg._lock:
            extra = [n for n in self.kg.nodes.values()
                     if (n.extra_attrs or {}).get("type") == "intention"
                     and (n.extra_attrs or {}).get("status") == ST_READY
                     and n.id not in seen]
        for n in extra:
            if not self._share_eligible(n):
                continue
            try:
                if not (n.extra_attrs or {}).get("illocutionary_act"):
                    self._promote_goal(n)      # 定表达家族（纯图谱规则）
                cis.append(n)
            except Exception:                  # noqa: BLE001
                logger.debug("[CC] 候选家族推导失败: %s", n.id,
                             exc_info=True)
        return cis

    def _decay_intentions(self):
        """意图衰减/晋升/丢弃。ready 未达表达阈值 = WAIT（自然滞留）。
        衰减出局 → 反思压力（说过/想做而没做到的念头会攒疑问）。"""
        with self.kg._lock:
            for n in list(self.kg.nodes.values()):
                ea = n.extra_attrs or {}
                if ea.get("type") not in self._INTENTION_TYPES:
                    continue
                st = ea.get("status")
                if st in (ST_EXPRESSED, ST_DISCARDED):
                    continue
                # v2：DEFER 过期出口——距最后一次实质变化（强化会刷新时钟）
                # 超过 expression_defer_max_s 仍未表达 → DISCARD(stale)。
                # 暂缓不再是无限期滞留：相关性消失由衰减管，长尾由这里管。
                if bool(self.config.get("expression_decision_v2", False)):
                    _last = float(ea.get("last_change_ts") or ea.get("born_ts") or 0.0)
                    _maxw = float(self.config.get("expression_defer_max_s", 1800))
                    # 未完结承诺不走 DEFER 过期出口（P3 红线同源：生命周期
                    # 由承诺门/交付回执驱动，不由意图时间轴驱动）
                    _cm_live = (ea.get("kind") == "commitment"
                                and ea.get("cstate") in ("open", "working",
                                                         "ready"))
                    if _cm_live:
                        _maxw = float("inf")
                    if _last and time.time() - _last > _maxw:
                        ea["status"] = ST_DISCARDED
                        ea["discarded_at"] = now_str()
                        ea["discard_reason"] = "stale_defer"
                        self._evo.note_node_updated(n.id, {"status": ST_DISCARDED})
                        logger.info(f"[CC] 意图丢弃: {n.id} kind={ea.get('kind')} "
                                    f"(DEFER 超过最大等待时长，过期)")
                        continue
                # B5/§5 出生拍豁免：沟通类在形成拍的同一脉冲里就会被 ×
                # decay_per_pulse 咬掉（0.79/0.77/0.60 出生即濒死的根因）。
                # 只豁免"不吃这一口衰减"——晋升/淘汰照常评估；EXPRESSED
                # 是终态，双表达仍不可能。
                born_exempt = (ea.get("type") == "communication_intention"
                               and ea.get("born_pulse") == self._pulse_seq)
                if not born_exempt:
                    # 反刍固化（2026-10-16）：反复被重新拿起焦点的念头衰减更慢。
                    # 此前半衰期 ~12 拍（约 3 分钟）与表达时序错配——实锤案例：
                    # intensity 0.80 的念头 14 分钟凉到 act 0.12（reinforced=12
                    # 仍救不回），评估窗口每拍都在但分数永远过不了线。被强化
                    # 越多次的念头该越长寿（每次重温和巩固），从没再想到的照常
                    # 消散——不新增阈值，只把衰减率向 1 方向按次数收敛。
                    r_n = int(ea.get("reinforced", 0) or 0)
                    damp = 1.0 - min(0.6, 0.05 * r_n)
                    eff_decay = 1.0 - (1.0 - float(
                        self.cfg["decay_per_pulse"])) * damp
                    ea["activation"] = round(
                        float(ea.get("activation", 0)) * eff_decay, 4)
                    # 想念充能（2026-10-26 用户裁定："她该主动找我，而不是我
                    # 喂她才有动力"）：communication 意图随 drive.social 水位
                    # 回充——你不在越久社交驱力越高（social_absence 张力），
                    # 想找你的念头持续续火而非出生即峰值衰减。实锤：affinity
                    # 1.12（很想）的念头 3 拍内 0.55→0.19，评估分永远够不着
                    # 0.60 线。充能=驱力水位×0.10/拍（封顶 1.0；0.06 实测仅悬停在门槛下——想念最终要变成话），只对
                    # communication 类——探索念头不吃这口（好奇心有自己的
                    # 供能路径），充能后照常衰减，净效果=有想念时半衰期
                    # 拉长到几十拍，没想念时行为与从前完全一致。
                    if ea.get("kind") == "communication":
                        try:
                            _ds = 0.0
                            if self.drive_evaluator is not None:
                                _ds = next((float(d.get("activation", 0))
                                            for d in self.drive_evaluator
                                            .get_all_drives()
                                            if d.get("drive") == "social"), 0.0)
                            if _ds > 0.05:
                                ea["activation"] = round(min(
                                    1.0, ea["activation"]
                                    + 0.10 * _ds), 4)
                        except Exception:
                            pass
                if ea["activation"] >= self.cfg["form_threshold"] \
                        and st == ST_FORMING:
                    self._promote_goal(n)
                if ea["activation"] < self.cfg["discard_below"]:
                    if ea.get("kind") == "commitment" and ea.get(
                            "cstate") in ("open", "working", "ready"):
                        # 未完结承诺不激活衰减出局（P3 红线，与
                        # _prune_history 排除同源）：账本保留，等承诺门
                        # 重点亮/交付回执驱动，不在此终态化
                        continue
                    ea["status"] = ST_DISCARDED
                    ea["discarded_at"] = now_str()
                    self._evo.note_node_updated(n.id, {"status": ST_DISCARDED})
                    logger.info(f"[CC] 意图丢弃: {n.id} kind={ea.get('kind')} "
                                f"(激活衰减出局)")
            dead = [n for n in self.kg.nodes.values()
                    if (n.extra_attrs or {}).get("status") == ST_DISCARDED
                    and (n.extra_attrs or {}).get("discarded_at")
                    and not (n.extra_attrs or {}).get("pressure_counted")]
            for n in dead:
                n.extra_attrs["pressure_counted"] = True
        if dead:
            for _ in dead:
                self.note_pressure("intention_lost")

    def _prune_history(self):
        with self.kg._lock:
            # 未完结承诺不参与 CI 剪枝（2026-10-31 E2E 实锤：open 的
            # commitment 被"按 created 淘汰旧 CI"误删——任务书红线
            # "不能因为激活衰减或时间经过而丢失未完成承诺"）
            cis = [n for n in self.kg.nodes.values()
                   if (n.extra_attrs or {}).get("type") in self._INTENTION_TYPES
                   and (n.extra_attrs or {}).get("kind") != "commitment"]
            if len(cis) <= MAX_CI_NODES:
                return
            cis.sort(key=lambda n: n.extra_attrs.get("created", ""))
            for n in cis[:len(cis) - MAX_CI_NODES]:
                cid = n.id
                self.kg.edges = [e for e in self.kg.edges
                                 if e.src != cid and e.dst != cid]
                del self.kg.nodes[cid]

    # ── 表达决策（图谱+抑制分，非 LLM）────────────────────

    def note_user_input(self, now: float = None):
        """记录一次"用户说话"的时刻（对话热度真源）。热对话中主动静默用。"""
        self._last_user_ts = now if now is not None else time.time()

    def _evaluate_expression(self):
        best, best_val = None, 0.0
        now = time.time()
        # 热对话静默（2026-10-29"对话太破碎"实修，一处覆盖 v1/v2 两路）：
        # 用户刚发过言、这段一来一回还热着时，主动表达整段不评估——主动的
        # 职责是"你沉默时破冰"，不是正聊着还每隔约 60s 插一段"我刚在想
        # 你那句X…"的独白（既抢被动的话、又每段另起话头＝你看到的"碎"）。
        # 静默够久（默认 2min）才恢复主动。设 proactive_hot_gap_s=0 可关闭。
        _hot = float(self.cfg.get("proactive_hot_gap_s", 120))
        if _hot > 0 and self._last_user_ts and (now - self._last_user_ts) < _hot:
            return None, 0.0
        cooldown_ok = now - self._last_express_ts >= self.cfg["inhibition_cooldown_s"]
        hour_expr = [t for t in self._express_count_hour if now - t < 3600]
        # 表达抑制调制化（2026-09-21）：300s 冷却/每小时上限等"固定社交
        # 规则"拆除——融合成一个连续的 recent_expression 通道（小时密度 +
        # 刚说完的指数衰减）喂给 express_threshold 调制；只保留一个调度
        # floor（最小间隔，防抽风）。有强社交/意图支撑时，她可以连续说话。
        _decay = 0.0
        if self._last_express_ts:
            _decay = __import__("math").exp(
                -(now - self._last_express_ts) / 300.0)
        if self.drive_evaluator is not None:
            try:
                self.drive_evaluator.set_context_value(
                    "recent_expression",
                    min(1.0, len(hour_expr) / 6.0 * 0.6 + _decay * 0.6))
            except Exception:
                pass
        # ── v2 决策（flag 门控，默认关=线上行为与旧实现逐字一致）──
        if bool(self.config.get("expression_decision_v2", False)):
            return self._evaluate_expression_v2(now, cooldown_ok, len(hour_expr))
        for ci in self._active_cis():
            ea = ci.extra_attrs
            if ea.get("status") != ST_READY:
                continue
            rich = False
            with self.kg._lock:
                for b in ea.get("basis", []):
                    bn = self.kg.nodes.get(b)
                    if bn and (bn.graph_space == "episodic"
                               or (bn.extra_attrs or {}).get("type") == "emotion"):
                        rich = True
                        break
                    # 2026-10-24 放宽：高激活概念（≥1.0）也算"有内容"。
                    # 依据：Berntsen 2021 自发记忆综述——抽象/语义概念线索
                    # 足以独立触发值得表达的念头，不依赖新事件；线索超载
                    # 原理保证过滤性——路过概念激活通常 <0.5，只有真正
                    # "烧着"的联想（假设研究、DeepSeek 1.97 这类）过线。
                    # 此前 277 次/日的资格拒绝全灭她的概念型念头。
                    if bn and bn.graph_space == "semantic" \
                            and float(bn.activation or 0) >= 1.0:
                        rich = True
                        break
            if not rich:
                ea["expression_eval"] = {"suppressed": "basis lacking concrete tension"}
                self._log_express_eval(ci, {
                    "verdict": "defer", "reason": "eligibility_no_evidence",
                    "content_class": "statement",
                    "evidence": self._basis_evidence(ea.get("basis", []))}, now)
                self._defer_to_interest(ci, "deferred_no_evidence")
                continue
            expr = float(ea.get("activation", 0))
            supp = 0.0
            if not cooldown_ok:
                supp += 0.4   # 最小间隔 floor（调度防抽风，非社交规则）
            if self._last_outcome_negative:
                _nw = __import__("math").exp(
                    -(now - (self._last_outcome_ts or 0)) / 1800.0)
                supp += 0.3 * _nw   # 上次被叫停→抑制，随时间自然褪色（20:0x
                # 校准：此前无衰减，一次呵止全天噤声——132 条评估全被 +0.3 压死）
            explain = {"expression_score": round(expr, 3),
                       "suppression_score": round(supp, 3),
                       "cooldown_floor_ok": cooldown_ok}
            ea["expression_eval"] = explain
            val = expr - supp
            _bar = self._mod_th("cognition.express_threshold",
                                float(self.cfg["express_threshold"]))
            # 调制上限：情绪/情境最多把门槛抬 0.05——此前深夜可抬到 0.839
            # （高于 CI 出生分），造成"越没人陪越永远不开口"的叠加静默。
            _bar = min(_bar, float(self.cfg["express_threshold"]) + 0.05)
            _evd = self._basis_evidence(ea.get("basis", []))   # 仅日志摘要
            if val >= _bar and val > best_val:
                best, best_val = ci, val
                self._log_express_eval(ci, dict(explain, verdict="express",
                    reason="statement_bar_met", content_class="statement",
                    bar=round(float(_bar), 3), evidence=_evd), now)
            else:
                self._log_express_eval(ci, dict(explain, verdict="defer",
                    reason="below_bar", content_class="statement",
                    bar=round(float(_bar), 3), evidence=_evd), now)
                self._defer_to_interest(ci, "deferred_below_bar")
        return best, best_val

    def _defer_to_interest(self, ci, reason):
        """表达被暂缓的探索型意图不空等衰减出局（ACT-R：亚阈值念头转为
        低成本内部动作优于丢弃——内部记录动作的期望效用为正；Berntsen
        2021：未解决线索经持续启动更易自发重现）。两步，全部复用既有机制：
        ① 兴趣记号（curiosity note_interest "signal"，目标概念水位抬升）；
        ② 图谱内探索播种（engine.mark_active 把暂缓概念推进活跃前沿，
        下一拍扩散从它出发——Synapse 2026 的 activation-based traversal：
        经既有侧抑制/时间衰减过滤点亮相关记忆与共锚概念；共锚配对由
        生活拍的 _emerge_hypotheses 接手生成"待验证联想"候选假设，
        置信 0.3、hypothesis_leg 标记、无新证据不强化——推测与事实分野
        由既有假设节点语义承担）。每意图只播种一次（防重复遍历/循环）。
        不新增配置、不改衰减、不引入 LLM。"""
        try:
            ea = ci.extra_attrs
            if str(ea.get("kind") or "") != "exploration":
                return
            if ea.get("explore_seeded"):
                return
            ea["explore_seeded"] = True
            from curiosity_engine import note_interest
            seeds = []
            with self.kg._lock:
                for b in (ea.get("basis") or [])[:3]:
                    if self.kg.nodes.get(b):
                        # "signal"=又遇到（合法枚举）：念头反复浮现本身
                        # 就是兴趣信号；reason 只进日志。
                        note_interest(self.kg, b, "signal", self.config)
                        seeds.append(b)
                        break
            if seeds and getattr(self, "engine", None) is not None:
                self.engine.mark_active(seeds)
                logger.info("[CC] 暂缓意图转图谱内探索: %s (%s) 播种 %s",
                            ci.id, reason, seeds)
        except Exception:                          # noqa: BLE001
            logger.debug("[CC] 暂缓→兴趣转化失败（忽略）: %s", ci.id,
                         exc_info=True)

    # ── v2：显著性/事实置信（证据）/社交动机/表达成本 四轴分离决策 ──────

    def _basis_evidence(self, basis) -> dict:
        """basis 证据普查（决策的"事实置信"轴的可得部分）。
        语义诚实：这里只有**证据在场性**（经历过/有情绪标记/挂着未知），
        没有语义级的事实正确度——后者当前系统不存在，标记 unavailable
        由 _express 的 NO_SPEAK 哨兵兜底，不伪装成数值置信度。"""
        from graph_model import is_live_unknown_id
        out = {"episodic": False, "emotion": False, "unknown": False,
               "concept_hot": False}
        with self.kg._lock:
            for b in basis or []:
                bn = self.kg.nodes.get(b)
                if bn is None:
                    continue
                if bn.graph_space == "episodic":
                    out["episodic"] = True
                # 2026-10-24：高激活概念（≥1.0）也是"有内容"（Berntsen
                # 2021 概念线索；与 v1 资格门同一判据，两路径一致）
                if bn.graph_space == "semantic" \
                        and float(bn.activation or 0) >= 1.0:
                    out["concept_hot"] = True
                if (bn.extra_attrs or {}).get("type") == "emotion":
                    out["emotion"] = True
                try:
                    if is_live_unknown_id(self.kg, b):
                        out["unknown"] = True
                except Exception:                    # noqa: BLE001
                    pass
        return out

    def _hub_only_basis(self, basis) -> bool:
        """纯枢纽 basis 判定（P5.11 P-a，pre-LLM 纯函数闸）。
        复用 graph_expansion 既有三类定义，不新造分类体系：
        PROTECTED_IDS（用户/Self/用户关系等身份社交锚）、INTERNAL_TYPES
        （能力/时段/关系等系统内部概念）、SELF_SPACED_PREFIXES（能力_/反思_
        等自我空间前缀），外加既有 is_modulator_node/is_state_mirror。
        basis 中不存在任何"内容节点"（非上述类别）→ 纯枢纽。
        实锤依据：P5.10 审计 139/139 弃权 CI 的 basis 全为枢纽组合，
        喂料近同构（diff 仅激活小数与边子集抖动）。枢纽可正常参与扩散
        与关系解释——本闸只管"仅凭枢纽激活不进表达评估"，不删 CI、
        不清激活、不动扩散；语义概念 act≥1.0 的 2026-10-24 放宽规则
        对含内容节点的 basis 完全保留。"""
        try:
            from graph_expansion import (PROTECTED_IDS, INTERNAL_TYPES,
                                         SELF_SPACED_PREFIXES)
        except Exception:                            # noqa: BLE001
            return False                             # 判不了 → 不误伤
        with self.kg._lock:
            for b in basis or []:
                n = self.kg.nodes.get(str(b))
                if n is None:
                    continue
                if str(n.id) in PROTECTED_IDS:
                    continue
                ea = n.extra_attrs or {}
                if str(ea.get("type") or "") in INTERNAL_TYPES:
                    continue
                if str(n.id).startswith(SELF_SPACED_PREFIXES):
                    continue
                if is_modulator_node(n) or is_state_mirror(n):
                    continue
                return False                         # 找到内容节点 → 非纯枢纽
        return True

    # P5.14 S2/S2b：立场节点 id 单源取自 personality_seed（防两处清单漂移）
    try:
        from personality_seed import STANCE_SEEDS as _SS
        _STANCE_IDS = tuple(s["id"] for s in _SS)
    except Exception:                            # noqa: BLE001
        _STANCE_IDS = ()

    def _stance_readout(self, scene: str = "") -> dict:
        """人格立场读数（P5.14 S2，只读）。

        种子立场经 Self→信念边被常态扩散点亮；此处读它们的当前激活，
        换算成材料组织（表达中心/先看再说/亲近记忆/提问低压）与
        沉默先验的输入。情境条件化按定稿采用读时场景缩放。
        只读：不 touch、不写激活、不产生任何风格指令。"""
        out = {"stances": {}, "one_thing": 0.0, "center_mode": False,
               "observe_first": False, "soft_center": False,
               "remember_closeness": False, "low_pressure_inquiry": False,
               "silence_prior": 0.0, "scene": scene}
        solo = scene != "闲聊延续"      # 独处（空闲随想/偶遇小事/未知）
        with self.kg._lock:
            for sid in self._STANCE_IDS:
                n = self.kg.nodes.get(sid)
                if n is not None:
                    out["stances"][sid] = round(
                        float(n.activation or 0.0), 3)

        def _act(sid):
            return float(out["stances"].get(sid, 0.0) or 0.0)

        _one = _act("立场: 一次说一件事") * (1.0 if solo else 0.7)
        _obs = _act("立场: 对世界先看再说") * (0.8 if solo else 1.0)
        _sil = _act("立场: 陪伴不等于一直说话") * (1.0 if solo else 0.5)
        _soft = _act("立场: 情绪放在事情上说") * (1.0 if solo else 0.8)
        _rm = _act("立场: 亲近是记得来的")
        _lp = _act("立场: 问之前给退路")
        out["one_thing"] = round(min(1.0, _one), 3)
        out["center_mode"] = _one >= 0.25
        out["observe_first"] = _obs >= 0.25
        out["soft_center"] = _soft >= 0.25
        out["remember_closeness"] = _rm >= 0.25
        out["low_pressure_inquiry"] = _lp >= 0.25
        out["silence_prior"] = round(min(0.1, 0.12 * _sil), 3)
        return out

    def _stance_silence_prior(self) -> float:
        """沉默先验（"陪伴不等于一直说话"）：0~0.1 封顶的独立弱项。

        场景代理：近期（5min 内）有用户发言=用户在线（闲聊延续），
        否则视为独处。commitment/inquiry 在调用侧豁免。"""
        try:
            _online = False
            if self.chat_log is not None:
                import time as _t2
                for e in self.chat_log.recent(n=1):
                    _iso = str((e or {}).get("time") or "")
                    import datetime as _dt3
                    try:
                        _ets = _dt3.datetime.fromisoformat(_iso).timestamp()
                        _online = (_t2.time() - _ets) <= 300.0
                    except ValueError:
                        _online = False
                    break
            return self._stance_readout(
                "闲聊延续" if _online else "空闲随想")["silence_prior"]
        except Exception:                        # noqa: BLE001
            return 0.0

    def _voice_readout(self) -> list:
        """音色桥读数（P5.14，只读）：从热的先天性向节点取范例短句。

        这些节点经 Self→具有 边被常态扩散点亮；此处按激活降序取其
        exemplars（原创节奏短句，非记忆非歌词），去重封顶。语气是这些
        短句喂给语言层"那种感觉"，不是让她照抄——也不进 chat_log。"""
        _hot = []
        with self.kg._lock:
            for n in self.kg.nodes.values():
                ea = n.extra_attrs or {}
                if str(ea.get("type") or "") != "voice_predisposition":
                    continue
                _a = float(n.activation or 0.0)
                if _a >= 0.25 and ea.get("exemplars"):
                    _hot.append((_a, [str(x) for x in ea["exemplars"]]))
        _hot.sort(key=lambda x: -x[0])
        pool, seen = [], set()
        for _a, exs in _hot:
            for line in exs:
                k = "".join(line.split())
                if k and k not in seen:
                    seen.add(k)
                    pool.append(line)
        if not pool:
            return []
        # 时间轮换（分钟粒度、同分钟内稳定）：每次只喂池子的一个滑动子集，
        # 防止反复看到同一批范例→逐字照搬。
        _n = min(4, len(pool))
        _off = int(time.time() // 60) % len(pool)
        idx = [(_off + i) % len(pool) for i in range(_n)]
        return [pool[j] for j in idx]

    def _motivation_present(self, axis: str):
        """动机轴：读现有场信号（drive.curiosity / drive.social），不新增机制。
        读数不可得（无 drive_evaluator/异常）→ (True, "unavailable")：
        观测缺失不拦截决策；信号真实为零才拦截（fail-open 只针对不可知）。"""
        de = self.drive_evaluator
        if de is None:
            return True, "unavailable"
        try:
            sig = self._cognitive_snapshot()
            lvl = float((sig.get("drive") or {}).get(axis, 0.0) or 0.0)
            return lvl > 0.05, f"drive.{axis}={lvl:.2f}"
        except Exception:                            # noqa: BLE001
            return True, "unavailable"

    def note_spoken(self, now: float = None, text: str = None):
        """被动回复更新"她刚说过话"的时刻（2026-10-18 修正后语义）：
        只占用**短冷却**与上下文新鲜度——刚答完几秒内主动不插嘴（21:13:29
        回复/21:13:33 主动重复播报的实锤由此挡住）。但**不再消耗主动分享
        的小时限额**：聊得投入不等于失去主动分享能力，限额管的是主动打扰
        的频率，不是说话总量。

        丁（2026-10-28）：可选把这句被动回复也登记进语义去重环——让随后
        的主动表达不会复述她刚在被动里说过的话（21:51↔21:52 自我近重复
        从主动侧堵住）。仅登记，不改被动生成本身（不重生成、不重构回复链）。"""
        ts = now if now is not None else time.time()
        self._last_express_ts = max(float(self._last_express_ts or 0.0), ts)
        if text:
            vec = self._embed_text(text)
            if vec is not None:
                self._spoken_ring.append(
                    {"ts": float(ts), "vec": vec, "core": set(),
                     "goal": "passive"})

    def _stamp_shared(self, ci, now: float):
        """把"这些材料最近讲过了"盖在 **basis 节点本身**上（2026-10-18）：
        CI 会被剪枝、会被新 CI 替换，长生话题（假设/经历节点）才是复读
        检测真正该依赖的记忆——念头跨 CI 复活时，身份连续性由图上这些
        戳记承担，不靠时间窗猜。戳记带上当时的交流目的与原料组合，
        使"这条料按这个讲法讲过"与"这条料在别的语境用过"可区分，
        不误伤合理的延伸。"""
        ea0 = ci.extra_attrs or {}
        goal = str(ea0.get("reply_goal") or "")
        basis = [str(b) for b in (ea0.get("basis") or [])]
        with self.kg._lock:
            for b in basis:
                n = self.kg.nodes.get(b)
                if n is None:
                    continue
                ea = n.extra_attrs
                if ea is None:
                    n.extra_attrs = ea = {}
                ea["last_shared_ts"] = now
                ea["last_shared_goal"] = goal
                ea["last_shared_basis"] = basis[:8]

    def _node_born(self, n) -> float:
        """节点入图时刻（epoch）：created 是 "YYYY/MM/DD HH:MM:SS" 串。
        解析失败 → 0（视为极旧，宁可漏认不可假新）。"""
        raw = getattr(n, "created", None)
        if not raw:
            return 0.0
        try:
            import datetime as _dt
            return _dt.datetime.fromisoformat(
                str(raw).replace("/", "-").replace(" ", "T")).timestamp()
        except Exception:                         # noqa: BLE001
            return 0.0

    # ── 念头级语义去重（2026-10-28 反刍根修）─────────────────
    def _embed_text(self, text):
        """本地嵌入一句文本 → 归一向量(list float)，失败返回 None（降级=不拦，
        绝不因嵌入不可用而误杀表达）。复用现成 EmbeddingManager.provider，
        零新增 LLM/零在线裁判——嵌入只是把"换皮的同一念头"映射到邻近向量。"""
        if not text:
            return None
        emb = getattr(self, "_emb_mgr", None)
        prov = getattr(emb, "provider", None) if emb is not None else None
        if prov is None:
            return None
        try:
            v = prov.encode_single(str(text))
        except Exception:                         # noqa: BLE001
            return None
        try:
            import numpy as _np
            arr = [float(x) for x in _np.asarray(v).ravel()]
        except Exception:                         # noqa: BLE001
            return None
        if not arr:
            return None
        norm = math.sqrt(sum(x * x for x in arr)) or 1.0
        return [x / norm for x in arr]

    def _has_new_evidence(self, ci, since_ts: float) -> bool:
        """当前念头是否带"新原料"（与 duplicate_recent 同源判据的轻量版）：
        任一 basis 从未分享过、或诞生/更新晚于上次表达 → 有新证据，值得说。
        判不了（节点缺失/无戳）一律当新——宁可漏拦不误杀。"""
        ea = ci.extra_attrs or {}
        basis = [str(b) for b in (ea.get("basis") or [])]
        if not basis:
            return True
        with self.kg._lock:
            for b in basis:
                n = self.kg.nodes.get(b)
                if n is None:
                    return True                   # 查不到→当新，放行
                na = n.extra_attrs or {}
                # 浏览经历（activity_browse）不单独充当"新证据"：再搜一遍
                # 同一主题会造个 born>now 的新 browse 节点，恰好骗过反刍逃逸
                # 阀（2026-10-29 特斯拉绕过实修）。真·新东西另有概念/事件/
                # 假设节点承载，且首次发现语义不像旧话→本就进不了本判定。
                if str(na.get("kind") or "").startswith("activity_browse"):
                    continue
                if is_internal_trace(n):
                    # 她自己对旧事的再思考/新念头 ≠ 新原料（2026-10-29 反刍
                    # 实锤：每个反思节拍都造新 思考_ 节点，恰好骗过"诞生晚于
                    # 上次分享→有新料"逃逸，同一纠正连发五条）。真新料=用户的
                    # 新话语、新事件、新概念、新假设，另有节点承载，不在此列。
                    continue
                shared = float(na.get("last_shared_ts") or 0.0)
                if not shared or self._node_born(n) > shared or self._node_born(n) > since_ts:
                    return True                   # 这块料是分享之后才有的
        return False

    def _core_basis(self, basis):
        """去身份枢纽 + 去机制痕迹后的"核心概念簇"。用既有 graph 谓词通用
        过滤（非按节点名特判）：modulator/state_mirror/content_scaffold/
        internal_trace 与身份枢纽都不算内容核心。核心=她真正在反刍的那簇概念。"""
        hubs = globals().get("_IDENTITY_HUBS", frozenset())
        core = set()
        with self.kg._lock:
            for b in basis:
                s = str(b)
                if not s or s in hubs:
                    continue
                n = self.kg.nodes.get(s)
                if n is None:
                    continue                       # 悬空/已删不计（保守，不虚构重叠）
                if (is_modulator_node(n) or is_state_mirror(n)
                        or is_content_scaffold(n) or is_internal_trace(n)):
                    continue
                core.add(s)
        return core

    @staticmethod
    def _jaccard(a, b):
        if not a or not b:
            return 0.0
        return len(a & b) / max(1, len(a | b))

    def _cg_allows(self, ci, now: float) -> bool:
        """命题级三通道判据（2026-10-31 交际记账 P1）。只约束"要不要主动
        再说一遍"，不约束学习/扩散/兴趣/内部思考——交际状态管嘴不管脑子。
          news>0 → 陈述通道（仍走既有成本/冷却/表达闸）
          news=0 但有真实提醒语境（用户近窗重新锚到旧命题）→ remind 通道
          都没有 → 本拍不开口（CI 不废弃，账本还在，新证据到了自然复活）
        无文本命题的概念型 CI 与判不了的异常一律放行（fail-open：判不了
        不误杀；旧数据没有 cg 时全部是 news，行为与现状逐字一致）。"""
        try:
            import comm_state as _cs
            ea = ci.extra_attrs or {}
            # owed 通道（P3 设计的 follow_up）：ready 承诺的交付表达
            # 不走 news 判定——它欠用户一个结果，交代本身就是信息。
            # act_type 在表达后才写入，这里只看 kind+cstate。
            if str(ea.get("kind") or "") == "commitment"                     and ea.get("cstate") == "ready":
                return True
            pairs, cg_map = [], {}
            with self.kg._lock:
                for b in (ea.get("basis") or []):
                    n = self.kg.nodes.get(str(b))
                    if n is None:
                        continue
                    t = _cs.prop_text(n)
                    if not t:
                        continue
                    pid = str(b)
                    pairs.append((pid, t))
                    cg_map[pid] = (n.extra_attrs or {}).get("cg")
            if not pairs:
                return True
            news, _dup = _cs.classify(pairs, cg_map)
            if news:
                ea["act_type"] = "statement"
                return True
            ur = ""
            if self.chat_log:
                for e in reversed(list(self.chat_log.recent(n=6) or [])):
                    ui = str((e or {}).get("user_input") or "")
                    if ui and not ui.startswith("("):
                        ur = ui
                        break
            _rs = _cs.remind_context(pairs, cg_map, ur, now)
            if _rs:
                ea["act_type"] = "remind"
                ea["remind_targets"] = _rs
                return True
            return False
        except Exception:                            # noqa: BLE001
            return True

    def _commitment_gate(self, now: float = None):
        """持续承诺门最终版：认领→ready→升格→重点亮→富化(拆方法)。"""
        now = time.time() if now is None else now
        if now - float(getattr(self, "_commit_scan_ts", 0) or 0) < 30.0:
            return
        self._commit_scan_ts = now
        try:
            import comm_state as _cs
            commits = []
            with self.kg._lock:
                for n in self.kg.nodes.values():
                    ea = n.extra_attrs or {}
                    if ea.get("kind") == "commitment" \
                            and ea.get("cstate") in ("open", "working", "ready"):
                        commits.append((n, ea))
            if not commits:
                return
            # 认领（直达 + 通用）
            with self.kg._lock:
                for _cn, _cea in commits:
                    _ck = _cs.norm_key(str(_cea.get("target_key") or ""))
                    if not _ck:
                        continue
                    for n in list(self.kg.nodes.values()):
                        _nea = n.extra_attrs or {}
                        if _nea.get("result_of"):
                            continue
                        _direct = str(_nea.get("for_commitment") or "") == _cn.id
                        _nk = _cs.norm_key(str(n.id))
                        _tk = _cs.norm_key(str(_nea.get("text") or
                                               _nea.get("query") or ""))
                        _generic = (_ck in _tk or _ck == _nk) and \
                            str(n.id).startswith("搜索记录_")
                        if _generic and not _cs.record_relevant_for_target(
                                _nea.get("results"), _ck):
                            # 结果级相关性闸（2026-11-01 实锤）：查询词含目标
                            # ≠ 结果相关——bing 多词退化按首字匹配出垃圾
                            _generic = False
                        if not _direct and not _generic:
                            continue
                        _nea["result_of"] = _cn.id
                        _cea.setdefault("result_nodes", [])
                        if n.id not in _cea["result_nodes"]:
                            _cea["result_nodes"].append(n.id)
                for _cn, _cea in commits:
                    if _cea.get("cstate") in ("open", "working") \
                            and _cea.get("result_nodes"):
                        _cea["cstate"] = "ready"
                        _cea["updated_at"] = now_str()
                        _cea["updated_ts"] = now
                        logger.info("[Commit] 结果就绪: %s", _cn.id)
            # 升格 + 重点亮
            for _cn, _cea in commits:
                if _cea.get("cstate") != "ready":
                    continue
                _rn = []
                with self.kg._lock:
                    for rid in (_cea.get("result_nodes") or []):
                        _nd = self.kg.nodes.get(str(rid))
                        if _nd is not None:
                            _nd.activation = max(
                                float(_nd.activation or 0), 0.8)
                            _rn.append(str(rid))
                    # P5.9d 死锁修复（2026-11-01 实锤 CI_468059604/CI_469909981）：
                    # 表达时通道故障（NapCat 宕）→ 文本生成+本地记账但无回执 →
                    # 意图层 expressed（终态）+ 账层 ready（还欠着）→ 门旧条件
                    # status != ST_EXPRESSED 永久跳过 ⇒ 欠账冻结，永不重表达。
                    # P3 红线"生命周期由账本驱动"：cstate=ready 就允许重表达；
                    # 重表达退避窗 10 分钟（防通道长期宕机时每 30s 空转烧 LLM）。
                    _cm_retry = True
                    if str(_cea.get("status")) == ST_EXPRESSED:
                        _eat = float(_cea.get("expressed_at_ts") or 0)
                        if _eat and now - _eat < 600.0:
                            _cm_retry = False
                    if str(_cea.get("status")) != ST_EXPRESSED or _cm_retry:
                        _cea["status"] = ST_READY
                        _cn.activation = max(
                            float(_cn.activation or 0), 0.85)
                        # 双通道点亮（2026-11-01 实锤修复）：意图生命周期
                        # 读的是 extra_attrs 的 ea["activation"]，扩散通道
                        # (n.activation) 只喂采样——此前只亮扩散通道，意图
                        # 通道恒 0 → 每拍衰减出局→门再置 READY→死循环，
                        # 承诺永远到不了表达评估。
                        _cea["activation"] = max(
                            float(_cea.get("activation") or 0), 0.85)
                        _cea["last_change_ts"] = now
                        _cea.setdefault("reply_goal", "follow_up")
                if _rn:
                    self.engine.mark_active(_rn)
            # 摘要/概念/命题（拆到独立方法避免干扰核心）
            self._commitment_enrich(commits)
        except Exception as _cge:                    # noqa: BLE001
            logger.warning(f"[Commit] 承诺门异常: {_cge!r}")

    def _commitment_enrich(self, commits):
        """摘要补建 + 概念创建（P4.4/P4.3/P5.6）。
        概念创建独立于摘要存在性——即使摘要已建，搜索标题中的新实体
        也应变成概念节点参与扩散（P5.6 断点修复）。"""
        try:
            import comm_state as _cs
            for _cn, _cea in commits:
                if _cea.get("cstate") not in ("ready", "open", "working"):
                    continue
                key = _cs.norm_key(str(_cea.get("target_key") or ""))
                if not key:
                    continue
                _srcs = []
                with self.kg._lock:
                    for rid in (_cea.get("result_nodes") or []):
                        _nd = self.kg.nodes.get(str(rid))
                        if _nd is not None and (_nd.extra_attrs or {}).get(
                                "results"):
                            _srcs.append(_nd)
                if not _srcs:
                    continue
                _src = _srcs[0]
                _res = (_src.extra_attrs or {}).get("results") or []
                if not _res:
                    continue
                # ── 概念节点创建（独立于摘要，每轮都检查）──
                # P5.6 品质闸：剥站点后缀 + 目标词面关联（垃圾结果不建概念）
                _new_concepts = []
                _birth_lit = []
                with self.kg._lock:
                    for _r in _res[:3]:
                        _t = _cs.concept_eligible(
                            _r.get("title", ""), _r.get("snippet", ""), key)
                        if not _t or _t in self.kg.nodes:
                            continue
                        self.kg.add_node(Node(
                            id=_t[:30], weight=0.4,
                            label="declarative-semantic",
                            graph_space="semantic",
                            extra_attrs={
                                "type": "concept",
                                "text": str(_r.get("snippet") or "")[:120],
                                "source": "self_search",
                                "created": now_str()}))
                        self.kg.add_edge(Edge(
                            src=_cn.id, dst=_t[:30],
                            relation="关于", weight=0.4,
                            relation_category="cognitive_relation"))
                        _new_concepts.append(_t[:30])
                        # 出生点亮（2026-11-01 实锤）：承诺 CI 是 intention
                        # 类型=NON_EMITTING，关于边等不到扩散传播——概念
                        # 出生即死（act 恒 0），Branch 1.5 永远找不到候选。
                        # 刚查到的东西就在心上（recency）：写激活+入前沿，
                        # 交由 Branch 1.5 在下一个自搜拍接手内生探索。
                        _nd = self.kg.nodes.get(_t[:30])
                        if _nd is not None:
                            _nd.activation = max(float(
                                _nd.activation or 0), 0.4)
                            _birth_lit.append(_t[:30])
                if _birth_lit:
                    try:
                        self.engine.mark_active(_birth_lit)
                    except Exception:
                        pass
                if _new_concepts:
                    logger.info("[Commit] 概念创建: %s → %s",
                                _cn.id, _new_concepts)
                # ── 摘要补建（仅首次）──
                _sum_id = next(
                    (str(x) for x in (_cea.get("result_nodes") or [])
                     if str(x).startswith("调查记录_")), None)
                _sum_created = _sum_id is None
                if _sum_created:
                    _sum_id = "调查记录_" + str(int(time.time() * 1000))
                    _t_d = str(_cea.get("target_disp") or key)
                    _titles = "；".join(str(r.get("title") or "")[:40]
                                        for r in _res[:3])
                    _sum_txt = (f"调查「{_t_d}」：找到 {len(_res)} 条相关"
                                f"资料（{_titles}）。")
                    _ev = _cs.assess_evidence(
                        _res,
                        str((_src.extra_attrs or {}).get("query") or key),
                        _t_d, _cea.get("aspects") or [],
                        question_text=str(_cea.get("question_text") or ""))
                    _sum_txt += " " + _cs.evidence_note_text(
                        _t_d, _ev, len(_res))
                    with self.kg._lock:
                        _cea.setdefault("result_nodes", [])
                        self.kg.add_node(Node(
                            id=_sum_id, weight=0.5,
                            label="declarative-episodic",
                            graph_space="semantic",
                            extra_attrs={
                                "type": "activity_experience",
                                "text": _sum_txt,
                                "evidence": _ev,
                                "for_commitment": _cn.id,
                                "source_search": _src.id,
                                "result_status": str(
                                    _cea.get("result_status") or ""),
                                "created": now_str()}))
                        self.kg.add_edge(Edge(src=_sum_id, dst=_src.id,
                                              relation="基于", weight=0.6))
                        _cea["result_nodes"].append(_sum_id)
                    logger.info("[Commit] 摘要补建: %s (ev=%s)", _sum_id,
                                _ev.get("status"))
                # ── 层3方案b（2026-11-01 用户拍板）：知识概念的内源复活路 ──
                # 概念唯一入边来自冷 CI（NON_EMITTING，不发射激活）→ 扩散/
                # 再点火沿不到它，存量知识永远等不到候选池。调查记录是
                # activity_experience（可发射、可被重放/再点火唤醒）：本轮
                # 出生的概念挂上 调查记录-[关于]→概念，记录复热经扩散回灌
                # 概念，Branch 1.5 重新接得上。单向入边，不构成共振腔。
                _linked = []
                if _new_concepts:
                    with self.kg._lock:
                        for _c in _new_concepts:
                            if _c not in self.kg.nodes:
                                continue
                            if self.kg.get_edge(_sum_id, _c, "关于"):
                                continue
                            self.kg.add_edge(Edge(
                                src=_sum_id, dst=_c, relation="关于",
                                weight=0.5,
                                relation_category="cognitive_relation"))
                            _linked.append(_c)
                if _linked:
                    logger.info("[Commit] 记录挂接: %s → %s", _sum_id,
                                _linked)
                # P5.7 认知连续性：概念/摘要/挂接是关键知识写入——CC 侧
                # 无周期保存，不落盘则硬杀即丢（有写入才 force，一轮一次）
                if (_new_concepts or _sum_created or _linked)         and getattr(self, "_save_fn", None):
                    try:
                        self._save_fn()
                    except Exception:        # noqa: BLE001
                        logger.debug("[Commit] 富化落盘失败")
        except Exception as _ce:                     # noqa: BLE001
            logger.warning(f"[Commit] 富化异常: {_ce!r}")


    def _semantic_repeat_hit(self, ci, text, now: float):
        """这句是否是"近期已说念头的换皮复写"**且无新证据**。返回相似度=判反刍；
        返回 None=放行。两条独立保守信号，共用同一"新证据逃逸"（带新原料/新
        推论一律放行——绝不只看余弦、也不误杀有价值延续）：
          · 余弦路：句子嵌入余弦 ≥ semantic_repeat_sim（抓近义复写）；
          · core-basis 路：去身份后的核心概念簇 Jaccard ≥ semantic_corebasis_sim
            （同一概念簇无新料重讲——表层词再怎么换，核心簇露馅）。
        实测表层嵌入/关键词对"抽象结论换皮"区分力弱（每轮措辞确异），故两路
        并联只收紧、不强杀；真正的结论级复述识别需要语义裁判，本改刻意不引入
        每条发言的在线 LLM（见 docs 参考文献的局限说明）。"""
        if not self._spoken_ring:
            return None
        if self._has_new_evidence(ci, now):
            return None                            # 带新证据，永远放行
        ea = ci.extra_attrs or {}
        cur_core = self._core_basis(ea.get("basis") or [])
        sim_max = float(self.cfg.get("semantic_repeat_sim", 0.86))
        cb_max = float(self.cfg.get("semantic_corebasis_sim", 0.6))
        win = float(self.cfg.get("spoken_ring_window_s", 3600))
        vec = self._embed_text(text)
        best = 0.0
        best_cb = 0.0
        for item in self._spoken_ring:
            if now - float(item.get("ts") or 0.0) > win:
                continue
            ov = item.get("vec") or []
            if vec is not None and len(ov) == len(vec):
                s = sum(a * b for a, b in zip(vec, ov))   # 已归一→点积即余弦
                if s > best:
                    best = s
            cb = self._jaccard(cur_core, item.get("core") or set())
            if cb > best_cb:
                best_cb = cb
        # core-basis 命中需要"确有核心概念"（空 core 不算复写，避免误杀 boilerplate）
        if best >= sim_max:
            return best
        if cur_core and best_cb >= cb_max:
            return best_cb
        return None

    def _is_duplicate_recent(self, ci, now: float, window_s: float) -> bool:
        """去重 = **内容身份判定**，不是时间窗猜（2026-10-18 根因修复）。

        旧实现的失效模式：CI 会被剪枝、长寿命假设会被新证据复活成全新
        CI——任何固定窗（30min 近窗、4h 不应期）都只是"隔多久算重复"的
        猜测，被复活周期一绕一个准（00:35→03:16 六连换皮、15:15→19:08
        全文复读实锤）。现在"讲过没有"记在材料节点本身（_stamp_shared）：

          · 任一 basis 材料**从未被分享过**，或**诞生在上次分享之后**
            （用户的新发言、逛到的新经历、新证据、新假设）→ 有新原料，
            这是延伸不是复读——直接放行，不需要等任何冷却窗；
          · 全部原料都带着"分享戳晚于其诞生"→ 一锅冷饭，无论隔 4 分钟
            还是 4 小时都判复读；
          · 念头自身的出生时刻**不算**新料（复活≠新信息）。

        另有比分享更早的兜底近窗：同 goal+basis 重叠≥0.5 在 window_s
        （30min，本轮之前就存在的节流）内刚表达过 → 判重。它只在上面
        判不出"新原料"时作为第二道保险。"""
        ea = ci.extra_attrs
        goal = str(ea.get("reply_goal") or "")
        basis = [str(b) for b in (ea.get("basis") or [])]
        if not goal or not basis:
            return False
        bset = set(basis)
        with self.kg._lock:
            known_material = 0
            all_told = True
            for b in basis:
                n = self.kg.nodes.get(b)
                na = (n.extra_attrs or {}) if n is not None else {}
                shared = float(na.get("last_shared_ts") or 0.0)
                if n is None or not shared:
                    # 悬空或从未分享 → 这块料是新的（或判不了）——判不了
                    # 就不误伤（老纪律），按新料放行
                    all_told = False
                    break
                known_material += 1
                if str(na.get("last_shared_goal") or "") != goal:
                    all_told = False              # 上次是别的交流目的讲它
                    break
                sb = set(str(x) for x in (na.get("last_shared_basis") or []))
                if sb and len(sb & bset) / max(len(sb | bset), 1) < 0.5:
                    all_told = False              # 同一块料，不同配方
                    break
                if self._node_born(n) > shared:
                    all_told = False              # 分享之后材料自己又更新过
                    break
            if all_told and known_material:
                return True                       # 同族原配方全旧料 = 复读
            # 有（或疑似有）新原料 → 保留原有的 30min 同族近窗节流
            for n in self.kg.nodes.values():
                e = n.extra_attrs or {}
                if n is ci or e.get("type") not in self._INTENTION_TYPES:
                    continue
                if e.get("status") != ST_EXPRESSED:
                    continue
                if str(e.get("reply_goal") or "") != goal:
                    continue
                ts = float(e.get("expressed_at_ts") or 0.0)
                if not ts or now - ts > window_s:
                    continue
                ob = set(str(x) for x in (e.get("basis") or []))
                if ob and len(ob & bset) / max(len(ob | bset), 1) >= 0.5:
                    return True
        return False

    def _evaluate_expression_v2(self, now, cooldown_ok, hour_count):
        """表达决策 v2。四类判定（verdict）：
          express   现在值得说           defer  时机/证据未熟（继续滞留，
          suppress  成本轴硬约束          discard 由 _decay_intentions 的
                 （限额/重复）                   stale/衰减分支负责过期）
        轴与门的对应：
          资格（证据在场）→ 陈述类必须有 episodic/emotion；询问类必须踩在
            未知标记上——问"我不知道的东西"本身不需要事实置信。
          动机 → 询问要好奇心在场；分享/共情要社交轴在场。动机读数不可得
            时放行并标注（观测缺失 ≠ 动机为零）。
          显著性 → 陈述走原 0.78 调制线（不动）；询问走 form_threshold
            调制线——它不断言任何事实，风险只在打扰，而打扰归成本轴管。
          成本 → 冷却 floor/负反馈（沿用 v1 的抑制分量）+ 小时限额 +
            同目标去重。"""
        bar_stmt = self._mod_th("cognition.express_threshold",
                                float(self.cfg["express_threshold"]))
        # 调制上限（2026-10-24，与 v1 同规）：情绪/情境最多抬 0.05——
        # 实测深夜 v2 调制线到 0.862，而 CI 出生分 ~0.75，结构性永不达线。
        bar_stmt = min(bar_stmt, float(self.cfg["express_threshold"]) + 0.05)
        bar_inq = self._mod_th("cognition.form_threshold",
                               float(self.cfg["form_threshold"]))
        dedup_win = float(self.config.get("expression_dedup_window_s", 1800))
        cap = int(self.cfg.get("max_expressions_per_hour", 6))
        best, best_val = None, 0.0
        _best_key = None                      # (owed?, val) 字典序：owed 先还
        # 候选池升级（2026-10-17 解除标签垄断）：沟通类逐字照旧（含空泛
        # 内容由下方证据闸拒绝），非沟通类**内容合格者**也在池中——标签
        # 不再决定谁能被评估，证据/相关性在候选入口判定一次，下方各闸
        # 只管时机与成本，同一判据不重复扣分。
        for ci in self._expression_candidates():
            ea = ci.extra_attrs
            if ea.get("status") != ST_READY:
                continue
            # ── P5.11 P-a：纯枢纽 basis 不进 LLM 表达评估（pre-LLM 闸）──
            # owed 交付豁免：commitment 的账本驱动重表达不受 basis 构成影响。
            # P0-4 短路：hub_only 判定是**纯 basis 属性**（零时间依赖）——
            # 缓存键含 last_change_ts（新证据/合并必变它），命中即行为等价，
            # 省去每拍重复普查。duplicate_recent/eligibility 有时间窗语义，
            # 不缓存（安全不能证明就不短路）。
            if str(ea.get("kind") or "") != "commitment":
                _sc_key = (str(ci.id),
                           tuple(sorted(str(b) for b in (ea.get("basis") or []))),
                           float(ea.get("last_change_ts") or 0.0))
                _sc = (getattr(self, "_eval_shortcut", {}) or {}).get(_sc_key)
                if _sc is None:
                    _sc = (self._hub_only_basis(ea.get("basis", [])),
                           self._basis_evidence(ea.get("basis", [])))
                    _sc_map = getattr(self, "_eval_shortcut", None)
                    if _sc_map is None:
                        _sc_map = self._eval_shortcut = {}
                    if len(_sc_map) > 64:
                        _sc_map.clear()
                    _sc_map[_sc_key] = _sc
                if _sc[0]:
                    self._log_express_eval(ci, {
                        "verdict": "defer", "reason": "hub_only_basis",
                        "content_class": "statement",
                        "evidence": _sc[1]},
                        now)
                    continue
            ev = self._basis_evidence(ea.get("basis", []))
            goal = str(ea.get("reply_goal") or "")
            inquiry = goal == "information_seeking"
            salience = float(ea.get("activation", 0))
            # SN 接入表达评估（2026-10-15）：近期场显著性余温作为乘性增益
            # （上限 +15%）——值得表达的内容更容易挣到机会，但**高显著
            # 不能白送**：bar、资格、成本闸全部照旧（乘的是分数不是门槛）。
            try:
                from cognitive_field import salience_network as _sn_g
                _snx = _sn_g(None)
                if _snx.enabled:
                    salience *= (1.0 + 0.15 * _snx.arousal(now))
            except Exception:                     # noqa: BLE001
                pass
            supp, why = 0.0, []
            if not cooldown_ok:
                supp += 0.4
                why.append("cooldown_floor")
            if self._last_outcome_negative:
                _nw2 = __import__("math").exp(
                    -(now - (self._last_outcome_ts or 0)) / 1800.0)
                supp += 0.3 * _nw2
                why.append("negative_feedback")
            # ── P5.14 S2：立场沉默先验（"陪伴不等于一直说话"）──
            # 独立弱项（≤0.1 封顶），与冷却/呵止/负反馈分列不重复计算；
            # commitment（owed 交付）与 inquiry（有目的的提问）豁免；
            # stance_silence_enabled 独立开关，关闭即完全恢复原抑制结构。
            if (getattr(self, "config", None) or {}).get(
                    "stance_silence_enabled", True) \
                    and not inquiry \
                    and str(ea.get("kind") or "") != "commitment" \
                    and callable(getattr(self, "_stance_silence_prior",
                                         None)):
                _ssil = float(self._stance_silence_prior() or 0.0)
                if _ssil > 0.0:
                    supp += _ssil
                    why.append("stance_silence")
            val = salience - supp
            if hour_count >= cap:
                verdict, reason = "suppress", "rate_limit_hour"
            elif self._is_duplicate_recent(ci, now, dedup_win):
                verdict, reason = "suppress", "duplicate_recent"
            elif not inquiry and not self._cg_allows(ci, now):
                # 命题级去重（P1）：basis 里没有任何"没讲过的命题"也没有
                # 提醒语境 → 这条 CI 内部继续活着，但不再主动宣布
                verdict, reason = "suppress", "no_new_proposition"
            elif inquiry:
                mot, msrc = self._motivation_present("curiosity")
                if not (ev["unknown"] or ev["episodic"] or ev["concept_hot"]):
                    verdict, reason = "defer", "inquiry_without_grounding"
                elif not mot:
                    verdict, reason = "defer", "no_curiosity_motivation"
                elif val >= bar_inq:
                    verdict, reason = "express", "inquiry_bar_met"
                else:
                    verdict, reason = "defer", "below_inquiry_bar"
            else:
                if not (ev["episodic"] or ev["emotion"] or ev["concept_hot"]):
                    verdict, reason = "defer", "eligibility_no_evidence"
                elif goal in ("follow_up", "empathize"):
                    mot, msrc = self._motivation_present("social")
                    if not mot:
                        verdict, reason = "defer", "no_social_motivation"
                    elif val >= bar_stmt:
                        verdict, reason = "express", "statement_bar_met"
                    else:
                        verdict, reason = "defer", "below_bar"
                elif val >= bar_stmt:
                    verdict, reason = "express", "statement_bar_met"
                else:
                    verdict, reason = "defer", "below_bar"
            ea["expression_eval"] = {
                "verdict": verdict, "reason": reason,
                "decision": "v2",
                "expression_score": round(val, 3), "salience": round(salience, 3),
                "suppression_score": round(supp, 3),
                "bar": round(bar_inq if inquiry else bar_stmt, 3),
                "content_class": "inquiry" if inquiry else "statement",
                "evidence": ev, "cooldown_floor_ok": cooldown_ok,
                "suppression_terms": why}
            self._log_express_eval(ci, ea["expression_eval"], now)
            if verdict == "defer":
                self._defer_to_interest(ci, reason)
            if verdict == "express":
                # owed 优先（2026-11-01 实锤）：就绪承诺的交付是欠用户的
                # 话——按 val 纯 argmax 会被"每拍重生 intensity 1.0 然后
                # 被回声闸弃权"的反刍 communication 永久饿死（7 笔欠账
                # 饿死实锤）。owed 排在所有非 owed 之前，owed 之间仍按 val。
                _ea2 = ci.extra_attrs or {}
                _owed = (str(_ea2.get("kind") or "") == "commitment"
                         and _ea2.get("cstate") == "ready")
                _key = (1, val) if _owed else (0, val)
                if _best_key is None or _key > _best_key:
                    best, best_val, _best_key = ci, val, _key
        return best, best_val

    def _log_express_eval(self, ci, ev: dict, now: float):
        """逐拍表达评估记录（fas_log COGNITION 通道，随既有轮转策略）。
        只记 READY 候选（活跃上限 3），载荷不含用户原文/密钥；
        basis 只记证据在场性摘要，可按 ci_id 还原完整生命周期。"""
        try:
            import fas_log
            _ev = dict(ev)
            _ev.pop("evidence", None)
            fas_log.get_logger(fas_log.COGNITION).info(
                "express_eval",
                f"{ci.id} {_ev.get('verdict')}/{_ev.get('reason')}",
                ci=ci.id, kind=str((ci.extra_attrs or {}).get("kind")),
                evidence=",".join(k for k, v in
                                  (ev.get("evidence") or {}).items() if v)
                or "none",
                **_ev)
        except Exception:                            # noqa: BLE001
            pass

    # ── 反思压力（pressure-driven reflection，2026-09-20）─────────
    # 各信号源（行动失败/负反馈/预测误差/意图消散/新经验）把压力写进图上
    # 一个持续节点；压力够高才进入离线反思——时间只是 cooldown 下限，
    # 不再是触发器本身。节点激活靠现有 cognitive 空间衰减自然消退。

    def _pressure_cfg(self) -> dict:
        return (self._loop_cfg.get("pressure") or {})

    def note_pressure(self, source: str, amount: float = None):
        """压力信号注入（图节点 activation，上限封顶防滚雪球）。"""
        pcfg = self._pressure_cfg()
        if amount is None:
            amount = float((pcfg.get("sources") or {}).get(source, 0.0))
        if amount <= 0:
            return
        pid = str(pcfg.get("node") or "反思压力")
        cap = float(pcfg.get("max_inject", 2.5))
        with self.kg._lock:
            node = self.kg.get_node(pid)
            if node is None:
                node = Node(id=pid, weight=0.5, label="declarative-semantic",
                            graph_space="cognitive",
                            extra_attrs={"type": "cognitive_pressure",
                                         "canon": "state",
                                         "sources": {}})
                self.kg.add_node(node)
            node.activation = min(5.0, float(node.activation or 0.0) + amount)
            srcs = dict(node.extra_attrs.get("sources") or {})
            srcs[source] = round(float(srcs.get(source, 0)) + amount, 3)
            node.extra_attrs["sources"] = srcs
            node.extra_attrs["last_source"] = source
            node.touch()
        if self.engine is not None:
            try:
                self.engine.mark_active([pid])
                self.engine.register_activation_source([pid], "internal_drive")
            except Exception:
                pass
        if self.engine is not None and cap and amount > cap:
            logger.debug("[CC] 压力注入超上限（已由 activation min 封顶）")

    def pressure_value(self) -> float:
        pcfg = self._pressure_cfg()
        with self.kg._lock:
            node = self.kg.get_node(str(pcfg.get("node") or "反思压力"))
            return float(node.activation or 0.0) if node else 0.0

    def note_outcome(self, negative: bool):
        """由 app.py 在 outcome 标注处回调：用户正反馈解除抑制，负反馈加强。"""
        self._last_outcome_negative = negative
        self._last_outcome_ts = time.time()
        if negative:
            self.note_pressure("negative_feedback")

    # ── 表达（唯一 LLM 调用点）────────────────────────────

    _SELF_ACTORS = ("self", "haru")     # 历史兼容：旧战报曾写 actor="haru"
    _RUN_RESULT_ZH = {"victory": "赢了", "defeat": "输了",
                      "aborted": "中途停下"}

    def _raw_dialog(self, k=6):
        """近期真实对话的原文+说话人+时刻（chat_log）。主动话语带"我主动
        说过"标记——她要知道自己已问过什么，语言层不再从节点反猜。"""
        if not self.chat_log:
            return None
        try:
            lines = []
            for e in self.chat_log.recent(n=k):
                tm = str(e.get("time") or "")[11:16]
                ui = str(e.get("user_input") or "")
                sr = str(e.get("system_response") or "")
                if e.get("proactive"):
                    if sr and _is_unclosed_truncation(sr):
                        continue               # 乙：残句不回喂，断元叙事污染链
                    if sr:
                        # 防复述由专段「我最近已经说出口的话」负责（全文级）；
                        # 本窗只留大意占位——主动话全文在这里进两次同一 prompt
                        # 时，模型会拿自己的旧独白接着编（10-21 实锤：窗口 6 条
                        # 里 5 条是她的"被看见"独白，心理可见性×8）。
                        # P5.12：占位必须**不含原文**。旧写法贴了 sr[:24]，24 字
                        # 足够模型逐字复现整句开头，而硬回声闸按无时限账本判
                        # "≥10 字整句是旧话字面子串"→ 主动话 7/7 全弃权（11-02
                        # 实锤：材料里"地图刷新后那片…"被原样续出，闸门正确、
                        # 燃料是自己递的）。归属语义不变：仍标记为她单方发言。
                        lines.append(f"- {tm} 我主动说过一句话"
                                     f"（内容不在此回喂，别接自己的旧话）")
                    continue
                if ui and not ui.startswith(("(主动)", "(FAS")):
                    lines.append(f"- {tm} 用户说：{ui[:90]}")
                if sr:
                    # P5.19 min2：旧行无 epistemic 字段一律保守按
                    # utterance（她说过≠事情发生过）——风事件实证：
                    # 17:08 的幻觉回复 2 分钟后被她自己当作观察续写。
                    lines.append(f"- {tm} 我答：{sr[:90]}")
            if lines:
                lines = ["（以下为我方与用户的发言原文。'我答/我主动说过'"
                         "是我的话，只证明我说过，不证明所说内容真的"
                         "发生过；环境/经历细节以真实记录段为准）"] + lines
            return lines or None
        except Exception:                            # noqa: BLE001
            return None

    def _life_events(self, k=8, topic_words=None, scan_n=None):
        """近期真实行动记录（experience_timeline 的 ACTION 事件，带主体）。
        对话类 say/communicate 跳过——原文已在对白层，重复注入只会挤预算。
        topic_words（2026-10-30 回答侧时间锚）："上次玩X是什么时候"要的是
        40 条近窗之外的历史——给本轮概念词时改扫近 300 条 ACTION，按渲染行
        含词过滤（渲染已含"玩了杀戮尖塔2"这类个例自然语言，无需名称映射）；
        全无命中回落近窗，行为不变。"""
        tl = getattr(self, "timeline", None)
        try:
            from experience import EVENT_ACTION
            out = []
            words = [str(w) for w in (topic_words or []) if len(str(w)) >= 2]
            # 对话类 ACTION 洪流会淹掉近窗（实测近 300 条 ACTION 全是
            # say/communicate）——话题模式扫全史（ACTION 总量千级，内存遍历）
            scan_n = scan_n or (2000 if words else 40)
            for e in (tl.recent(n=scan_n, event_type=EVENT_ACTION)
                      if tl is not None else []):
                subj = str(e.get("subject") or "")
                if subj in ("say", "communicate"):
                    continue
                act = str(e.get("actor") or "")
                who = ("我" if act in self._SELF_ACTORS
                       else "用户" if act == "user" else (act or "?"))
                # 跨天事件带真实日期（ts_str 只有时刻——"前天"类问题需要日期）
                ts_ = float(e.get("ts") or 0)
                if ts_ and time.localtime(ts_).tm_yday != time.localtime().tm_yday:
                    tm = time.strftime("%m-%d %H:%M", time.localtime(ts_))
                else:
                    tm = str(e.get("ts_str") or "")
                c = e.get("content") or {}
                if subj == "sts2_run":
                    boot = "，是我自己决定开的" if c.get("self_booted") else ""
                    out.append(f"- {tm} {who}玩了杀戮尖塔2："
                               f"{self._RUN_RESULT_ZH.get(str(c.get('result')), c.get('result'))}"
                               f"，打到第 {c.get('floor')} 层{boot}")
                else:
                    txt = str(c.get("text") or c.get("change") or "")[:60]
                    out.append(f"- {tm} {who} {subj}" + (f"：{txt}" if txt else ""))
                if len(out) >= (k * 6 if words else k):
                    break
            # 主题过滤（渲染行含本轮概念词才保留；全无命中回落近窗原样）
            if words and out:
                _hits = [ln for ln in out if any(w in ln for w in words)]
                out = (_hits or out)[:k]
            # 台账标题级并流（2026-10-19）：浏览/调研不写 ACTION 账本，
            # 曾被叙述成"没有做任何事"。台账里真实记录过的活动（标题级）
            # 补进同一事实段；只列已记录的，不虚构、不要求登记内部节拍。
            # 台账路径由装配层显式注入（cc.ledger_path）：认知核不猜
            # 部署布局，测试天然隔离生产数据。
            try:
                import os as _os
                import json as _json
                lp = getattr(self, "ledger_path", None)
                if lp and _os.path.exists(lp):
                    acts = (_json.load(open(lp, encoding="utf-8"))
                            .get("activities") or {})
                    items = (list(acts.values()) if isinstance(acts, dict)
                             else list(acts))
                    for a in sorted(items, key=lambda x: float(
                            x.get("updated") or 0), reverse=True):
                        st_ = str(a.get("state") or "")
                        ts_ = float(a.get("updated") or a.get("created") or 0)
                        if st_ == "cancelled" or (time.time() - ts_) > 6 * 3600:
                            continue
                        topic = str(a.get("topic") or "")[:24]
                        if not topic:
                            continue
                        out.append("- %s 台账：%s" % (
                            time.strftime("%H:%M",
                                          time.localtime(ts_)), topic))
                        if len(out) >= k:
                            break
            except Exception as _le:                 # noqa: BLE001
                logger.debug("[CC] 台账并流失败（忽略）: %r", _le)
            # 内部经历并流（修③ 2026-10-28）：体验入图的 activity_experience
            # 节点是真实发生过的脑内活动（逛到/读到/走神），此前不进事实段
            # ——她"刚在脑子里转了一圈"却说不出转了什么（21:06 实锤）。按
            # 类型字段扫描近窗条目，行首"脑内："如实标注内部性。
            try:
                for line in _recent_activity_experiences(
                        self.kg, k=max(0, k - len(out))):
                    if len(out) >= k:
                        break
                    out.append(line)
            except Exception as _ax:                 # noqa: BLE001
                logger.debug("[CC] 内部经历并流失败（忽略）: %r", _ax)
            # 行动台账并流（P5.13 2026-11-02 实锤）：action_history 的非对话
            # 行动与 activities_state 的各活动最近对象，都是**已落盘的真实
            # 记录**，却从不进事实段——11:21 那次 browse 只写了"标题近窗已记过"
            # 的日志、没写图也没写 ACTION，于是她今天到底看过什么在账本里是
            # 空的；缺这一格，"把做过的说成没做"和"把没做的说成做了"同时发生。
            # 只列已登记条目，不推断、不补全、不虚构。路径同样由装配层注入
            # （cc.action_history_path / cc.activities_state_path），认知核不猜
            # 部署布局；未注入时整段跳过 → 测试天然不读生产数据。
            for _ln in (self._action_log_lines()
                        + self._activity_state_lines()):
                if len(out) >= k:
                    break
                out.append(_ln)
            return out or None
        except Exception:                            # noqa: BLE001
            return None

    def _action_log_lines(self, window_s: float = 6 * 3600) -> list:
        """行动台账（action_history）里近窗的**非对话**执行记录。
        成功与失败都列，且把失败如实标出来——她 10-28 那次 gather_resource
        success=False，"我采到木头了"必须拦，"我没采到"反而是诚实的。"""
        import os as _os
        import json as _json
        p = getattr(self, "action_history_path", None)
        if not p or not _os.path.exists(p):
            return []
        out = []
        try:
            with open(p, encoding="utf-8", errors="ignore") as f:
                raw = f.readlines()[-240:]
            now = time.time()
            for ln in reversed(raw):
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = _json.loads(ln)
                except ValueError:
                    continue
                act = str(r.get("action") or "")
                if not act or act in ("communicate", "say"):
                    continue
                ts = _born_ts(r.get("ts"))
                if not ts or now - ts > window_s or now < ts:
                    continue
                tgt = str(r.get("target") or "")[:24]
                mark = "" if bool(r.get("success")) else "（没成功）"
                out.append("- %s 我执行 %s：%s%s" % (
                    time.strftime("%m-%d %H:%M", time.localtime(ts)),
                    act, tgt or "（无对象）", mark))
                if len(out) >= 8:
                    break
        except Exception:                            # noqa: BLE001
            return out
        return out

    def _activity_state_lines(self, window_s: float = 6 * 3600) -> list:
        """活动状态（activities_state）里各活动最近做过的对象：浏览看过的
        标题、玩过的对局、读过的东西。这是"我刚才看了X"唯一的落盘凭据——
        浏览去重会跳过入图，图谱里没有它，账里有。"""
        import os as _os
        import json as _json
        p = getattr(self, "activities_state_path", None)
        if not p or not _os.path.exists(p):
            return []
        out = []
        try:
            st = _json.load(open(p, encoding="utf-8"))
            now = time.time()
            rows = []
            for name, blk in (st.items() if isinstance(st, dict) else []):
                if name == "_last_activity" or not isinstance(blk, dict):
                    continue
                seeds = list(blk.get("recent_seeds") or []) + \
                    list(blk.get("recent_titles") or [])
                for s in seeds:
                    topic, ts = (s[0], s[1]) if (isinstance(s, (list, tuple))
                                                 and len(s) >= 2) else (s, None)
                    ts = float(ts or 0)
                    if not ts or now - ts > window_s or now < ts:
                        continue
                    rows.append((ts, str(name), str(topic)[:24]))
                lt = float(blk.get("last_ts") or blk.get("last_quit_ts") or 0)
                if lt and now - lt <= window_s and now >= lt:
                    rows.append((lt, str(name), ""))
            for ts, name, topic in sorted(rows, key=lambda x: -x[0])[:8]:
                # 有具体对象就报对象，没有就只报活动名——事实行是喂给她的
                # 材料，措辞会被逐字复用（13:52 实锤："本活动近窗内有记录"
                # 直接进了她嘴里）。机制腔不进事实行。
                out.append("- %s 我做 %s：%s" % (
                    time.strftime("%m-%d %H:%M", time.localtime(ts)),
                    name, topic) if topic else "- %s 我做过 %s" % (
                    time.strftime("%m-%d %H:%M", time.localtime(ts)), name))
        except Exception:                            # noqa: BLE001
            return out
        return out

    def _recent_spoken(self, window_s: float = None):
        """她近期真正说出口的话（epoch, 文本, 展示时刻）——**主动表达与
        被动回复都算**（2026-10-17 修复：18:11 主动逐字复读 18:10 的被动
        答案，因为回声材料只收 EXPRESSED CI、看不见 answer_question 写进
        chat_log 的被动回复）。窗口默认取表达去重窗，与硬闸同源。"""
        if window_s is None:
            window_s = float(self.config.get(
                "expression_dedup_window_s", 1800))
        now = time.time()
        out = []
        with self.kg._lock:
            for n in self.kg.nodes.values():
                ea = n.extra_attrs or {}
                if str(ea.get("type") or "") == "communication_intention" \
                        and ea.get("status") == "expressed" \
                        and str(ea.get("expressed_text") or ""):
                    ts = float(ea.get("expressed_at_ts") or 0)
                    if now - ts <= window_s:
                        # 自我点评燃料切断（self_spoken_quiet_s）：刚出口的主动话
                        # 不进"我已说过"材料——她该往前说，不是点评自己上一条。
                        if now - ts <= float(
                                self.cfg.get("self_spoken_quiet_s", 1800)):
                            continue
                        _et = str(ea["expressed_text"])
                        # 乙·记忆清理：结构残句不进"我已说过"回声材料——
                        # 历史半截话会让她把"我话没说完"当成话题反复反思
                        # （21:57/22:00/22:22/22:25 元叙事实锤）。只滤主动
                        # 话语中的确凿悬垂尾，被动口语短句(常无标点)不误伤。
                        if _is_unclosed_truncation(_et):
                            continue
                        out.append((ts, _et,
                                    str(ea.get("expressed_at") or "")))
        if self.chat_log:
            try:
                import datetime as _dt
                for e in self.chat_log.recent(n=12):
                    sr = str(e.get("system_response") or "").strip()
                    if not sr:
                        continue
                    iso = str(e.get("time") or "")
                    try:
                        ets = _dt.datetime.fromisoformat(iso).timestamp()
                    except Exception:               # noqa: BLE001
                        continue
                    if now - ets <= window_s:
                        if e.get("proactive") and _is_unclosed_truncation(sr):
                            continue               # 乙：主动残句不进回声材料
                        # 丙：刚出口的主动话同样不进材料（自我点评燃料切断）
                        if e.get("proactive") and now - ets <= float(
                                self.cfg.get("self_spoken_quiet_s", 1800)):
                            continue
                        out.append((ets, sr, ets and iso[11:16]))
            except Exception:                        # noqa: BLE001
                pass
        # 按文本去重（同一句可能既是主动 EXPRESSED 又在 chat_log）
        seen, dedup = set(), []
        for item in sorted(out, key=lambda x: -x[0]):
            key = "".join(str(item[1]).split())
            if key in seen:
                continue
            seen.add(key)
            dedup.append(item)
        return dedup

    def _said_recent(self, k=3):
        """回声防御材料（LLM 侧）：告诉她哪些话已经讲过，由她自行不再复述
        ——被动回复同样计入（_recent_spoken）。"""
        return [(t[:120], ts) for _e, t, ts in self._recent_spoken()[:k]]

    def _spoken_ledger(self, k: int = 24):
        """她最近说出口的话（主动+被动）取 k 条，**不设时限窗**
        （2026-10-19 补账）。旧硬闸只拿 30min 窗内的话比全文相等——
        10:04→10:38 恰好隔 34 分钟、前两句**逐字**复用，窗把证据放过。
        复读不因隔得久而成立：这条账本只认一个事实——这段**字面**她
        说过；话题有没有新证据是基座身份去重（_is_duplicate_recent）
        的职责，两条线各管各的，都不靠猜时间。"""
        out = []
        with self.kg._lock:
            for n in self.kg.nodes.values():
                ea = n.extra_attrs or {}
                if str(ea.get("type") or "") == "communication_intention" \
                        and ea.get("status") == "expressed" \
                        and str(ea.get("expressed_text") or ""):
                    _et = str(ea["expressed_text"])
                    if _is_unclosed_truncation(_et):
                        continue               # 乙：主动残句不进防复述账本
                    out.append((float(ea.get("expressed_at_ts") or 0), _et))
        if self.chat_log:
            try:
                import datetime as _dt
                for e in self.chat_log.recent(n=k):
                    sr = str(e.get("system_response") or "").strip()
                    if not sr:
                        continue
                    iso = str(e.get("time") or "")
                    try:
                        ets = _dt.datetime.fromisoformat(iso).timestamp()
                    except Exception:               # noqa: BLE001
                        ets = 0.0
                    if e.get("proactive") and _is_unclosed_truncation(sr):
                        continue               # 乙：同上，被动口语短答不误伤
                    out.append((ets, sr))
            except Exception:                       # noqa: BLE001
                pass
        out.sort(key=lambda x: -x[0])
        seen, dedup = set(), []
        for _ts, t in out:
            key = "".join(str(t).split())
            if key in seen:
                continue
            seen.add(key)
            dedup.append((_ts, t))
            if len(dedup) >= k:
                break
        return dedup

    _GOAL_NAT = {  # reply_goal → 自然语言（机制标签不外显）
        "empathize": "我想靠近一点，回应他刚才说的",
        "information_seeking": "我有件事想问他",
        "follow_up": "我想接着之前聊的事再说两句",
        "share_related_knowledge": "我碰上了点东西，想分享给他",
    }

    def build_proactive_user(self, ci, ctx: str, raw_dialog=None,
                             scene=None) -> str:
        """主动表达的用户侧 prompt（纯函数：不碰 LLM，可直接断言）。
        2026-10-16 重设计：不再"把指定内容说出来"，也不再把激活度/言外
        行为/对话行为等机制数值与标签塞给语言层——给事实、给状态、给
        一句意图说明，说什么/怎么说/说不说由她综合决定。
        2026-10-20：加入**说话场景**块（scene_for_ci 派生自 basis+对话
        原文）——场景参与定调而非只当标签：它不删任何素材，只说明
        "这次话落在偶遇的小事上还是延续聊天上"，深浅权随之不同。
        P5.14 S2：scene 可由调用方传入（_express 已判定的同一判定）；
        立场读数快照随 CI 留痕（表达↔立场关联审计用）。"""
        ea = ci.extra_attrs or {}
        goal = self._GOAL_NAT.get(str(ea.get("reply_goal") or ""),
                                  "心里有点东西，想自然地聊两句")
        if scene is None:
            _scene, _tone = scene_for_ci(ci, raw_dialog, self.kg)
        else:
            _scene, _tone = scene
        ea["scene"] = _scene      # 场景随 CI 留痕（气泡/审计可查这次话在哪定的调）
        # P5.14 S2：立场读数快照（本次材料组织与沉默先验的输入留痕）。
        # 防御：宿主缺 _stance_readout（测试桩/轻量宿主）时静默跳过，
        # 不破坏 build_proactive_user 的既有调用契约。
        try:
            _sr_fn = getattr(self, "_stance_readout", None)
            if callable(_sr_fn):
                _sr = _sr_fn(_scene)
                ea["stance_snapshot"] = {
                    "one_thing": _sr.get("one_thing"),
                    "silence_prior": _sr.get("silence_prior"),
                    "stances": _sr.get("stances"),
                }
        except Exception:                        # noqa: BLE001
            pass
        return redact_internal_state_names(
            f"{ctx}\n\n"
            f"【这次说话的场景】{_scene}——{_tone}\n\n"
            f"【这次想开口的缘由】{goal}。"
            "这只是驱力的描述，不是必须执行的脚本。\n\n"
            "先理解上面的信息：谁说了什么、谁做了什么，哪些是真实记录、"
            "哪些只是联想或旧背景；再像跟熟悉的人相处那样，自然决定"
            "此刻要不要说、说什么、怎么说。说出口的内容要让**看不到你"
            "屏幕的人**对得上：名词、引句、外文片段，要么带一句对方猜得"
            "着的来由或大意，要么就把「没点开/没看懂」本身当话头——单独甩"
            "一个对方无从理解的残句，等于没说。没有值得说的就只回复"
            "NO_SPEAK（别的不写），沉默是合法的回答。")

    def _debug_graph_for(self, ci) -> dict:
        """调试视图（2026-10-19）：这条话**所用的图谱**=basis + 全部热节点。

        与 render_cognitive_state 的切片同一套取数规则（basis[:8] 打头，
        补 declarative 且 act≥0.3 的热节点降序补足，合计 ≤12；边在这批
        节点内部连），并给每个节点标 role=basis|hot——12:47/16:33 两次
        "话与 basis 对不上"的错位，以后在气泡里直接可见：登记的和语言层
        实际读到的材料一并摊开。纯只读；异常返回 None，降级为无图。"""
        try:
            ea = ci.extra_attrs or {}
            basis = [str(b) for b in (ea.get("basis") or [])][:8]
            with self.kg._lock:
                hot = sorted(
                    ((float(getattr(n, "activation", 0.0) or 0.0),
                      str(n.id)) for n in self.kg.nodes.values()
                     if str(getattr(n, "label", "") or "").startswith(
                         "declarative")
                     and not is_modulator_node(n)
                     and not is_content_scaffold(n)
                     and not is_internal_trace(n)
                     and float(getattr(n, "activation", 0.0) or 0.0) >= 0.3),
                    key=lambda x: -x[0])
                ids = []
                for b in basis:                       # 存量旧 basis 里的
                    n = self.kg.get_node(b)            # 调制镜像/脚手架不展示
                    if n is not None and (is_modulator_node(n)
                                          or is_content_scaffold(n)):
                        continue
                    ids.append(b)
                for _a, nid in hot:
                    if len(ids) >= 12:
                        break
                    if nid not in ids:
                        ids.append(nid)
                nodes = []
                for b in ids:
                    role = "basis" if b in basis else "hot"
                    n = self.kg.get_node(b)
                    if n is None:
                        nodes.append({"id": b, "note": "已不存在",
                                      "act": 0.0, "role": role})
                        continue
                    nodes.append({
                        "id": b, "note": _state_node_note(n),
                        "act": round(float(n.activation or 0.0), 2),
                        "conf": (n.confidence if n.confidence is not None
                                 else None),
                        "created": str(getattr(n, "created", "") or ""),
                        "role": role})
                eset = set(ids)
                edges = []
                for e in self.kg.edges:
                    if len(edges) >= 12:
                        break
                    if (str(e.src) in eset and str(e.dst) in eset
                            and not (is_modulator_node(self.kg.get_node(
                                str(e.src)) or 0)
                                    or is_modulator_node(self.kg.get_node(
                                        str(e.dst)) or 0))):
                        edges.append([str(e.src), str(e.relation),
                                      str(e.dst),
                                      round(float(e.weight or 0.0), 2)])
            _scrub = redact_internal_state_names     # 展示层洗名（内部 id/
            # 机制名不进 UI；准入过滤在前，这里只是最后一道显示清洗）
            return {"ci": str(ci.id),
                    "goal": str(ea.get("reply_goal") or ""),
                    "class": str(ea.get("content_class") or ""),
                    "nodes": [dict(n, id=_scrub(n["id"])) for n in nodes],
                    "edges": [[_scrub(x) if isinstance(x, str) else x
                              for x in row] for row in edges]}
        except Exception:                             # noqa: BLE001
            return None

    # ── P5.13 经历/归因硬校验的取数与判定 ──────────────────────
    def _action_truth_lines(self) -> list:
        """她**真实做过**的事：全史非对话行动行 + 台账标题 + 脑内活动。
        复用 _life_events 这一个渲染真源（不另起一套取数，避免两套事实互相
        打脸）；scan_n 放宽到全史，因为编造恰恰常发生在近窗空的时候。"""
        try:
            return list(self._life_events(k=400, scan_n=2000) or [])
        except Exception:                             # noqa: BLE001
            return []

    def derive_self_facts(self, question, parsed_nodes=None, limit=8) -> list:
        """P5.17 S1b：按当前问题派生"与 Haru 相关的主体事实 + 认识状态"。

        只读现有源（能力节点 / 行动账本 / 用户语料 / 知识偏好 / 假设），
        不写任何存储、不改图谱/账本。每条事实带
        {text, subject, category, status, source, time, phase}。
        纪律（P5.16 §4）：
          · 不把 activation 当 confidence；
          · 不把 preference/hypothesis/knowledge 升成 experience；
          · 不把用户经历归给 Haru（subject 恒 user）；
          · 无行动记录 → unknown，绝不 known_false（没记录≠没发生）；
          · 依赖身体的动作由 has_physical_body(impossible) 派生 not_applicable，
            不靠逐个动作词黑名单。
        被动（app.py）与主动（_express）共享此函数——一份实现两路用。"""
        q = str(question or "")
        qgrams = _content_grams(q)
        for pn in (parsed_nodes or []):
            qgrams |= _content_grams(str(pn))
        quni = {c for c in q if '一' <= c <= '鿿'
                and c not in _GENERIC_GRAM_CHARS}
        for pn in (parsed_nodes or []):
            quni |= {c for c in str(pn) if '一' <= c <= '鿿'
                     and c not in _GENERIC_GRAM_CHARS}
        if not qgrams and not quni:
            return []

        def _rel(text):
            t = str(text)
            tg = _grams(t)
            if tg and qgrams:
                ov = len(qgrams & tg) / max(1, len(qgrams))
                if ov >= 0.2:
                    return ov
            # 单字兜底：短问句剥完二元组可能什么都不剩（"吃"是单字）
            tc = {c for c in t if '一' <= c <= '鿿'
                  and c not in _GENERIC_GRAM_CHARS}
            if quni and tc:
                return len(quni & tc) / max(1, len(quni))
            return 0.0

        out, seen = [], []

        def push(text, subject, category, status, source, time="", phase=""):
            key = "".join(str(text).split())
            if not text or key in seen or len(out) >= limit:
                return
            seen.append(key)
            out.append({"text": str(text)[:160], "subject": subject,
                        "category": category, "status": status, "source": source,
                        "time": time, "phase": phase})

        # ① 主体属性/能力（图内 type=capability，含 has_physical_body）
        try:
            with self.kg._lock:
                caps = [n for n in self.kg.nodes.values()
                        if str((n.extra_attrs or {}).get("type") or "")
                        == "capability"]
            for n in caps:
                ea = n.extra_attrs or {}
                hay = " ".join([str(n.id), str(ea.get("description") or ""),
                                " ".join(str(a) for a in (ea.get("aliases") or []))])
                if _rel(hay) >= 0.2:
                    st = str(ea.get("status") or "")
                    push("能力『%s』状态=%s：%s" % (
                        ea.get("name") or n.id, st, ea.get("description") or ""),
                        "self", "capability",
                        "not_applicable" if st == "impossible" else "known_true",
                        "capability_registry")
        except Exception:                             # noqa: BLE001
            pass

        # ② 行动账本（真实经历，subject=self）—— 尊重问题的时间范围
        #    （P5.15 §4.2 时间状态：今天/昨天/刚才；14:11 实锤：旧记录被
        #    答成"今天玩了"——范围内无记录时绝不把更早的冒充成今天）
        import time as _tt
        import re as _r2
        _qscope = ""
        for _w, _lab in (("今天", "today"), ("今日", "today"),
                         ("昨天", "yesterday"), ("前天", "daybefore"),
                         ("刚才", "recent"), ("刚刚", "recent")):
            if _w in q:
                _qscope = _lab
                break
        _now = _tt.localtime()

        def _ln_scope_hit(ln):
            m = _r2.search(r"(\d{1,2})-(\d{1,2})", str(ln))
            if not m or not _qscope:
                return True                 # 无日期/无范围词：不武断排除
            mo, dy = int(m.group(1)), int(m.group(2))
            _off = {"today": 0, "yesterday": 1, "daybefore": 2,
                    "recent": 0}.get(_qscope)
            if _off is None:
                return True
            t = _tt.localtime(_tt.time() - _off * 86400)
            return mo == t.tm_mon and dy == t.tm_mday

        act_hit = False
        act_earlier = None
        try:
            for ln in self._action_truth_lines():
                if _rel(ln) < 0.25:
                    continue
                if not _ln_scope_hit(ln):
                    if act_earlier is None:
                        act_earlier = ln
                    continue
                # P5.18：主动路径的 basis 没有时间词，旧记录若不标注，
                # 模型会把 10-17 的牌局说成"刚才在复盘"（20:43 实锤）。
                push("行动记录：%s%s" % (
                    ln, "" if _line_is_today(ln)
                    else "（更早的记录，不是今天/刚才做的事）"),
                     "self", "experience", "known_true", "action_ledger")
                act_hit = True
                if len(out) >= limit:
                    break
        except Exception:                             # noqa: BLE001
            pass
        # 有时间范围、范围内无记录、但有更早记录 → unknown（旧记录≠今天）
        if _qscope and not act_hit and act_earlier is not None:
            _wlab = {"today": "今天", "yesterday": "昨天",
                     "daybefore": "前天", "recent": "刚才"}.get(_qscope, "该时段")
            push("『%s』没有相关行动记录；最近一次是更早的（%s）——"
                 "不能把更早的当成%s做过" % (_wlab, str(act_earlier)[:16], _wlab),
                 "self", "experience", "unknown", "action_ledger")

        # ③ 用户语料（用户经历，subject=user，绝不归 self）
        try:
            if self.chat_log:
                for e in (self.chat_log.recent(n=200) or []):
                    ui = str((e or {}).get("user_input") or "")
                    if not ui or ui.startswith(("(主动)", "(FAS")):
                        continue
                    if _rel(ui) >= 0.3:
                        push("用户说过：%s" % ui, "user", "user_report",
                             "known_true", "chat_log")
                        if len(out) >= limit:
                            break
        except Exception:                             # noqa: BLE001
            pass

        # ④ 知识/偏好/假设（语义命中，绝不标成 experience）
        try:
            emb = getattr(self, "_emb_mgr", None)
            cand = []
            if emb is not None and emb.ready():
                for h in emb.search(q, top_k=8, min_similarity=0.4):
                    n = self.kg.nodes.get(h.get("node_id"))
                    if n is not None:
                        cand.append(n)
            else:
                # emb 未就绪：图内扫描（限 declarative/preference/belief/hypothesis）
                with self.kg._lock:
                    for n in self.kg.nodes.values():
                        ea0 = n.extra_attrs or {}
                        ty0 = str(ea0.get("type") or "")
                        if ty0 in ("preference", "belief", "hypothesis") or \
                                str(n.label or "").startswith("declarative"):
                            if _rel(f"{n.id} {ea0.get('text') or ''}") >= 0.3:
                                cand.append(n)
            for n in cand:
                ea = n.extra_attrs or {}
                ty = str(ea.get("type") or "")
                if ty == "capability":
                    continue                          # ① 已处理
                txt = str(ea.get("text") or ea.get("content") or n.id)
                if ty == "hypothesis":
                    push("待验证联想：%s" % txt, "self", "hypothesis",
                         "hypothesis", "graph")
                elif ty in ("preference", "belief"):
                    push("我知道/感兴趣的：%s（≠我做过）" % txt, "self",
                         "knowledge", "known_true", "self_model")
                elif str(n.label or "").startswith("declarative"):
                    push("我知道的：%s（知识，非亲身经历）" % txt, "self",
                         "knowledge", "known_true", "graph")
                if len(out) >= limit:
                    break
        except Exception:                             # noqa: BLE001
            pass

        # ⑤ 有相关兴趣/知识命中、却无行动记录 → 补一条 unknown（非 known_false）
        has_interest = any(f["category"] == "knowledge" for f in out)
        if not act_hit and has_interest:
            push("对相关话题我有兴趣/了解，但没有'做过'的行动记录——"
                 "兴趣≠经历：可如实说没记录、可推测，但别当成做过",
                 "self", "experience", "unknown", "action_ledger")

        return out

    def _user_truth_lines(self, lookback_s: float = None) -> list:
        """用户真实说过的原话（近 lookback 窗）。主动话语与系统占位不算。"""
        if not self.chat_log:
            return []
        win = float(lookback_s if lookback_s is not None
                    else self.cfg.get("grounding_user_lookback_s", 259200))
        import datetime as _dt
        cutoff = time.time() - win
        out = []
        try:
            for e in (self.chat_log.recent(n=200) or []):
                ui = str((e or {}).get("user_input") or "")
                if not ui or ui.startswith(("(主动)", "(FAS")):
                    continue
                ts = str(e.get("time") or "")
                keep = True
                if ts:
                    try:
                        keep = _dt.datetime.fromisoformat(
                            ts).timestamp() >= cutoff
                    except ValueError:
                        keep = False          # 解析不了的旧格式不充当"证据在场"
                if keep:
                    out.append(ui)
        except Exception:                       # noqa: BLE001
            return []
        return out

    def _grounding_hit(self, text: str):
        """返回 (flag, 命中句) 或 None。判据全部按语言面，零主题特判：
        ① 第二人称言语归因：引号内容必须在用户原话里字面存在；无引号且
           窗口内用户根本没说话 → 无从归因（主动话语的常态，精度 100%）。
        ② 正向经历声明（V+了/过/完）：句内每个外文词都要在真实行动行里
           命中；无外文词时要求与单条真实记录的字面复用率达标。
        ③ 负向经历声明（"没玩过X/什么都没做"）：只有当真实记录里**确有**
           可对应条目时才判矛盾——账本没登记时不说"没做过"也不说"做过"，
           与事实底段的边界措辞一致（不越权断言未采集的活动）。
        失败即弃权（不投递、不废弃 CI），同一念头累计命中到位才废弃止损。"""
        thr = float(self.cfg.get("grounding_overlap", 0.30))
        ming = int(self.cfg.get("grounding_min_grams", 3))
        if not bool(self.cfg.get("grounding_gate_enabled", True)):
            return None
        sents = [s.strip() for s in re.split(r"[。！？!?…；;\n]", str(text or ""))
                 if s and s.strip()]
        if not sents:
            return None
        acts = self._action_truth_lines()
        users = self._user_truth_lines()
        for s in sents:
            flag = _grounding_sentence_hit(s, acts, users, thr, ming)
            if flag:
                return (flag, s)
        return None

    def strip_ungrounded_sentences(self, text: str) -> str:
        """被动回合用（回答不静默）：**逐句剔除**无据的经历/归因句，其余原样
        保留。主动路径可以整条弃权，回答不能——用户问了就必须答。
        护栏：① 同一套判据（零特判、零新 LLM 调用）；② 剔完只剩残句
        （<8 字）就按原样返回，宁留可疑也不把答复吞掉；③ 开关关闭=原样返回。"""
        if not bool(self.cfg.get("grounding_gate_enabled", True)) or not text:
            return text
        thr = float(self.cfg.get("grounding_overlap", 0.30))
        ming = int(self.cfg.get("grounding_min_grams", 3))
        acts = self._action_truth_lines()
        users = self._user_truth_lines()
        # 保留标点原样切分：只丢被判无据的那几句，句读不动
        parts = re.split(r"([。！？!?…；;\n])", str(text))
        kept, dropped = [], []
        _env_on = bool(self.cfg.get("env_grounding_enabled", True))
        for i in range(0, len(parts), 2):
            s = parts[i]
            punct = parts[i + 1] if i + 1 < len(parts) else ""
            if s.strip() and _grounding_sentence_hit(s.strip(), acts, users,
                                                     thr, ming):
                dropped.append(s.strip()[:40])
                continue
            # P5.19 min1 第二遍：经历域无命中后再查环境断言（同一函数
            # 同一次调用，被动/主动共用同一 ENV 判据——杜绝两套标准）
            if s.strip() and _env_on:
                _ek = _env_claims_sentence(s.strip())
                if _ek and not _env_evidence_ok(self.kg, _ek):
                    dropped.append("ENV:" + s.strip()[:36])
                    try:
                        import fas_log
                        fas_log.get_logger(fas_log.COGNITION).info(
                            "reply_gate", "env_grounding_strip",
                            outcome="env_grounding_strip",
                            kinds=",".join(sorted(_ek)),
                            sentence=s.strip()[:60])
                    except Exception:                # noqa: BLE001
                        pass
                    continue
            kept.append(s + punct)
        if not dropped:
            return text
        cleaned = "".join(kept).strip()
        try:
            import fas_log
            fas_log.get_logger(fas_log.COGNITION).info(
                "reply_gate", "grounding_strip",
                outcome="grounding_strip", dropped=len(dropped),
                sentences=" | ".join(dropped))
        except Exception:                            # noqa: BLE001
            pass
        if len(cleaned) < 8:      # 剔完没法成句 → 原样返回（答复优先于完美）
            return text
        return cleaned

    def _register_veto_fp(self, fp):
        """P5.11 P-b：记录"这份材料的生成结果是弃权"（回声/残句/沉默）。
        仅内存、封顶 16 条、进程重启即清——短期守卫，不是缓存系统。"""
        try:
            d = getattr(self, "_veto_fps", None)
            if d is None:
                d = self._veto_fps = {}
            d[fp] = time.time()
            if len(d) > 16:
                for k in sorted(d, key=lambda x: d[x])[:-16]:
                    d.pop(k, None)
        except Exception:                            # noqa: BLE001
            pass

    def _register_fail_fp(self, fp):
        """P5.12 §2.2：记录"这份材料的**调用**失败了"（网络/供应商/熔断）。
        与弃权分家——弃权=内容判定不用说，失败=根本没拿到判定材料。
        同指纹连败按指数退避（base×2^(n-1)，封顶 fail_max_s），供应商恢复
        后窗口自然到期即重新评估；不删 CI、不改投递状态、不盖 expressed。"""
        try:
            d = getattr(self, "_fail_fps", None)
            if d is None:
                d = self._fail_fps = {}
            _prev = d.get(fp)
            _n = int((_prev or (0, 0))[1]) + 1
            d[fp] = (time.time(), _n)
            if len(d) > 16:
                for k in sorted(d, key=lambda x: d[x][0])[:-16]:
                    d.pop(k, None)
            return _n
        except Exception:                            # noqa: BLE001
            return 1

    def _fail_fp_pause(self, fp):
        """返回该材料因调用失败还需等待的秒数（0=可以再试）。"""
        try:
            d = getattr(self, "_fail_fps", None) or {}
            ent = d.get(fp)
            if not ent:
                return 0.0
            _cfg = self.config or {}
            base = float(_cfg.get("expression_provider_fail_window_s", 60))
            cap = float(_cfg.get("expression_provider_fail_max_s", 1800))
            _ts, _n = ent
            win = min(cap, base * (2 ** max(0, int(_n) - 1)))
            return max(0.0, win - (time.time() - _ts))
        except Exception:                            # noqa: BLE001
            return 0.0

    def _express(self, ci):
        from langchain_core.prompts import ChatPromptTemplate
        if getattr(self, "llm_budget", None) is not None:
            if not self.llm_budget.can_call("language"):
                logger.info("[LLMBudget] 主动表达语言预算不足，降级为不表达（CI 保持）")
                return False
            self.llm_budget.register("language", tokens=200)
        # 模板文本经语言注入面取（CognitiveLanguageAccess.system_prompt，
        # 2026-10 两仓拆分：认知模块不再直接 import 陪伴侧 prompt_templates；
        # system_prompt 缺席=遗留环境，回退旧直连，逐字等价）。
        _sp = getattr(self.nlp, "system_prompt", None)
        # 2026-10-16 主动表达重构（同日二次修订）：状态切片之外必须带
        # **原始事实层**——近期对话原文（谁说的）与真实行动记录（谁做的）。
        # 只给节点名时，语言层会把共现拼成独白、把她的游戏进度说成用户
        # 的经历（00:21/19:57 实锤）：图谱是组织形式，不是事实的替代品。
        _raw = self._raw_dialog()
        # P5.14 S2：场景即情境——场景在此一次判定，立场读数随场景缩放，
        # 与材料（render）和缘由（build_proactive_user）共用同一判定。
        # 防御：宿主缺 _stance_readout（测试桩）时零读数回退。
        _scene, _tone = scene_for_ci(ci, _raw, self.kg)
        _sr_fn = getattr(self, "_stance_readout", None)
        if callable(_sr_fn):
            _stance = _sr_fn(_scene)
        else:
            _stance = {"one_thing": 0.0, "observe_first": False,
                       "silence_prior": 0.0, "stances": {}}
        # 独立开关 stance_material_enabled：关闭时材料组织字段归零
        # （沉默先验由 stance_silence_enabled 单独控制，互不影响）。
        if not (getattr(self, "config", None) or {}).get(
                "stance_material_enabled", True):
            _stance = {"one_thing": 0.0, "observe_first": False,
                       "silence_prior": _stance.get("silence_prior", 0.0),
                       "stances": _stance.get("stances", {})}
        # P5.14 语气桥：先天性向范例（独立开关 voice_bridge_enabled；
        # 音色节点从图里来、非 chat_log、非歌词；关掉即完全不注入）
        if (getattr(self, "config", None) or {}).get(
                "voice_bridge_enabled", True):
            _vf_fn = getattr(self, "_voice_readout", None)
            _voice_lines = _vf_fn() if callable(_vf_fn) else []
        else:
            _voice_lines = []
        # P5.17 S2：主体事实与认识状态（主动与被动共用 derive_self_facts；
        # 以本念头 basis 为"问题"检索，防止主动把兴趣/知识编成亲身经历）
        try:
            _basis = [str(b) for b in
                      ((ci.extra_attrs or {}).get("basis") or [])][:6]
            _self_facts = (self.derive_self_facts(" ".join(_basis), _basis)
                           if _basis else [])
        except Exception:                            # noqa: BLE001
            _self_facts = []
        # P5.14b M2：情绪提示回忆——只在主动表达窗内生效（被动 L1/L2
        # 不经此路=普通对话不强行诗意）。无过线主导情绪/无旧事→None，
        # 该素材段整体自然消失（§6"联想可以不输出"从源头就让可不输出
        # 的东西更少占位）。
        _ecued = None
        try:
            _ecued = emotion_cued_recall(
                self.kg, self.cfg, time.time(),
                limit=int((self.cfg or {}).get("emotion_cued_limit", 2)))
        except Exception:                            # noqa: BLE001
            _ecued = None
        # P5.14b 观测：情绪回忆素材是否进入本拍主动表达窗（是否最终
        # 说出口，由既有 expression_eval verdict 结构记录，不重复落账）
        if _ecued:
            try:
                import fas_log as _fl
                _fl.get_logger(_fl.COGNITION).info(
                    "express_window", "emotion_cued_in_material",
                    emo=str(_ecued[0])[:24], n=len(_ecued[2]))
            except Exception:                        # noqa: BLE001
                pass
        ctx = render_cognitive_state(self.kg, ci=ci,
                                     istate=getattr(self, "internal_state",
                                                    None),
                                     said_recent=self._said_recent(),
                                     raw_dialog=_raw,
                                     life_events=self._life_events(),
                                     stance=_stance,
                                     voice_lines=_voice_lines,
                                     self_facts=_self_facts,
                                     emotion_cued=_ecued,
                                     cfg=self.cfg,
                                     # 修法A(源头对齐)：grounded_voice 关心渲染
                                     include_body=not bool((self.config or {}).get(
                                         "grounded_voice", False)))
        if _sp is not None:
            system = _sp("proactive_express")
        else:
            from prompt_templates import build_prompt
            system = build_prompt("proactive_express")
        user = self.build_proactive_user(ci, ctx, _raw)
        # ── P5.11 P-b：认知材料模糊指纹（pre-LLM 去重）──
        # 仅当上一份相同材料的结果是弃权（回声/残句/沉默）时才跳过本次
        # LLM；材料实质变化（新节点/新信息/新对话）自然换指纹照常评估。
        # 跳过不删 CI、不改认知状态，仅本拍不表达；窗口可配
        # （expression_material_dedup_window_s，默认 600s）。
        _fp = _material_fingerprint(user)
        _fpw = float((self.config or {}).get(
            "expression_material_dedup_window_s", 600))
        _vfps = getattr(self, "_veto_fps", None)
        if _vfps is None:
            _vfps = self._veto_fps = {}
        _last_vt = _vfps.get(_fp)
        if _last_vt is not None and time.time() - _last_vt < _fpw:
            logger.info("[CC] 主动表达跳过（同材料近窗已弃权）: %s", ci.id)
            return False
        # ── P5.12 §2.2：同材料近窗**调用失败**同样不重烧（与弃权分开记账，
        # 日志理由不同；窗口指数退避，供应商恢复后自然到期重评估）──
        _pause = self._fail_fp_pause(_fp)
        if _pause > 0:
            logger.info("[CC] 主动表达跳过（同材料调用失败退避中 %.0fs）: %s",
                        _pause, ci.id)
            return False
        # 逐字捕获（2026-10-17）：主动表达也是"她看到了什么"的一部分，
        # 与被动通道同一 prompt_capture.jsonl。陪伴侧观测件缺位时静默跳过。
        try:
            from nlp_processor import _capture_prompt as _cap
            _cap("proactive", system, user)
        except Exception:                            # noqa: BLE001
            pass
        try:
            # 2026-10-11 缺陷修复：human 模板误用 f-string 语法 "{input}" 而声明
            # mustache 格式——单括号不是 mustache 标签，"想法来源"（basis 证据）
            # 从未进入 prompt，LLM 每次都只凭 system 人设空谈（真实 LLM 隔离评估
            # 实锤：生成内容与触发证据零相关）。改为 mustache 转义 "{{input}}"。
            prompt = ChatPromptTemplate.from_messages(
                [("system", system), ("human", "{{input}}")],
                template_format="mustache")
            import fas_log
            with fas_log.llm_purpose("proactive_expression"):
                resp = (prompt | self.nlp.chat_llm).invoke({"input": user})
            text = (resp.content if hasattr(resp, "content") else str(resp)).strip()
            _fr = ""
            _rmd = getattr(resp, "response_metadata", None)
            if isinstance(_rmd, dict):
                _fr = str(_rmd.get("finish_reason") or "")
        except Exception as e:
            # ── P5.12 §2.2：调用失败 ≠ 表达弃权 ──
            # 失败不写 expressed/delivered、不废弃 CI（念头留着），只给这份
            # 材料挂指数退避闸；供应商恢复后窗口到期自然重评估。
            _n = self._register_fail_fp(_fp)
            _cls = "circuit_paused" if type(e).__name__ == "ProactivePausedError" \
                else ("provider_denied" if ("403" in str(e) or "AccessDenied" in str(e))
                      else "call_failed")
            logger.warning("[CC] 主动表达调用失败(%s，第%d次，材料退避中): %s | %s",
                           _cls, _n, ci.id, str(e)[:120])
            try:
                import fas_log
                fas_log.get_logger(fas_log.COGNITION).info(
                    "express_eval", f"{ci.id} defer reason=llm_{_cls}",
                    ci=str(ci.id), verdict="defer", reason=f"llm_{_cls}",
                    fail_streak=_n, kind=str((ci.extra_attrs or {}).get("kind")))
            except Exception:                        # noqa: BLE001
                pass
            return False
        if not text:
            # 空返回：调用通了但没拿到可用文本 → 与失败同类处理（退避），
            # 不算弃权（否则同材料每拍空转重烧）。
            self._register_fail_fp(_fp)
            logger.warning("[CC] 主动表达空返回（材料退避中）: %s", ci.id)
            return False
        # ── 修①·残句硬闸（2026-10-26 半句"…现在倒是彻底"照投实锤）──
        # 结构确凿没说完（停在悬垂尾）或被 max-token 截断 → 这一拍弃权，
        # 念头留账下一拍重建。语义层"裸形容词半截念头"不强拦（见函数注
        # 释），交句式回声闸兜底。CI 不废弃（区别于回声/幻觉），仅本轮不
        # 说——残句重试成本低，不该因此丢掉整条表达意图。
        if _fr == "length" or _is_unclosed_truncation(text):
            self._register_veto_fp(_fp)              # P5.11 P-b
            ci.extra_attrs.setdefault("truncation_retries", 0)
            ci.extra_attrs["truncation_retries"] += 1
            ci.extra_attrs["last_change_ts"] = time.time()
            logger.info(
                "[CC] 主动表达弃权（残句未闭合%s）: %s | %s",
                "=长度截断" if _fr == "length" else "", ci.id, text[:60])
            return False
        if int(ci.extra_attrs.get("truncation_retries") or 0) >= 3:
            # 连续三次都生成残句 → 这条念头判定不可表达，废弃止损（防每拍
            # 白烧 LLM），与回声/幻觉同走 DISCARDED 终态。
            with self.kg._lock:
                _ea = ci.extra_attrs
                _ea["status"] = ST_DISCARDED
                _ea["last_change_ts"] = time.time()
                _ea["truncation_flag"] = "repeated_unclosed"
                self._evo.note_node_updated(ci.id, {"status": ST_DISCARDED})
            logger.warning("[CC] 主动表达废弃（连续残句≥3）: %s | %s",
                           ci.id, text[:60])
            return False
        # 硬闸（2026-10-17 建档，2026-10-19 升级）：LLM 逐字复述她说过的
        # 话 → 按沉默处理。两处旧缺口：①只比全文相等——开头两句整句复用、
        # 后文接新话的"半回声"全数漏网（10:04→10:38 实锤）；②材料窗 30min
        # ——隔 34 分钟的复用恰好越窗。现在拿**无时限账本**（_spoken_ledger）
        # 比：全文相等，或任一 ≥10 字的句子是旧话的字面子串，即判回声。
        # 短的应答填充（"嗯有道理"级）不参与，日常接话的重复语气不算复读。
        _norm = lambda s: "".join(ch for ch in str(s) if ch.isalnum())
        _ledger = self._spoken_ledger()
        _nt = _norm(text)
        _echo_whole = bool(_nt) and any(_norm(sp) == _nt
                                        for _ts, sp in _ledger)
        _echo_sent = False
        if not _echo_whole:
            for _sent in re.split(r"[。！？!?；;，,\n]+", str(text)):
                _ns = _norm(_sent)
                if len(_ns) >= 10 and any(_ns in _norm(sp)
                                          for _ts, sp in _ledger):
                    _echo_sent = True
                    break
        if _echo_whole or _echo_sent or _echo_similarity_hit(text, _ledger):
            self._register_veto_fp(_fp)              # P5.11 P-b
            with self.kg._lock:
                _ea = ci.extra_attrs
                # 幽灵债务销账（2026-11-01 实锤）：就绪承诺的交付文本逐字
                # 命中无时限话语账本 = 内容历史上真说过（当年送达、回执
                # 丢失）。只认字面命中（整段/整句）；句式近似不结算（不
                # 诚实）。open/working 永不在此销账（保留 2026-10-31 P3
                # 回声结算移除的红线）。否则门每 30s 复活→重生成→再拦，
                # 无限白烧 LLM。
                if (_echo_whole or _echo_sent) \
                        and str(_ea.get("kind") or "") == "commitment" \
                        and _ea.get("cstate") == "ready":
                    _ea["cstate"] = "delivered"
                    _ea["delivered_at"] = now_str()
                    _ea["delivery_note"] = ("echo_settle: 交付文本已在话语"
                                            "账本（历史送达，回执丢失）")
                    logger.info("[Commit] 回声销账: %s (cstate=delivered)",
                                ci.id)
                _ea["status"] = ST_DISCARDED
                _ea["last_change_ts"] = time.time()
                self._evo.note_node_updated(ci.id, {"status": ST_DISCARDED})
            logger.info(
                "[CC] 主动表达弃权（回声，%s复用旧话）: %s",
                "整段" if _echo_whole else ("整句" if _echo_sent
                                            else "句式近似"), ci.id)
            return False
        # NO_SPEAK 哨兵：想法来源没有具体话题时诚实沉默。CI 直接终态
        # （discarded 不再被节拍重试，否则每 10s 白烧一次 LLM），零投递。
        if "NO_SPEAK" in text.upper() and len(text) <= 24:
            self._register_veto_fp(_fp)              # P5.11 P-b
            with self.kg._lock:
                _ea = ci.extra_attrs
                _ea["status"] = ST_DISCARDED
                _ea["last_change_ts"] = time.time()
                self._evo.note_node_updated(ci.id, {"status": ST_DISCARDED})
            logger.info(f"[CC] 主动表达沉默（来源无具体话题）: {ci.id}")
            try:
                import fas_log
                fas_log.get_logger(fas_log.COGNITION).info(
                    "express_output", f"{ci.id} no_speak",
                    ci=ci.id, outcome="no_speak")
            except Exception:                        # noqa: BLE001
                pass
            return False
        # ── 感知声明硬校验（2026-10-26 幻觉 + 2026-10-29 模态分家实修）──
        # 生成文本声称目击/听到，按**每个被声称的模态各自**去要证据：
        # 听觉声明（"那声音/听起来"）必须有耳闻记录，不能拿屏幕视觉充数。
        # 任一被 claim 的模态无对应证据 → 判幻觉，CI 直接废弃、不投递。
        _pc = _claims_perception(text)
        if _pc and not all(_has_recent_sensory_evidence(self.kg, m) for m in _pc):
            with self.kg._lock:
                _ea = ci.extra_attrs
                _ea["status"] = ST_DISCARDED
                _ea["last_change_ts"] = time.time()
                _ea["hallucination_flag"] = "perception_claim_no_evidence"
                self._evo.note_node_updated(ci.id, {"status": ST_DISCARDED})
            logger.warning(
                "[CC] 感知声明无感官证据 → 废弃（幻觉拦截）: %s | %s",
                ci.id, text[:60])
            return False
        # ── 经历/归因硬校验（P5.13 2026-11-02 实锤）───────────────
        # "把没做过的事说成做了 / 把做过的事说成没做 / 把自己想过的词说成
        # 你说过"。prompt 侧事实底已反复加固仍失守，这里改在**出口**对已有
        # 账本核验。命中先弃权（不投递、不废弃 CI：念头本身可能是有价值的，
        # 只是这一次的组织方式不诚实），同材料按 P-b 指纹跳过不再重烧；
        # 同一念头累计命中到位才废弃止损，防每拍重烧 LLM。
        _gh = self._grounding_hit(text)
        if _gh is not None:
            _gflag, _gsent = _gh
            _ea = ci.extra_attrs
            _gn = int(_ea.get("grounding_miss") or 0) + 1
            _ea["grounding_miss"] = _gn
            _ea["last_change_ts"] = time.time()
            self._last_express_ts = time.time()
            _gcap = int(self.cfg.get("grounding_miss_max", 3))
            if _gn >= _gcap:
                with self.kg._lock:
                    _ea["status"] = ST_DISCARDED
                    _ea["hallucination_flag"] = _gflag
                    self._evo.note_node_updated(ci.id,
                                                {"status": ST_DISCARDED})
                logger.warning(
                    "[CC] 无据经历/归因第%d次 → 废弃（幻觉拦截）: %s | %s | %s",
                    _gn, ci.id, _gflag, _gsent[:48])
            else:
                self._register_veto_fp(_fp)
                logger.warning(
                    "[CC] 主动表达弃权（%s，无据句：%s）: %s | %s",
                    _gflag, _gsent[:40], ci.id, text[:48])
            try:
                import fas_log
                fas_log.get_logger(fas_log.COGNITION).info(
                    "express_gate", f"{ci.id} grounding_veto",
                    ci=ci.id, outcome="grounding_veto", flag=_gflag,
                    miss=_gn, sentence=_gsent[:60])
            except Exception:                        # noqa: BLE001
                pass
            return False
        # ── 念头级语义去重（2026-10-28 反刍根修）─────────────────
        # 这句与近期已说念头语义雷同且无新证据 → 换皮复读，这一拍沉默。
        # 前几次只暂缓（念头留着，若之后真带新料可再说），连续命中到位则
        # 废弃止损（防每拍重烧 LLM）。有价值的新联想走不到这里（_has_new_
        # evidence 已放行），去重不误杀探索。
        _rep = self._semantic_repeat_hit(ci, text, now=time.time())
        if _rep is not None:
            _ea = ci.extra_attrs
            _rc = int(_ea.get("semantic_repeat_hits") or 0) + 1
            _ea["semantic_repeat_hits"] = _rc
            _ea["last_change_ts"] = time.time()
            # 丙·密度：判为反刍时，把这条"没说出口的话"仍计入表达冷却 floor
            # （复用 inhibition_cooldown_s）——连续反刍会自动拉开主动输出间隔，
            # 而不是每拍重生成。不触小时硬限额、不压带新证据的正常自主。
            self._last_express_ts = time.time()
            _cap = int(self.cfg.get("semantic_repeat_max", 2))
            if _rc >= _cap:
                with self.kg._lock:
                    _ea["status"] = ST_DISCARDED
                    _ea["rumination_flag"] = "semantic_repeat"
                    self._evo.note_node_updated(ci.id, {"status": ST_DISCARDED})
                logger.info("[CC] 主动表达废弃（同一念头反刍%d次，相似%.2f）: %s | %s",
                            _rc, _rep, ci.id, text[:48])
            else:
                self._register_veto_fp(_fp)          # P5.12：暂缓也是弃权，同材料近窗不重烧
                logger.info("[CC] 主动表达弃权（念头级语义重复，无新证据，暂缓+冷却）: %s | 相似%.2f | %s",
                            ci.id, _rep, text[:48])
            return False

        # ── 命题级 told 落账（P1/P5 修复）：在文本定稿后盖 told ──
        # 此前 stamp_told 只在 note_delivery（行动层回执）里调用——
        # 但主动表达通过 channels 直接投递，不走行动层 → note_delivery
        # 不触发 → told 永远不写 → P1 闸永远判 news → 同话题无限重复。
        # 修：文本定稿后立即盖 told（即使投递失败，内容已定稿不应原样重说）。
        try:
            import comm_state as _cs
            _pairs_told = []
            _cea_tmp = ci.extra_attrs or {}
            for _b in (_cea_tmp.get("basis") or []):
                _bn = self.kg.nodes.get(str(_b))
                if _bn is not None:
                    _pt = _cs.prop_text(_bn)
                    if _pt:
                        _pairs_told.append((str(_b), _pt))
            _mt = _cs.matched_propositions(_pairs_told, text)
            if _mt:
                _cs.stamp_told(self.kg.nodes.get, ci, _mt, ci.id,
                               time.time(),
                               act_type=str(_cea_tmp.get("act_type")
                                             or "statement"))
        except Exception:                            # noqa: BLE001
            logger.debug("[CC] told 落账跳过", exc_info=True)

        # 输出侧机制名清洗（10-21 实修）：输入替换表只保证"模型没见过原名"，
        # 拦不住模型从语料先验里自带 CENetwork/DMN 这类术语回抛给用户
        # （15:22 气泡"说到 CENetwork"实锤）。投递前把原文按同一张表反向
        # 洗一遍：只做机械改名，不删句、不改判断，账本/缓冲/投递同一文本。
        text = redact_internal_state_names(text)

        # ── 归属核验（2026-10-29 编造根因·主动话语侧，污染后续语境的源头）──
        # 她**准备说出口**的话里若出现"你说X"引语，而 X 在任何真实用户话语
        # （chat_log 非主动行 + 图谱 话语_ 节点原文）里都找不到字面出处 →
        # 该句不投递、不落账——否则假归属进了 chat_log，下一轮又被当成语境
        # 复述，错误自我传播。与回答路径共用 speech_provenance 同一条闸；
        # 出处池**只含 ta 的话**，她自己的历史回复绝不进池（防自我验证）。
        try:
            from speech_provenance import (strip_unsupported_user_quotes,
                                           build_user_evidence_pool)
            _clean = strip_unsupported_user_quotes(
                text, build_user_evidence_pool(self.chat_log, self.kg),
                branch="cc_express", log=logger)
            if _clean.strip() != text.strip():
                if not _clean.strip():
                    self._register_veto_fp(_fp)      # P5.12：弃权点补登记（防同材料重烧）
                    logger.info("[CC] 主动表达弃权（整条都是无出处的用户归属引语）: %s | %s",
                                ci.id, text[:60])
                    return False
                text = _clean
        except Exception as _pve:                    # noqa: BLE001
            logger.debug("[CC] 归属核验跳过: %r", _pve)

        # ── P5.19 min1：当前环境断言对勘（ENV_NOW 闸）──────────
        # 2026-11-05 风事件实锤：无感官源的"风在东南30米/树梢正吹"
        # 类现在时环境断言从所有既有防线射程外溜出并自我续写。
        # 动作与 G1/G4 同族：命中先逐句剔除；剔空/残句→整条弃权
        # （不投递、登记 veto 指纹，念头留在账上）。hedge/疑问/
        # 回忆形态不拦——拦的是"冒充观察的断言"，不是环境话题。
        if bool(self.cfg.get("env_grounding_enabled", True)):
            try:
                _ekinds = _claims_environment(text)
                if _ekinds and not _env_evidence_ok(self.kg, _ekinds):
                    _eclean, _edrop = _env_strip(text, self.kg, True)
                    if _edrop:
                        logger.warning(
                            "[CC] 环境断言无感官证据 → %s: %s | %s",
                            "弃权" if len(_eclean.strip()) < 8 else "剔除",
                            ci.id,
                            " || ".join("%s(%s)" % d for d in _edrop))
                        if len(_eclean.strip()) < 8:
                            self._register_veto_fp(_fp)
                            return False
                        text = _eclean
            except Exception as _ee:                 # noqa: BLE001
                logger.debug("[CC] ENV 闸跳过: %r", _ee)

        now = time.time()
        # 定稿成功 → 清掉这份材料的失败退避记录（不留陈旧抑制）
        try:
            (getattr(self, "_fail_fps", None) or {}).pop(_fp, None)
        except Exception:                            # noqa: BLE001
            pass
        self._last_express_ts = now
        self._express_count_hour.append(now)
        with self.kg._lock:
            ea = ci.extra_attrs
            ea["status"] = ST_EXPRESSED
            ea["expressed_at"] = now_str()
            ea["expressed_at_ts"] = now
            ea["last_change_ts"] = now
            ea["expressed_text"] = text[:200]
            # 承诺回访标记（P3）：basis 含承诺结果节点 → act_type=follow_up，
            # 保留交付属性（不伪装成普通 news），note_delivery 据此销账。
            for _b3 in (ea.get("basis") or []):
                _rn4 = self.kg.nodes.get(str(_b3))
                if _rn4 is not None and ((_rn4.extra_attrs or {}).get("result_of")):
                    ea["act_type"] = "follow_up"
                    break
            self._evo.note_node_updated(ci.id, {"status": ST_EXPRESSED})
        # _stamp_shared 已移至 note_delivery 送达回执处（2026-10-24 实锤：
        # 生成即盖戳 + 投递失败 → 材料被标"已讲过"，重试/新 CI 永远被判
        # duplicate_recent，那句话永远送不出去也不许再说）。
        if self.chat_log:
            try:
                self.chat_log.record(user_input="(主动)", system_response=text,
                                     proactive=True)
            except Exception as e:
                logger.warning(f"[CC] 对话记忆写入失败: {e}")
        if getattr(self, "_save_fn", None):
            try: self._save_fn()
            except Exception as e: logger.warning(f"[CC] 落盘失败: {e}")
        self._queue.append({
            "ci_id": ci.id, "text": text,
            "basis": (ea.get("basis") or [])[:5],   # None 值键：get 的默认
            # 只在缺键时生效——脏数据下 [:5] 会炸（调试测试抓到）
            "goal": ea.get("reply_goal"),
            "illocutionary_act": ea.get("illocutionary_act"),
            "dialogue_act": ea.get("dialogue_act"),
            "expression_eval": ea.get("expression_eval"),
            "time": now_str(),
        })
        # 主动表达也是一次 FAS 表达事件（进入 Reflection Evolution 闭环）
        try:
            if self.buffer:
                self.buffer.add_expression({
                    "user_text": "",
                    "answer": text,
                    "behavior": "share",
                    "context": "情境:主动发起",
                    "context_ids": ["情境:主动发起"],
                    "topics": (ea.get("basis") or [])[:5],
                    "proactive": True,
                })
        except Exception:
            pass
        logger.info(f"[CC] 主动表达: {ci.id} → {text[:60]}")
        # 外部表达通道（如 Charon 桌面气泡）：产出即投递。放在网页 _queue
        # 之后、行动层之前——三个出口各走各的，任一故障不影响其它留痕。
        _dbg = self._debug_graph_for(ci)      # 调试：这条话所用的图谱
        for ch in self.channels:
            try:
                from fas.contracts import Utterance
                _refs = {"ci_id": ci.id, "act": ea.get("dialogue_act"),
                         "scene": ea.get("scene")}
                if _dbg:
                    _refs["graph"] = _dbg
                ch.deliver(Utterance(text=text, origin="proactive",
                                     refs=_refs))
            except Exception as _ce:                 # noqa: BLE001
                logger.debug(f"[CC] 表达通道 {getattr(ch, 'name', '?')} "
                             f"投递异常（不影响表达留痕）: {_ce}")
        # B5/§5：话要有嘴——产出的句子交给行动层作为 communicate 动作执行
        # （过 propose 守卫/调度/结算回执），不绕过通道层直接 say。
        # 网页 _queue 轮询保留：同一次表达的两个出口（屏幕+世界），非双写。
        try:
            self._propose_communicate(ci, text)
        except Exception as e:
            logger.debug(f"[CC] 主动表达投递异常（不影响表达留痕）: {e}")
        return True

    # ── 主动投递（B5/§5：CI → communicate 动作 → 通道 → 真实回执）──

    def _propose_communicate(self, ci, text, note=None):
        """把已表达的话提交为 communicate 动作。

        关键时序：**先**把 action_id 写进 CI.delivery.pending，**再** propose
        ——同步执行的 communicate 会在 propose 调用栈内完成结算并回调
        note_delivery；顺序反了回执就找不到这个 CI（假丢失）。
        被拒（忙/内核守卫）→ pending_retry，≥retry_min_s 后由
        _retry_pending_delivery 一次性再试；不是插队，是一次执行机会。
        """
        import uuid
        am = getattr(self, "action_manager", None)
        aid = f"act_{uuid.uuid4().hex[:8]}"
        with self.kg._lock:
            ea = ci.extra_attrs
            prev_att = int((ea.get("delivery") or {}).get("attempts", 0))
            ea["delivery"] = {"status": "pending", "action_id": aid,
                              "proposed_at": now_str(), "attempts": prev_att + 1}
        if am is None:
            with self.kg._lock:
                ci.extra_attrs["delivery"] = {
                    "status": "no_action_manager", "action_id": aid,
                    "proposed_at": now_str(), "attempts": prev_att + 1}
            return False
        reason = [ci.id] + ([str(note)] if note else [])
        spec = {"action_type": "communicate", "target": "用户",
                "action_id": aid, "params": {"text": str(text)[:120]},
                "motivation": "self_expression", "priority": 0.55,
                "reason": reason}
        try:
            res = am.propose(spec, source="cognition") or {}
        except Exception as e:
            res = {"started": False, "queued": False, "reason": str(e)[:100]}
        accepted = bool(res.get("started") or res.get("queued"))
        if not accepted:
            rc = float((self._loop_cfg.get("delivery") or {})
                       .get("retry_min_s", 60.0))
            with self.kg._lock:
                ea = ci.extra_attrs
                d = dict(ea.get("delivery") or {})
                d.update({"status": "pending_retry",
                          "retry_after": time.time() + rc,
                          "reason": str(res.get("reason") or "")[:120]})
                ea["delivery"] = d
            import fas_log
            fas_log.get_logger(fas_log.COMMUNICATION).info(
                "delivery_deferred", "主动表达被排队/守卫拒绝，延后一次再试",
                ci_id=ci.id, action_id=aid,
                reason=str(res.get("reason") or "")[:120])
        return accepted

    def note_delivery(self, action_id, result, success):
        """行动层结算回执（由 action_system._settle 经 self.cc 回调）。

        只认领 delivery.action_id 匹配且仍在 pending 的 CI——其余动作
        过一遍就返回。送达与否**只认回执**：没有回执就一直 pending，
        绝不自判"说了"。"""
        if not action_id:
            return False
        hit = None
        _ring_data = None
        with self.kg._lock:
            for n in self.kg.nodes.values():
                ea = n.extra_attrs or {}
                if ea.get("type") not in self._INTENTION_TYPES:
                    continue
                d = ea.get("delivery") or {}
                if d.get("action_id") == action_id                         and d.get("status") == "pending":
                    d["status"] = "delivered" if success else "say_failed"
                    d["settled_at"] = now_str()
                    d["success"] = bool(success)
                    d["detail"] = str((result or {}).get("result")
                                      or (result or {}).get("detail") or "")[:120]
                    if not success:
                        d["reason"] = str((result or {}).get("reason")
                                          or "")[:120]
                        # 通道暂时故障（桥未连≠社交拒绝）→ 延后重投
                        # （一次性；23:37 实锤：她头一次主动话撞上重启
                        # 窗口的 not_connected 直接死档，违背失败可恢复原则）
                        if ("not_connected" in d["reason"]
                                or "bridge" in d["reason"].lower()):
                            d["status"] = "pending_retry"
                            d["retry_after"] = time.time() + 15.0
                    else:
                        # 送达成功才盖"讲过了"戳（2026-10-24：盖戳点从生成
                        # 移到送达——失败投递不得污染材料的新鲜度）
                        self._stamp_shared(n, time.time())
                        # 命题级落账（2026-10-31 P1）：只给**实际被这句话
                        # 覆盖到**的命题盖 told（CI basis ≠ 表达内容；讲不
                        # 到的不记账）。提醒走 reminds 追加，不篡改 told 历史。
                        try:
                            import comm_state as _cs
                            _txt = str(ea.get("expressed_text") or "")
                            _pairs = []
                            for _b in (ea.get("basis") or []):
                                _n2 = self.kg.nodes.get(str(_b))
                                if _n2 is not None:
                                    _t2 = _cs.prop_text(_n2)
                                    if _t2:
                                        _pairs.append((str(_b), _t2))
                            _matched = _cs.matched_propositions(_pairs, _txt)
                            if _matched:
                                _cs.stamp_told(
                                    self.kg.nodes.get, n, _matched, n.id,
                                    time.time(),
                                    act_type=str(ea.get("act_type")
                                                 or "statement"))
                        except Exception:                        # noqa: BLE001
                            logger.debug("[CC] 命题记账跳过", exc_info=True)
                        # 承诺结算（P3/P4.2）：本次表达的 basis 携带承诺
                        # 结果节点（result_of）→ 该承诺真正 delivered
                        # （delivery_event=本表达 CI）。结果入图/生成文本
                        # 都不算交付。
                        for _b3 in (ea.get("basis") or []):
                            _rn3 = self.kg.nodes.get(str(_b3))
                            _ea3 = (_rn3.extra_attrs or {}) if _rn3 is not None else {}
                            # 认领途径 1：result_of 直指承诺
                            _ceid = _ea3.get("result_of")
                            # 认领途径 2：for_commitment 指向承诺（explorer
                            # 承诺探索的搜索/摘要节点走这条）
                            if not _ceid:
                                _ceid = _ea3.get("for_commitment")
                            if not _ceid:
                                continue
                            _cn = self.kg.nodes.get(_ceid)
                            _cea = (_cn.extra_attrs
                                    or {}) if _cn is not None else {}
                            if _cea.get("kind") == "commitment"                                     and _cea.get("cstate") in ("open", "working",
                                                               "ready"):
                                _cea["cstate"] = "delivered"
                                _cea["delivery_event"] = n.id
                                _cea["updated_at"] = now_str()
                                logger.info("[Commit] 交付结算: %s ← %s",
                                            _ceid, n.id)
                                # 交代/结果节点就是本次交付的凭证本体——
                                # 无条件盖 told（表达文本即其概括）；
                                # P1 的 matched 过滤对概括性交代天然失配
                                try:
                                    import comm_state as _cs2
                                    _cs2.stamp_told(
                                        self.kg.nodes.get, n, [_b3], n.id,
                                        time.time(),
                                        act_type=str(ea.get("act_type")
                                                     or "follow_up"))
                                except Exception:                # noqa: BLE001
                                    logger.debug("[CC] 结果命题落账跳过",
                                                 exc_info=True)
                    ea["delivery"] = d
                    hit = (n.id, ea.get("expressed_text"), d["status"])
                    break
        if _ring_data is not None and _ring_data.get("text"):
            # 锁外编码入环（嵌入是 CPU 操作，绝不持 kg 锁做）
            _vec = self._embed_text(_ring_data["text"])
            if _vec is not None:
                self._spoken_ring.append({
                    "ts": _ring_data["ts"], "vec": _vec,
                    "core": _ring_data["core"], "goal": _ring_data["goal"]})
        if hit:
            import fas_log
            fas_log.get_logger(fas_log.COMMUNICATION).info(
                "delivery_settled",
                f"{hit[2]}: {str(hit[1] or '')[:40]}",
                ci_id=hit[0], action_id=action_id, success=bool(success))
        return bool(hit)

    def _retry_pending_delivery(self):
        """pending_retry 的一次性再试（≥retry_min_s 到点才动）。

        再试仍被拒 → abandoned：不反复贴嘴（防刷屏语义），也不假装送达。"""
        now = time.time()
        due = []
        with self.kg._lock:
            for n in self.kg.nodes.values():
                ea = n.extra_attrs or {}
                if ea.get("type") not in self._INTENTION_TYPES:
                    continue
                d = ea.get("delivery") or {}
                if d.get("status") == "pending_retry" \
                        and float(d.get("retry_after", 0)) <= now \
                        and int(d.get("attempts", 1)) < 2:
                    due.append((n, str(ea.get("expressed_text") or "")))
        for n, text in due:
            if not text:
                with self.kg._lock:
                    d = dict(n.extra_attrs.get("delivery") or {})
                    d["status"] = "abandoned"
                    d["reason"] = d.get("reason") or "no_text"
                    n.extra_attrs["delivery"] = d
                continue
            try:
                self._propose_communicate(n, text, note="retry_once")
            except Exception as e:
                logger.debug(f"[CC] 投递再试异常: {e}")
            with self.kg._lock:
                d = n.extra_attrs.get("delivery") or {}
                if d.get("status") == "pending_retry":
                    d["status"] = "abandoned"   # 一次性机会，到此为止
                    n.extra_attrs["delivery"] = d
                    import fas_log
                    fas_log.get_logger(fas_log.COMMUNICATION).info(
                        "delivery_abandoned", "再试仍被拒，放弃本次投递",
                        ci_id=n.id, reason=str(d.get("reason") or "")[:120])

    # ── 论文 §3.3：离线自主思考三机制 ─────────────────────

    # ── 重新点亮（reactivation）：全图 eligible 竞争，非随机回忆 ──
    # 语义：让已衰减、暂时离开认知场的**任何普通节点**重获进入认知过程的
    # 机会——概念/情景/人物/情绪/Drive/能力/未知/MC 对象一律有资格；
    # 点亮后仍须经过正常 diffusion/竞争，不会直达意图。

    # ── 经验重放（replay）：空闲时把少量高价值经验重新接进扩散 ──
    # 定位：调度/入口层，不是第二套学习机制（experience_replay 模块注释）。
    # 本门只判断"现在是否轮到它跑"——节流/预算/零收益退避在 replay 层内；
    # 抢占由所在分支保证：对话回合整个非 busy 段不执行，动作执行中不进。

    def _replay_gate(self):
        try:
            rp = self._replay
            if rp is None:
                if not (self.cfg.get("replay") or {}).get("enabled", True):
                    return
                from experience_replay import ExperienceReplay
                rp = self._replay = ExperienceReplay(
                    self.kg, self.engine, self.cfg.get("replay") or {})
            am = self.action_manager
            if am is not None and am.busy():
                return                   # 行动优先：做事时不重放
            rp.gate(timeline=self.timeline,
                    causal=getattr(am, "causal", None))
        except Exception as e:
            logger.debug(f"[CC] 经验重放跳过: {e}")

    def _reactivate_gate(self):
        rc = (self._loop_cfg.get("reactivation") or {})
        now = time.time()
        if now - self._last_react_ts < \
                float(rc.get("min_interval_ticks", 2)) * \
                float(self.cfg["tick_seconds"]):
            return                       # cooldown 下限（防连点），非闹钟
        # 认知场过冷：当前 top-k 平均激活不足以维持多样火种
        temp = self._field_temperature()
        if temp is None:
            # L1-DGR-05:温度探测失败,本拍跳过冷场判定
            import logging
            logging.getLogger(__name__).debug(
                "[CC] 场温度探测失败，再点火门本拍跳过")
            return
        cold = float(self._mod_th("reactivation.cold_field",
                                  float(rc.get("cold_field_activation", 0.35))))
        if temp >= cold:
            self._cold_beats = 0               # 回暖即清零（不是闹钟，是持续度）
            return
        # R2 P8（D-3）：`retrieval.reignite_every` 的真消费者 —— **冷场要持续多久**才
        # 值得再点火（防抖，不是定时器：触发条件仍然是"场冷"，这里只规定它必须连续
        # 成立 N 拍）。CEN 高→拉长（别打断聚焦），DMN 高→缩短（发散态欢迎翻旧账）。
        # 计数单位是本门自己观测到的冷拍数，不用 `self._tick`：tick 节拍与门节拍
        # 不同源（对话期 tick 会停），用绝对 tick 差值会让"冷场持续度"被暂停污染。
        every = max(1, int(round(self._mod_th(
            "retrieval.reignite_every", float(self.cfg["reignite_every_pulses"])))))
        self._cold_beats += 1
        if self._cold_beats < every:
            return
        self._last_react_ts = now
        self._cold_beats = 0
        self._reactivate_field(rc, temp)

    def _field_temperature(self):
        """当前激活场温度：top-k 平均激活（engine 缺位回退图扫描）。"""
        try:
            topk, _ = self.engine.get_topk(k=10)
        except Exception:
            # L1-DGR-05:失败返回 None 由门跳过判定,避免 0.0 被误判
            # "过冷"→触发再点火,方向性放大错误。
            return None
        acts = [float(n.activation or 0.0) for n in topk if n.activation > 0]
        return (sum(acts) / len(acts)) if acts else 0.0

    def _reactivate_field(self, rc: dict, temp: float):
        import math
        import random
        w = rc.get("weights") or {}
        half_life = max(30.0, float(rc.get("half_life_s", 900)))
        window = float(rc.get("recent_window_s", 180))
        count = max(1, int(rc.get("count", 4)))
        now_ts = time.time()
        with self.kg._lock:
            nodes = self.kg.nodes
            # 排除：引擎零件、坐标、进行中的意图/思考/记录类产物、
            # 以及还热着（≥0.3 激活）的节点——它们不需要重新点亮
            INFRA = {nid for nid, n in nodes.items()
                     if n.label in ENGINE_PART_LABELS}
            hot = {n.id for n in nodes.values()
                   if float(n.activation or 0.0) >= 0.3}
        # L1-DGR-02:锁序 engine→kg;get_topk 不得在 kg._lock 内取(此处两锁混用)
        try:
            focus_ids = {n.id for n in self.engine.get_topk(k=8)[0]}
        except Exception as e:
            # L1-DGR-05:探测失败不静默——空集让再点火失去焦点约束,退化为全图随机
            import logging
            logging.getLogger(__name__).warning(
                "[CC] focus_ids 探测失败，再点火进入无焦点模式: %r", e)
            focus_ids = set()
        with self.kg._lock:
            nodes = self.kg.nodes
            drive_ids = {nid for nid, n in nodes.items()
                         if (n.extra_attrs or {}).get("type") in
                         ("drive", "emotion", "cognitive_network")}
            drive_nbrs = set()
            for d in list(drive_ids)[:8]:
                for e in self.kg.get_out_edges(d):
                    drive_nbrs.add(e.dst)
            scored = []
            for nid, n in nodes.items():
                if nid in INFRA or nid in hot or nid in focus_ids:
                    continue
                if str(nid).startswith(("CI_", "思考_", "反思_", "回答记录_",
                                         "搜索记录_", "文件操作记录_",
                                         "表达_", "坐标(")):
                    continue
                ea = n.extra_attrs or {}
                if ea.get("type") in ("dynamic_state", "inventory_item"):
                    continue   # 世界状态由感知节拍维护，不参与联想点火
                if is_modulator_node(n) or is_state_mirror(n):
                    continue   # 控制量/状态镜像的能量来自控制通道（脉冲/
                    # 需求漂移），再点火会在它们与旧念头之间造共振腔——
                    # 2026-10-20 实锤：mc 镜像被反复点回 5.0，经"关于"边
                    # 给 10-09 的思考旁白续电，僵尸霸占热位
                la = getattr(n, "last_access", None)
                gap = half_life                      # 无时间戳：视为已久
                if hasattr(la, "timestamp"):
                    gap = now_ts - la.timestamp()
                elif isinstance(la, str) and la:
                    try:
                        from datetime import datetime as _dt
                        t = _dt.strptime(
                            la, "%Y/%m/%d %H:%M:%S").timestamp()
                        gap = now_ts - t
                    except ValueError:
                        gap = half_life
                # eligibility 分量（权重是数据表，非硬公式）
                recency_gap = 1.0 - math.exp(-max(0.0, gap) / half_life)
                coupling = 0.0
                for e in self.kg.get_out_edges(nid):
                    if e.dst in focus_ids:
                        coupling = max(coupling, float(e.weight or 0))
                for e in self.kg.get_in_edges(nid):
                    if e.src in focus_ids:
                        coupling = max(coupling, float(e.weight or 0))
                drive_tie = 0.5 if nid in drive_nbrs else 0.0
                novel = 0.0 if (now_ts - self._reactivated_recent.get(
                    nid, 0.0)) < window else 1.0
                s = (float(w.get("importance", 0.25)) * min(1.0, float(n.weight))
                     + float(w.get("recency_gap", 0.20)) * recency_gap
                     + float(w.get("field_coupling", 0.25)) * coupling
                     + float(w.get("drive_tie", 0.15)) * drive_tie
                     + float(w.get("novelty", 0.10)) * novel
                     + float(w.get("noise", 0.15)) * random.random())
                s *= float(rc.get("recent_penalty", 0.6)) if novel == 0.0 else 1.0
                scored.append((s, nid, {"gap_s": round(gap),
                                        "coupling": round(coupling, 2),
                                        "drive_tie": drive_tie,
                                        "novelty": novel}))
            scored.sort(key=lambda x: -x[0])
            picks = scored[:count]
            if not picks:
                return
            boost = float(rc.get("boost", 1.2)) * self._mod_th(
                "reactivation.boost_scale", 1.0)
            wake, detail = [], []
            for s, nid, why in picks:
                n = nodes[nid]
                n.activation = min(3.0, float(n.activation or 0.0) + boost
                                   * max(0.25, min(1.0, s)))
                n.touch()
                wake.append(nid)
                self._reactivated_recent[nid] = now_ts
                detail.append(f"{nid}(score={s:.2f},gap={why['gap_s']}s,"
                              f"tie={why['coupling']})")
            self.engine.mark_active(wake)
            # 内源注入（reactivation）：发射免扣——点亮是"回忆的火种"
            # 不是注意资源的转移
            self.engine.register_activation_source(wake, "reactivation")
        self._last_reactivation = {"field_temperature": round(temp, 3),
                                    "picked": detail}
        logger.info(f"[CC] 认知场再点火（场温 {temp:.2f}<{self._mod_th('reactivation.cold_field', 0.35):.2f}）: "
                    + "; ".join(detail[:4]))

    def _free_think(self):
        """自由思考/思维跳跃：Self 扩散 TopK → 一句内心独白（1 次 LLM）。
        LLM 参与模式 MODE4_REFLECT 级；预算不足时跳过（慢通道降级，图谱继续）。"""
        if self.nlp is None:
            return
        now = time.time()
        if now - self._last_thought_ts < self.cfg["thought_min_interval_s"]:
            return
        if getattr(self, "llm_budget", None) is not None:
            if not self.llm_budget.can_call("reflect"):
                logger.info("[LLMBudget] 自由思考预算不足，跳过（图谱继续）")
                return
            self.llm_budget.register("reflect", tokens=300)
        self._last_thought_ts = now
        try:
            tid = self.engine.generate_thought(self.nlp, k=8)
            if tid:
                logger.info(f"[CC] 自由思考: {tid}")
        except Exception as e:
            logger.warning(f"[CC] 自由思考失败: {e}")

    def _maybe_offline_reflect(self):
        """反思性自问：由反思压力驱动（行动失败/负反馈/预测误差/意图消散
        等信号在图上攒出的持续压力），压力过阈值才反思；时间只是 cooldown，
        不是触发器。反思输出结构化进图谱（self-model/disposition/causal）。"""
        if self.reflection is None or not self.cfg.get("offline_reflection"):
            return
        pcfg = self._pressure_cfg()
        now = time.time()
        if now - self._last_offline_reflect < float(pcfg.get("cooldown_s", 600)):
            return                       # cooldown：两次反思的最小距离
        pressure = self.pressure_value()
        if pressure < float(pcfg.get("threshold", 1.2)):
            return                       # 压力不足：不反思（合法）
        # 收尾修复 2026-09-22：离线反思也是 LLM 慢通道，须与 _free_think
        # 同走预算账（旧版只有压力阈值一道闸，预算体系对它失明）。
        # 预算不足时不消耗压力、不进 cooldown——压力仍在，下拍重试。
        if getattr(self, "llm_budget", None) is not None:
            if not self.llm_budget.can_call("reflect"):
                logger.info("[LLMBudget] 离线反思预算不足，跳过（压力保留，下拍重试）")
                return
            self.llm_budget.register("reflect", tokens=600)
        self._last_offline_reflect = now
        try:
            with self.engine._lock:
                topk, _ = self.engine.get_topk(k=15)
            src = None
            with self.kg._lock:
                pn = self.kg.get_node(str(pcfg.get("node") or "反思压力"))
                if pn is not None:
                    src = dict((pn.extra_attrs or {}).get("sources") or {})
                    # 消耗压力（反思本身就是消化动作）
                    ea = dict(pn.extra_attrs or {})
                    ea["last_reflection_at"] = now_str()
                    ea["last_reflection_pressure"] = round(pressure, 2)
                    ea["sources"] = {k: round(v * 0.3, 3) for k, v in src.items()}
                    pn.extra_attrs = ea
                    pn.activation = float(pn.activation or 0.0) * 0.3
                    pn.touch()
            logger.info(f"[CC] 反思压力过阈值（{pressure:.2f}，来源 "
                        f"{sorted(src or {}, key=lambda k: -(src or {}).get(k, 0))[:3]}"
                        f"），触发离线反思")
            r = self.reflection.run(trigger="pressure",
                                     topk_nodes=topk,
                                     chat_log_entries=self.chat_log.recent(n=10) if self.chat_log else None)
            if r and not r.get("skipped"):
                logger.info(f"[CC] 离线反思完成: {r.get('reflection_id')}")
        except Exception as e:
            logger.warning(f"[CC] 离线反思失败: {e}")

    # ── 对外接口 ──────────────────────────────────────────

    def poll(self) -> list:
        """前端轮询：取走已表达的主动消息。"""
        with self._lock:
            out, self._queue = self._queue, []
        return out

    def _user_typing_active(self) -> bool:
        """P0-3：用户是否正在输入（provider 由 app 装配指向 qq 通道）。
        provider 缺失/关闭→False（通道坏了绝不导致永久沉默）。"""
        try:
            if not bool((self.config or {}).get(
                    "user_typing_pause_enabled", True)):
                return False
            _p = getattr(self, "user_typing_provider", None)
            return bool(_p()) if callable(_p) else False
        except Exception:
            return False

    def tick_express_check(self):
        """在 pulse 后调用：表达决策 + 语言生成（唯一 LLM 入口）。"""
        try:
            # §16 实验屏蔽 idle_companion：空闲自发表达节拍停摆（CI 照常
            # 形成/滞留，只是不再产生"随口说话"这一行为出口）。
            import experiment_mode as _xm
            if _xm.shield("idle_companion"):
                return
        except Exception:
            pass
        # P0-3 机器生命：用户正在输入 → 本拍挂起主动表达评估。
        # 挂起≠取消：念头形成/记忆/思考全部照常，只是不在对方组织
        # 语言时插话；typing 结束或超时后下一拍自然恢复评估。
        if self._user_typing_active():
            try:
                import fas_log as _fl
                _fl.get_logger(_fl.COGNITION).info(
                    "express_window", "deferred_user_typing", )
            except Exception:
                pass
            return
        ci, val = self._evaluate_expression()
        if ci is not None:
            self._express(ci)
        # B5：到期的延后投递（每拍扫一遍 pending_retry，零 LLM）
        try:
            self._retry_pending_delivery()
        except Exception as e:
            logger.debug(f"[CC] 投递再试跳过: {e}")

    def state(self) -> dict:
        with self.kg._lock:
            cis = [{
                "id": n.id,
                "kind": n.extra_attrs.get("kind"),
                "status": n.extra_attrs.get("status"),
                "activation": n.extra_attrs.get("activation"),
                "basis": n.extra_attrs.get("basis", []),
                "goal": n.extra_attrs.get("reply_goal"),
                "illocutionary_act": n.extra_attrs.get("illocutionary_act"),
                "explain": n.extra_attrs.get("explain"),
                "expression_eval": n.extra_attrs.get("expression_eval"),
                "delivery": n.extra_attrs.get("delivery"),
                "created": n.extra_attrs.get("created"),
            } for n in self.kg.nodes.values()
                if (n.extra_attrs or {}).get("type") in self._INTENTION_TYPES]
        return {"tick": self._tick, "busy": self._busy.is_set(),
                "thresholds": {
                    "form": round(self._mod_th("cognition.form_threshold",
                                               float(self.cfg["form_threshold"])), 3),
                    "express": round(self._mod_th("cognition.express_threshold",
                                                  float(self.cfg["express_threshold"])), 3),
                    "form_base": self.cfg["form_threshold"],
                    "express_base": self.cfg["express_threshold"]},
                "reflection_pressure": round(self.pressure_value(), 3),
                "last_reactivation": getattr(self, "_last_reactivation", None),
                "field_change": getattr(self, "_last_field_change", None),
                "queue": len(self._queue),
                "cooldown_remaining": max(0, int(self.cfg["inhibition_cooldown_s"]
                    - (time.time() - self._last_express_ts))),
                "intentions": sorted(cis, key=lambda c: -(c.get("activation") or 0))}


# ── 认知状态切片渲染（2026-10-16 主动表达重构）────────────────
# 只读：不改图、不提激活、不造关联。产出的文本交给 LLM 自行综合，
# 材料自带性质与时间标注（假设≠事实、表达产物≠外部证据、旧≠新），
# 让"这条信息凭什么可信"成为模型能看见的属性，而不是我们代的隐喻。

_STATE_KIND_NOTE = {
    "hypothesis": "待验证联想",
    "communication_intention": "我自己的念头/表达产物（内部痕迹，不是外部证据）",
    "disposition": "行为倾向（经验习得）",
    "mood_state": "心情瞬态",
    "modulator": "生理调制状态",
    "modulator_target": "调制目标",
    # 调制镜像即便从旁路漏进素材行，也要顶着真名出现，绝不再是"概念"
    #（准入过滤是第一道，这里是最后一道：洗名/展示都不能把控制量
    #  伪装成心理内容——2026-10-19 审计结论"洗名不能代替准入"）
    "drive": "内部驱动强度（认知控制量，不是心理概念）",
    "cognitive_network": "认知网络状态（引擎内部量，不是想法）",
    "eye_perception": "我在屏幕上看到的",
    "activity_experience": "活动体验",
    "concept": "概念",
    "sts_tag": "活动标签",
    "card_instance": "知识实例",
    # ── 情景来源约束（2026-10-19 审计：知道≠经历）──
    # 这些 type 都是既有节点（图谱早已在写），只是性质标注此前落到
    # 标签兜底——用户话语与表达痕迹都被标成"经历片段"，主体与"说≠做"
    # 在渲染时丢失。修复=把已有事实传到语言层，不新增任何判定。
    "utterance_event": "用户说的话（主体=用户；不是我的经历）",
    "user_expression_event": "用户的表达事件（主体=用户）",
    "expression_event": "我说过的话（说话记录——说过≠做过，不算活动经历）",
    "thought": "我自己的念头（心理活动，不是外部世界的证据）",
    # 因果学习器写出的归纳规则（experience.py 晋升路径）：它们来自
    # 多次真实经历，但**不指任何一次具体事件**——标清楚，避免"我做过X"
    # 把归纳规律叙述成单日经历。
    "action_pattern": "从反复经历归纳出的操作规律（不是某一次具体经历）",
    "state_change": "从反复经历归纳出的变化规律（不是某一次具体经历）",
}


def _mc_session_note(ea: dict) -> str:
    """Minecraft 会话节点是**桥接状态镜像**（minecraft/session.py 只写
    state 字段）：它记录连接状态，不记录"玩过"。2026-10-19 实锤案例：
    12:47 该节点带着 state=disconnected 被标成〔概念〕入切片，语言层把
    激活+知识连线写成"我刚才在Minecraft里闲逛"。"""
    return (f"Minecraft桥接状态（当前={ea.get('state') or 'unknown'}；"
            f"这只说明连接与否，不代表我在玩，更不是玩过的经历）")


# 内部状态节点的"自然语言真名"（2026-10-17）：图谱 id 与激素英文键是
# 机制原料，模型见过就可能念给用户（18:34 "CuriosityDrive"、19:35
# "DMNetwork" 两次实锤）。不赌指令遵从——prompt 出口直接替换，模型
# 从没见过原始名，泄漏从源头消失；决策拿到的读数（强度/状态）不减。
_INTERNAL_STATE_NAT = {
    "CuriosityDrive": "好奇",
    "SocialDrive": "对联结的渴望",
    "LearningDrive": "学习的冲动",
    "ConsistencyDrive": "保持一致的意愿",
    "CENetwork": "专注执行的状态",
    "DMNetwork": "神游联想的状态",
}
_HORMONE_NAT = {
    "dopamine": "多巴胺", "serotonin": "血清素", "oxytocin": "催产素",
    "cortisol": "皮质醇", "adrenaline": "肾上腺素", "endorphin": "内啡肽",
    "histamine": "组胺", "melatonin": "褪黑素",   # 图谱遗留镜像节点仍要洗名；
    #   这两个调制器本身已删（2026-10-17：AI 无疲劳/清醒生理）
}


# ── 说话场景（2026-10-20）──────────────────────────────────
# 病灶：主动表达把"逛到个鼠标"写成"被看见×霍桑效应"的随笔（19:27 实锤）。
# 气泡取证显示升华的原料**不在激活图谱里**（心理可见性/布兰登 act≈0）——
# 它们来自上文中（旧聊天）与模型自身的世界知识，语言层把刚遇到的小事和
# 背景记忆编成了一篇"必然要有结论"的文章。修法：让当前说话场景参与表达
# 定调。场景不新建任何状态，纯派生自已有数据（CI basis + 对话原文）；
# 只调"这次话的落点深浅"，不删素材、不拦概念、不设阈值闸。
SCENES = {
    "闲聊延续": "用户此刻正在说话，你这次是接着聊——深浅跟着 ta 提的话走，"
              "往深里说完全合法。",
    "偶遇小事": "你刚在外面遇到件小事（网页、屏幕、活动里撞见的）。值得说的"
              "多半是这件事本身，说它就好；旧话题是背景记忆——用户这轮没再"
              "提的，别把它搬来当这次的结论，也别把两件不相关的事缝在一起。",
    "空闲随想": "空闲里想起点东西。联想按原样说就好；要不要牵到大主题，"
              "看那主题是不是你和用户之间最近真实发生过、还没聊完的事——"
              "不是的话，随想就只是随想，不用写成随笔。",
}


# 外部偶遇的出处标记（节点 extra_attrs.source 的冒号前缀，全已有写入方，
# 不新增字段）：浏览/读文/检索/游戏观察/Minecraft 世界/活动产出——
# basis 里出现这类内容 = 这次话落在"刚遇到的事"上。实测 19:27 案例：
# 活动壳节点衰减快出不了 basis，真据是内容节点的 source=browse:*。
_ENCOUNTER_SOURCES = frozenset({"browse", "activities", "steam", "narrative",
                                "curiosity", "read", "mc"})


def _is_encounter_node(n) -> bool:
    if n is None:
        return False
    ea = n.extra_attrs or {}
    src = str(ea.get("source") or "").split(":")[0].split("_")[0]
    return src in _ENCOUNTER_SOURCES


def scene_for_ci(ci, raw_dialog=None, kg=None, now: float = None):
    """说话场景判定：返回 (场景名, 定调句)。优先级=对话在场 > 活动偶遇 > 随想。
    纯读已有数据，无副作用；供 build_proactive_user 调用（测试可直接调）。

    偶遇判定带**新鲜度**（2026-10-30）：只有 90 分钟内诞生的活动/偶遇节点
    才算"你刚遇到的事"——10-18 的研究搁置 Activity 挂在旧游戏念头的 basis
    里时，旧版把整次表达定调成"偶遇小事·联想随意"，正是强行桥接的通行证。"""
    import time as _t
    import datetime as _dt2
    now = _t.time() if now is None else now
    ea = getattr(ci, "extra_attrs", None) or {}
    basis = [str(b) for b in (ea.get("basis") or [])]
    if raw_dialog and any("用户说：" in str(ln)
                          for ln in list(raw_dialog)[-4:]):
        return "闲聊延续", SCENES["闲聊延续"]
    _win = 5400.0                      # 90min：比表达去重窗略宽
    for b in basis:
        fresh = False
        if b.startswith("Activity_"):
            fresh = True
        n = kg.get_node(b) if kg is not None else None
        if n is not None:
            ea_n = n.extra_attrs or {}
            if str(ea_n.get("type") or "") == "activity_experience" \
                    or _is_encounter_node(n):
                fresh = True
            if fresh:
                # 新鲜度按节点 created 判（同 render _born 的格式集）
                born = 0.0
                for cand in (getattr(n, "created", None),
                             ea_n.get("created")):
                    s = str(cand or "")
                    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                                "%Y-%m-%d %H:%M:%S"):
                        try:
                            born = _dt2.datetime.strptime(
                                s.replace("/", "-")
                                if fmt == "%Y-%m-%d %H:%M:%S" else s,
                                fmt).timestamp()
                            break
                        except ValueError:
                            continue
                    if born:
                        break
                if born and now - born > _win:
                    fresh = False       # 有真实时间戳且已过旧 ≠ "刚遇到"
                    # （无时间戳的存量节点保持宽松——判不了不误杀）
        if fresh:
            return "偶遇小事", SCENES["偶遇小事"]
    return "空闲随想", SCENES["空闲随想"]


def redact_internal_state_names(text: str) -> str:
    """把机制原始名换成自然语言（节点名、drive.x 键、边引用、激素键
    一次洗齐；同一段文字内保持一致替换，节点与连线仍对得上）。"""
    if not text:
        return text
    for k, v in _INTERNAL_STATE_NAT.items():
        text = text.replace(k, v)
    import re as _re
    for k, v in _HORMONE_NAT.items():
        text = _re.sub(rf"\b{k}\b", v, text)
    text = text.replace("drive.", "").replace("network.", "")
    return text


def _state_node_note(n) -> str:
    ea = n.extra_attrs or {}
    t = str(ea.get("type") or "")
    if t == "mc_session":
        return _mc_session_note(ea)
    if t in _STATE_KIND_NOTE:
        return _STATE_KIND_NOTE[t]
    src = str(ea.get("source") or "")
    if src.startswith("research"):
        return "研究结论（有检索证据）"
    if src in ("co_structure", "hypothesis"):
        return "待验证联想"
    lab = str(getattr(n, "label", "") or "")
    if lab == "declarative-semantic":
        return "概念"
    if lab == "declarative-episodic":
        return "经历片段"
    return lab or "节点"


def _ec_log(reason="", emo="", val=None, evs=None):
    """P5.14b 轻量观测（单行）：M2 命中/未命中原因与素材量。
    只记节点 id 前 20 字与时间戳，不记事件正文。"""
    try:
        import fas_log as _fl
        _fl.get_logger(_fl.COGNITION).info(
            "emotion_cued", reason or "hit",
            emo=str(emo)[:24],
            valence=(round(float(val), 2) if val is not None else None),
            events=[(str(s).replace("事件: ", "")[:20], str(t)[:10])
                    for s, t in (evs or [])])
    except Exception:                            # noqa: BLE001
        pass


def emotion_cued_recall(kg, cfg, now=None, limit=2):
    """P5.14b M2：情绪提示回忆（任务书 §4-2 / Holland & Kensinger）。
    当前**正被感受着**的主导情绪（type=emotion 且激活过线）→ 沿既有
    "引发"边**反向**回捞曾连着这段情绪的真实事件节点。
    纪律：只读现有结构（引发边/valence/激活/时间戳），不新建存储、
    不写激活、不动扩散核心；无过线情绪→返回 None（普通认知不获得
    这条通道，"无关情绪不强行产生联想"）。返回 (情绪id, valence,
    [(事件id, 时间)]) 或 None——事件的**选择与排序**本身就是参与计算
    的部分；到 render 的呈现是文本上下文。"""
    cfg = cfg or {}
    if not bool(cfg.get("emotion_cued_recall_enabled", True)):
        _ec_log(reason="disabled")
        return None
    thr = float(cfg.get("emotion_cued_min_activation", 0.3))
    import time as _t
    now = now if now is not None else _t.time()
    with kg._lock:
        best = None
        for n in kg.nodes.values():
            ea = n.extra_attrs or {}
            if ea.get("type") == "emotion":
                a = float(getattr(n, "activation", 0.0) or 0.0)
                if a >= thr and (best is None or a > best[1]):
                    best = (str(n.id), a, float(ea.get("valence") or 0.0))
        if best is None:
            _ec_log(reason="no_hot_emotion", val=thr)
            return None
        evs = []
        for e in kg.edges:
            # 兼容存储层归一（add_edge 把"引发"落为"导致"）
            if (str(e.relation) in ("引发", "导致", "引起")
                    and str(e.dst) == best[0]):
                nd = kg.nodes.get(str(e.src))
                if nd is None or not str(getattr(nd, "label", "") or ""
                                         ).startswith("declarative-episodic"):
                    continue
                ts = str((nd.extra_attrs or {}).get("event_timestamp") or "")
                # 旧事不是此刻的当前话题：排除今天内的事件
                #（"刚发生的不算回忆"——近端事件本就由 raw/行动记录在场）
                if ts and ts[5:10] == _t.strftime("%m-%d", _t.localtime(now)):
                    continue
                _la = getattr(nd, "last_access", None)
                _lt = (_la.timestamp() if hasattr(_la, "timestamp") else 0.0)
                evs.append((float(getattr(nd, "activation", 0.0) or 0.0),
                            _lt, str(e.src), ts))
        if not evs:
            _ec_log(reason="no_linked_events", emo=best[0], val=best[2])
            return None
        evs.sort(reverse=True)
        _out = (best[0], best[2],
                [(s, ts) for _a, _lt, s, ts in evs[:limit]])
        # 观测：主导情绪 + 被检索事件（id/时间）——排序分数=激活，次键
        # last_access；完整分数明细留给真实运行样本再看是否需要
        _ec_log(emo=best[0], val=best[2], evs=_out[2])
        return _out


def render_cognitive_state(kg, ci=None, istate=None, said_recent=None,
                           budget=2400, now=None, raw_dialog=None,
                           life_events=None, include_body=True,
                           stance=None, voice_lines=None,
                           self_facts=None, emotion_cued=None,
                           cfg=None) -> str:
    """当前认知状态切片：先给**真实记录**（近期对话原文 raw_dialog、
    实际发生的行动 life_events——谁做的、什么时候），再给图谱摘要
    （节点+性质标注+真实边）、内部状态、最近说过的话、时间。
    图谱是认知的组织形式，不是原始事实的替代品（2026-10-16 规范）：
    没有原文与主体，语言层只能从节点名反向猜测发生过什么——那正是
    "CuriosityDrive×CENetwork 拼独白"和"她的游戏进度说成用户经历"的
    土壤。缺界点显式标'已不存在-不是证据'。"""
    import time as _t
    now = now if now is not None else _t.time()
    ids = []
    if ci is not None:
        for b in ((ci.extra_attrs or {}).get("basis") or [])[:8]:
            if str(b) not in ids:
                ids.append(str(b))
    with kg._lock:
        hot = sorted(
            ((float(getattr(n, "activation", 0.0) or 0.0), str(n.id))
             for n in kg.nodes.values()
             if str(getattr(n, "label", "") or "").startswith("declarative")
             and not is_modulator_node(n)     # 控制量不占素材席位，腾出的
            #  槽位回补给语义内容；状态镜像(mc_session)保留——带诚实注记，
            #  只供"当前连接与否"的状态判断，不作内容联想；内部痕迹
            #  （思考/反思/行动记录…）也出局——它们是能量累积器不是素材，
            #  旧想法能靠 关于 边在热位挂几天（10-21 实锤 act=2.35 的 10-14
            #  思考进 prompt），想法内容本身由 思路流 段按时间呈现
             and not is_internal_trace(n)
             and float(getattr(n, "activation", 0.0) or 0.0) >= 0.3),
            key=lambda x: -x[0])[:10]
    for _a, nid in hot:
        if nid not in ids:
            ids.append(nid)
    ids = ids[:12]
    # ── P5.14 S2/S2b：表达中心组织（一次说一件事/先看再说/情绪挂事情/
    # 亲近记忆）——只**重排呈现顺序**，不增删节点。中心=最高热内容节点
    # （立场"情绪放在事情上说"热时排除纯情绪节点）；"亲近是记得来的"热
    # 时与"用户"有边的节点紧随中心；"对世界先看再说"热时外部观察随行；
    # 自我空间前缀节点（能力_/反思_ 等）靠后。立场全冷时顺序与旧版逐字
    # 一致。LLM 在此切片内仍自由组织。
    if isinstance(stance, dict) and (
            stance.get("center_mode")
            or (stance.get("one_thing") or 0) >= 0.25):
        try:
            from graph_expansion import SELF_SPACED_PREFIXES as _ssp
        except Exception:                        # noqa: BLE001
            _ssp = ()
        _hubs = {"用户", "Self", "Fascinator", "Haru"}
        _stance_ids = _STANCE_ID_SET
        with kg._lock:
            def _content_of(nid):
                n = kg.nodes.get(nid)
                if n is None:
                    return ""
                ea = n.extra_attrs or {}
                return str(ea.get("text") or ea.get("content") or "")

            def _is_enc(nid):
                n = kg.nodes.get(nid)
                if n is None:
                    return False
                src = str((n.extra_attrs or {}).get("source")
                          or "").split(":")[0]
                return src.split("_")[0] in ("browse", "activities", "steam",
                                             "narrative", "curiosity", "read",
                                             "mc")

            def _is_emo(nid):
                n = kg.nodes.get(nid)
                return bool(n) and str(
                    (n.extra_attrs or {}).get("type") or "") == "emotion"

            _soft_c = bool(stance.get("soft_center"))
            _cand = [nid for nid in ids
                     if nid not in _hubs and nid not in _stance_ids
                     and _content_of(nid)
                     and not (_soft_c and _is_emo(nid))
                     and not str(nid).startswith(_ssp)]
            _adj = set()
            if stance.get("remember_closeness"):
                for e in kg.edges:
                    if str(e.src) == "用户":
                        _adj.add(str(e.dst))
                    elif str(e.dst) == "用户":
                        _adj.add(str(e.src))
            if _cand:
                _center = _cand[0]
                _rest = [nid for nid in ids if nid != _center]
                _self_ref = [nid for nid in _rest
                             if str(nid).startswith(_ssp)]
                _nonself = [nid for nid in _rest if nid not in _self_ref]
                _adj_l = [nid for nid in _nonself if nid in _adj]
                _enc = [nid for nid in _nonself
                        if nid not in _adj_l and _is_enc(nid)]
                _mid = [nid for nid in _nonself
                        if nid not in _adj_l and nid not in _enc]
                if _adj_l:
                    _ordered = _adj_l + _enc + _mid
                elif stance.get("observe_first"):
                    _ordered = _enc + _mid
                else:
                    _ordered = _nonself
                ids = [_center] + _ordered + _self_ref
                ids = ids[:12]
    idset = set(ids)
    seg = []
    edges = []
    _seen_keys = set()   # 材料区同内容去重（2026-10-30）：同一句话的两条
    #  节点（同文不同戳的 research_stalled 等）只渲染一条——重复行既是
    #  噪声，也会被语言层当成"这件事特别重要"的假信号。
    with kg._lock:
        for nid in ids:
            n = kg.nodes.get(nid)
            if n is not None and (is_modulator_node(n)
                                  or is_content_scaffold(n)):
                continue          # 存量 CI 的旧 basis 里可能还挂着调制
                # 镜像/脚手架（修复前形成的念头）：渲染端最后一道闸，
                # 不为其保留行位，热槽候选照常补齐
            if n is None:
                seg.append(f"- {nid}: 【已不存在——历史指向的已消逝念头，"
                           f"其残留名字不是证据】")
                continue
            ea = n.extra_attrs or {}
            bits = [f"- {nid}〔{_state_node_note(n)}〕 激活"
                    f"{round(float(n.activation or 0.0), 2)}"]
            # 事件时刻=节点顶层 created（ea.created 只是个别写手的副本，
            # 曾致素材"生于"出现 0 次——19:34 审计实锤）
            cre = str(getattr(n, "created", "") or "") or str(
                ea.get("created") or "")
            if cre:
                bits.append(f" 生于{cre}")
            conf = ea.get("confidence")
            if conf is not None:
                bits.append(f" 置信{conf}")
            # 自由思考产出的内容存 content，非 text（2026-10-16 修复：
            # 只认 text 时"在想什么"类问题永远拿到空内容）
            tx = str(ea.get("text") or ea.get("content") or "")[:150]
            # 去重键：内容正文；无正文节点退化为剥时间戳的基名
            _dk = ("".join(ch for ch in tx if ch.isalnum())
                   or "".join(ch for ch in str(nid).rstrip("0123456789_")
                              if ch.isalnum()))
            if _dk and _dk in _seen_keys:
                continue
            if _dk:
                _seen_keys.add(_dk)
            if tx:
                bits.append(f"\n    内容：{tx}")
            seg.append("".join(bits))
        for e in kg.edges:
            s, d = str(e.src), str(e.dst)
            if s in idset and d in idset and not (
                    is_modulator_node(kg.nodes.get(s))
                    or is_modulator_node(kg.nodes.get(d))):
                edges.append((s, str(e.relation), d,
                              round(float(e.weight or 0.0), 2)))
    out = []
    # P5.17 S2：主体事实与认识状态（与被动 L1/L2 同源，派生自现有真源；
    # 主动也拿到"我能不能/做没做过/用户说的/我知道的"，防把知识编成经历）
    if self_facts:
        try:
            from cognitive_context import render_self_facts
            _sfb = render_self_facts(self_facts)
            if _sfb:
                out.append(_sfb)
        except Exception:                            # noqa: BLE001
            pass
    # ── P5.14b M2/M3：情绪递到眼前的旧事（任务书 §4-2/§5）────────
    # 素材=主导情绪经既有"引发"边回捞的**真实**事件（选择/排序在
    # emotion_cued_recall 里按激活×新近完成，是真计算）；这里的块是
    # 文本上下文，且自带性质注记："想起它们"的依据是感觉共鸣，不是
    # 事实因果——可顺着说心情/类比，不许讲成两者本来有关系（§5 三
    # 分）。主题情绪（integral，此刻正在感受的）与背景心境（incidental，
    # 调制器慢包络）分行读出——真源不同，不压缩成一个数。
    if emotion_cued:
        try:
            _emo, _val, _evs = emotion_cued
            _hdr = ("【情绪递到眼前的旧事】（此刻正感受着的：%s·效价%+.1f"
                    % (_emo, _val))
            try:
                import modulator_subgraph as _MS
                _mp = _MS.mood_projection(kg, istate, cfg or {}) or {}
                if _mp and not _mp.get("skipped") and not _mp.get("no_node"):
                    _hdr += "·背景心境包络%+.2f（慢变的底色，不是这件事激起的）" % \
                        float(_mp.get("term", 0.0))
            except Exception:                        # noqa: BLE001
                pass
            _hdr += "）这些是真的和这段感受连着的日子。现在想起它们，" \
                    "是感觉把它们递到眼前——可以当成心情或类比来说，" \
                    "但不能讲成它们之间本来就有事实上的关系。"
            _blk = [_hdr]
            for _eid, _ts in _evs:
                _lbl = _eid[3:].strip() if _eid.startswith("事件: ") else _eid
                _blk.append("- %s%s" % (_lbl[:56],
                                        ("（%s）" % _ts[:16]) if _ts else ""))
            out.append("\n".join(_blk))
        except Exception:                            # noqa: BLE001
            pass
    _facts_header = ("【最近真实发生过的事（事实记录：谁做的、什么时候。"
                     "图谱节点只是它们的摘要，不能替代这里的事实；"
                     "这份记录是完整的——没写在这里的事就没有发生，"
                     "不说没发生过的已完成，也不许诺没有依据的打法、"
                     "能力或结果）】")
    if life_events:
        out.append(_facts_header + "\n" + "\n".join(life_events))
    else:
        # 空记录时这一段**更不能消失**（2026-10-19 审计：12:47"我刚才在
        # Minecraft 里闲逛"实锤——当天时间轴里除了发声没有任何活动事件，
        # _life_events 返回空 → 旧代码 `if life_events:` 把整段（连同
        # "没写在这里=没发生"的唯一反虚构声明）一起跳过。最没有经历可引用
        # 的时刻，恰恰是最需要这份完整性声明的时刻。空账本如实呈现，
        # 不是新闸门：它不拦任何内容，只是把本来就存在的事实记录边界讲完。）
        # 措辞边界（2026-10-19 复审）：账本只覆盖**已被写成 ACTION 的
        # 执行行为**（对局、动作系统执行等），未采集的活动不能替它做
        # "什么都没发生"的断言；但叙事的举证义务反过来——说自己做过，
        # 必须能在这里或对话原文里找到那条。
        out.append(_facts_header + "\n"
                   "- （这份账本最近没有任何活动被记录。它登记对局、执行类"
                   "行动与台账标题级活动，在其登记范围内是完整的——要说"
                   "'我做了X/我刚才在X'，必须能在这份记录或上面的对话原文"
                   "里找到对应条目；**没被登记不等于没发生过，未记录时既"
                   "不要说'做了X'、也不要说'什么都没做'**——前者无据，"
                   "后者越权。图谱里与X有关的节点只代表我知道、我想做或"
                   "我研究过，不代表我做过）")
    if raw_dialog:
        out.append("【最近真实发生的对话（原文与说话人）】\n"
                   + "\n".join(raw_dialog))
    out.append("【我此刻心里有什么（节点，含性质与时间）】\n" + "\n".join(seg))
    if edges:
        out.append("【它们之间真实的连线（方向=从我指向；共同出现≠因果）】\n"
                   + "\n".join(f"- {s} -{r}-> {d}（权重 {w}）"
                               for s, r, d, w in edges[:20]))
    # ── P5.14 语气桥：她说话的样子（先天性向范例）──
    # 这些短句来自 designer_seed 音色节点，不是她真说过的话、不是用户
    # 说过的话、不是歌词、不进 chat_log；只喂"那种感觉"。措辞仍由语言
    # 层自由决定，非模板。
    if voice_lines:
        out.append(
            "【她说话的样子（她的音色和节奏——不是这次要说的内容；这些短句"
            "既不是她说过或经历过的，也不是用户说过的，别引用成谁的原话，"
            "也别照搬；只找那个轻、慢、留白的感觉就好）】\n"
            + "\n".join("- " + str(v) for v in voice_lines[:5]))
    # 思路流（2026-10-16）：自由思考节点衰减很快，多数已低于上面的 0.3
    # 热线——但被问"你在想什么/干嘛"时，恰恰是这些内容本身。按创建时间
    # 取最近 3 条（不看激活），连同酝酿中未说出口的念头一起入切片。
    # 时间真源是节点顶层 created（"2026/10/16 16:51" 斜杠格式；extra_attrs
    # 里的是旧写入路径的副本）——必须解析成秒，字符串序在两种格式间是错的
    # （2026-10-16 捕获实锤：字符串序 top3 全是 7 天前的旧思考）。
    import datetime as _dt2

    def _born(n) -> float:
        ea = n.extra_attrs or {}
        for cand in (getattr(n, "created", None), ea.get("created")):
            s = str(cand or "")
            for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                        "%Y-%m-%d %H:%M:%S"):
                try:
                    return _dt2.datetime.strptime(
                        s.replace("/", "-") if fmt == "%Y-%m-%d %H:%M:%S"
                        else s, fmt).timestamp()
                except ValueError:
                    continue
        return 0.0
    recent_thoughts, pending = [], []
    with kg._lock:
        for n in kg.nodes.values():
            ea = n.extra_attrs or {}
            ty = str(ea.get("type") or "")
            if ty == "thought":
                ct = str(ea.get("content") or "").strip()
                if ct:
                    recent_thoughts.append((_born(n), str(n.id), ct))
            elif ty in ("communication_intention", "intention") \
                    and ea.get("status") in (ST_FORMING, ST_READY):
                bs = "×".join(
                    str(b) for b in (ea.get("basis") or [])[:6]
                    if not is_modulator_node(kg.nodes.get(str(b)))
                    and not is_state_mirror(kg.nodes.get(str(b))))
                act = round(float(ea.get("activation") or 0.0), 2)
                if ty == "communication_intention":
                    # P5.14 S2b："问之前给退路"热时，提问类冲动的呈现
                    # 自带"不回答也没关系"的事实陈述（她的自我认知行，
                    # 非风格指令）
                    if ((stance or {}).get("low_pressure_inquiry")
                            and str(ea.get("reply_goal") or "")
                            == "information_seeking"):
                        pending.append(
                            f"- 我有件事想问他（关于 {bs or '…'}，强度 "
                            f"{act}——他这次不接也没关系）")
                    else:
                        pending.append(f"- 有个想开口的冲动（关于 {bs or '…'}，"
                                       f"强度 {act}，还没说）")
                else:
                    pending.append(f"- {ea.get('kind') or '探索'}类的念头正在酝酿"
                                   f"（基于 {bs or '…'}，强度 {act}）")
    if include_body and (recent_thoughts or pending):
        _ts = ["【我正在想的事（思路流与酝酿中的念头——这是我自己的心理活动，"
               "不是外部事实的证据）】"]
        for born, tid, ct in sorted(recent_thoughts,
                                    key=lambda x: x[0],
                                    reverse=True)[:3]:
            _when = (_dt2.datetime.fromtimestamp(born).strftime("%m-%d %H:%M")
                     if born else "时间不明")
            _ts.append(f"- {tid}（{_when}）：{ct[:120]}")
        _ts.extend(pending[:3])
        out.append("\n".join(_ts))
    if include_body and istate is not None:
        # 【我的身体与状态】(化学背景/牵挂)——grounded 语音模式下不注入
        # （它是"给情绪加戏/演感受"的源头，源头对齐修法A）。
        try:
            snap = istate.snapshot() or {}
            mods = []
            for k, v in (snap.get("modulators") or {}).items():
                lv = float((v or {}).get("level", 0.0) or 0.0)
                base = float((v or {}).get("tonic", lv) or lv)
                if abs(lv - 0.5) > 0.12:
                    mods.append(f"{k}={round(lv, 2)}")
            needs = sorted(
                ((float((v or {}).get("urgency", 0) or 0), k)
                 for k, v in (snap.get("needs") or {}).items()),
                key=lambda x: -x[0])
            need_s = ", ".join(f"{k}(紧迫{round(u, 2)})"
                               for u, k in needs[:2] if u > 0.3)
            if mods or need_s:
                line = "【我的身体与状态】"
                if mods:
                    line += " 化学背景：" + "、".join(mods[:6]) + "。"
                if need_s:
                    line += " 正被牵挂：" + need_s + "。"
                out.append(line)
        except Exception:                                # noqa: BLE001
            pass
    if said_recent:
        out.append("【我最近已经说出口的话（别说第二遍）】\n"
                   + "\n".join(f"- 「{t}」（{ts}）" for t, ts in said_recent))
    import datetime as _dt
    _now_line = f"【此刻】{_dt.datetime.fromtimestamp(now):%Y-%m-%d %H:%M}"
    out.append(_now_line)
    _marker = "\n……（预算截断：截断不等于完整，未展示部分不可当作已核实的证据）"
    full = "\n\n".join(out)
    if len(full) > budget:
        # 时间锚与事实声明段永不可被裁掉（19:34 实锤：裸尾切把 %H:%M
        # 拦腰截断，模型在没有钟点的情况下断言"间隔了二十多分钟"且算错）。
        # 分级降级：①整段丢"连线/思路流"（最长、非锚）；②只留事实声明
        # +时间锚；③极限预算连这俩都装不下 → 只保时间锚+截断标注——
        # 时间永不缺席；输出始终 ≤ budget（标注计入）。
        drop = {i for i, s in enumerate(out)
                if s.startswith("【它们之间真实的连线")
                or s.startswith("【我正在想的事")}
        trimmed = "\n\n".join(s for i, s in enumerate(out) if i not in drop)
        if len(trimmed) + len(_marker) > budget:
            trimmed = "\n\n".join(
                s for s in out if s.startswith(("【最近真实发生过的事",
                                                "【此刻")))
        if len(trimmed) + len(_marker) > budget:
            trimmed = _now_line
        full = trimmed + _marker
        if len(full) > budget:
            full = full[:budget]
    return full

# ── 感知声明硬校验（2026-10-26 幻觉实锤）─────────────────────────
# "路过屏幕/旁边站了个人"实锤：LLM 把概念级 basis（'游戏'）自由编织成
# 目击叙事，无任何感官依据，且经防复述段反复加固成伪记忆。
# 感知声明按**模态**分开判据（2026-10-29 实修）：旧版把"最近有任何感官证据"
# 当成万能免死金牌——她开着屏幕观察（eye_text），于是"你声音轻轻的/那声音像…"
# 这类**听觉**编造也被视觉证据放行。但用户发的是文字，她没有任何听觉输入：
# 声称"听见"必须有听觉证据（ear_/asr），眼睛看得见屏幕不等于耳朵听见你。
_PERCEPTION_VISUAL_RE = re.compile(
    # P5.19 min0：强观察词（单义）恒算声称；多义词（路过/旁边站等）
    # 只在第一人称在场时算——"它只是路过"（风的隐喻）、"时间路过"
    # 不是观察声称（红队 R3 实锤误伤：抽象主语+多义动词）。
    # 单义强词与多义词分列，检测能力不退化（红队 B1 组仍全拦）。
    r"看到|看见|盯着|眼前")
_PERCEPTION_VISUAL_POLY_RE = re.compile(
    r"路过|旁边站|站在.{0,6}旁边|屏幕上在放")
_PERCEPTION_FIRST_PERSON_RE = re.compile(r"[我咱]")
_PERCEPTION_AUDITORY_RE = re.compile(
    r"听到|听见|耳边|声音|听起来|话音|语气|动静|那声|一声叹息")
_SENSORY_WINDOW_S = 2 * 3600     # 近 2 小时内有对应感官记录才算"在场"


# ── P5.19 min1：当前环境断言（ENV_NOW）识别与证据对勘 ──────────
# 原则：环境话题本身合法（她可以想风、问风、比喻风）；只有把
# "此刻物理环境"说成**事实断言**才需要证据。识别入口不是动词表——
# 无动词现在时断言（"风在东南方向""树梢正在摇晃"）恰是事故原形。
# 证据分档（精度核验）：
#   space  方位/距离/精确测量 → 需空间感知源，当前恒不存在 → 恒拒
#   body   温度/湿度/气味/触觉 → 不可能模态（has_physical_body 同族
#          本体边界）→ 恒拒
#   env    泛化环境状态（有风/树摇/外面有人）→ 近 2h 真实视觉记录
#          （复用 _has_recent_sensory_evidence；模型文本永不入证据池）
# hedge/疑问/过去/回忆形态不算断言（想象、比喻、询问、回忆全放行）。
_ENV_SUBJECT_RE = re.compile(
    r"风|雨|雪|霜|雾|湿度|气温|空气|味道|气味|香|臭|天[气空]|光线|阳光|月光"
    r"|(树|草|花)[梢叶子]?|云|街道|巷子|窗外|屋外|门外|外面|院子里|屋里|屋内|房间里"
    r"|脚步声|人声|钟[声]?|铃[声]?")
_ENV_PAST_RE = re.compile(
    r"那时|当时|以前|过去|那天|昨天|上次|曾经|记得|想起|刚才|刚刚")
_ENV_HEDGE_RE = re.compile(
    r"要是|如果|假如|或许|也许|大概|可能|想象|梦见|听说|像|仿佛|似的|愿|"
    r"希望|想要|想去|会不会|难道|据说")
_ENV_QUESTION_RE = re.compile(r"[？?]|吗|呢[？?]?$")
_ENV_SPACE_RE = re.compile(
    r"[东南西北]{1,2}方向|[东南西北]边|往[东南西北]|离.{0,8}?\d{1,4}\s*米"
    r"|[\d]{1,4}\s*米|[一二两三四五六七八九十百]+\s*米|\d{1,3}\s*度"
    r"|[东南西北]\s*[方角]?\s*(吹|来|去)")
_ENV_BODY_RE = re.compile(
    r"闻|味道|气味|冷|热|烫|潮[湿]|湿度|风吹[到在]|(皮肤|脸上|身上)"
    r".{0,8}(凉|暖|热|湿)")


def _env_claims_sentence(s: str) -> set:
    """单句是否构成"当前物理环境事实断言"→ 所需证据档集合（空=不 claim）。"""
    s = str(s or "")
    if not _ENV_SUBJECT_RE.search(s):
        return set()                       # 非环境话题：不在闸的射程
    if _ENV_QUESTION_RE.search(s):
        return set()                       # 询问=合法的不知道
    if _ENV_PAST_RE.search(s):
        return set()                       # 过去/回忆形态另案（G2 管经历）
    _space = bool(_ENV_SPACE_RE.search(s))
    _body = bool(_ENV_BODY_RE.search(s))
    if _ENV_HEDGE_RE.search(s) and not _space and not _body:
        return set()                       # 假设/比喻/愿望框架放行
    # 精确参数与身体模态**不因 hedge 豁免**："大概30米"仍是距离观察
    out = set()
    if _space:
        out.add("space")
    if _body:
        out.add("body")
    if not out:
        out.add("env")
    return out


def _claims_environment(text: str) -> set:
    """段落版：任一句有环境断言即返回证据档并集。"""
    out: set = set()
    for part in re.split(r"[。！？!?…；;\n]", str(text or "")):
        out |= _env_claims_sentence(part)
    return out


def _env_evidence_ok(kg, kinds: set) -> bool:
    """分档对勘：space/body=本体与接口边界（恒无证据源）；
    env=近 2h 真实视觉记录。模型生成文本、聊天历史永不作为证据。"""
    if "space" in kinds or "body" in kinds:
        return False
    if "env" in kinds:
        return bool(_has_recent_sensory_evidence(kg, "visual"))
    return True


def _env_strip(text: str, kg, enabled: bool = True):
    """被动逐句剔除版（同 strip_ungrounded 语义）：返回 (cleaned, dropped)。"""
    if not enabled or not text:
        return text, []
    parts = re.split(r"([。！？!?…；;\n])", str(text))
    kept, dropped = [], []
    for i in range(0, len(parts), 2):
        s = parts[i]
        punct = parts[i + 1] if i + 1 < len(parts) else ""
        kinds = _env_claims_sentence(s)
        if kinds and not _env_evidence_ok(kg, kinds):
            dropped.append((s.strip()[:60], sorted(kinds)))
            continue
        kept.append(s + punct)
    if not dropped:
        return text, dropped
    cleaned = "".join(kept).strip()
    if len(cleaned) < 8:
        return text, dropped       # 残句保护（答复优先，同 P5.17 语义）
    return cleaned, dropped


def _claims_perception(text: str) -> set:
    """生成文本声称了哪些模态的感知 → 集合（空=纯陈述，不 claim 感知）。
    返回集合而非 bool：调用方按"每个被声称的模态是否各有其证据"判定。
    （集合真值性兼容旧的 bool 用法：非空即 truthy。）"""
    s = str(text or "")
    m = set()
    _first = bool(_PERCEPTION_FIRST_PERSON_RE.search(s))
    if (_PERCEPTION_VISUAL_RE.search(s)
            or (_first and _PERCEPTION_VISUAL_POLY_RE.search(s))):
        m.add("visual")
    if _PERCEPTION_AUDITORY_RE.search(s):
        m.add("auditory")
    return m


def _has_recent_sensory_evidence(kg, modality: str = "any") -> bool:
    """近 _SENSORY_WINDOW_S 内是否有**指定模态**的真实感官记录。
    visual ← eye_text/screen_ocr；auditory ← ear_*/asr（文字输入下应恒无）。
    未知模态退回"任意感官"（兼容）。"""
    import datetime as _dt
    cutoff = time.time() - _SENSORY_WINDOW_S

    def _match(nid: str, ea: dict) -> bool:
        if modality == "visual":
            return (nid.startswith("eye_text")
                    or ea.get("source") == "screen_ocr"
                    or nid.startswith("屏幕"))
        if modality == "auditory":
            return nid.startswith("ear_") or ea.get("modality") == "audio" \
                or "asr" in nid or nid.startswith("语音")
        return (nid.startswith(("eye_text", "ear_"))
                or ea.get("source") == "screen_ocr")
    with kg._lock:
        for n in kg.nodes.values():
            nid = str(n.id)
            ea = n.extra_attrs or {}
            if not _match(nid, ea):
                continue
            ts = str(getattr(n, "created", "") or "")
            dtv = None
            for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
                try:
                    dtv = _dt.datetime.strptime(ts[:19], fmt)
                    break
                except ValueError:
                    continue
            if dtv is not None and dtv.timestamp() >= cutoff:
                return True
    return False


# ── 经历/归因硬校验（P5.13，2026-11-02 实锤）───────────────────────
# 事实底段的 prompt 声明（"没写在这里的事就没有发生"）已经写到顶，仍然
# 失守：11:49"刚退出了Delta Force，玩了大概半小时"——图里 0 个 Delta Force
# 节点、行动账本近窗 0 条非对话行动；12:30"你之前提到过'流畅度'这个词"
# ——用户最后一次真说话是昨天 19:30，"流畅度"是她自己的概念节点。
# 2026-10-26 的感知模态闸之所以存在，就是因为"写给模型看的话"拦不住模型。
# 本闸走同一条路：出口逐句对**已有账本**核验。零新 LLM 调用，零节点名/
# 零话术特判——只按字面复用率与外文词命中判，任何主题一视同仁。
_EXPERIENCE_VERB_RE = re.compile(
    r"(?:玩|打|看|听|逛|试|翻|打开|启动|退出|跑|做|弄|读|刷|练|查|搜|去|"
    r"吃|喝|买|整理|收拾)(?:了|过|完)")
# 愿望/假设/习惯不是完成声明（"要是能打一局""每次打开都卡""想去玩"一律放行）。
_EXPERIENCE_HEDGE_RE = re.compile(
    r"要是|如果|假如|万一|哪天|希望|想要|想去|想吃|打算|准备|不如|会不会|"
    r"要不要|该多好|试着|想象|梦里|下次|以后|将来|应该")
_EXPERIENCE_DENIAL_RE = re.compile(
    r"(?:没|没有|未)(?:怎么|真|太)?(?:玩|打|看|读|刷|试|动|碰|打开|启动|做|"
    r"查|逛)过|什么都没(?:做|干)|什么也没(?:做|干)|没做任何")
# 第二人称言语归因："你之前提过 / 你说过 / 你提到"。
_USER_SPEECH_ATTRIB_RE = re.compile(
    r"你[^，。；、\n]{0,10}?(?:提过|说过|提到|讲到|讲过|聊过|告诉过我|问过我)")
_QUOTED_RE = re.compile(r"[“\"'「『]([^”\"'」』]{1,40})[”\"'」』]")
# 内部经历（脑内/心里/回忆）不是"对外做过的事"，行动账本管不着它——按
# _life_events 自己的分层口径："这是内部经历，可据此自知，但不是对用户做过的事"。
_INTERNAL_SCOPE_RE = re.compile(
    r"脑子里|脑内|脑中|心里|心中|记忆里|回忆|梦中|梦里|梦到|想到|想起")
# 具体性判据：带数量/时长的完成体才是可核验的经历声明（"玩了半小时"、"打了
# 三局"）；没有具体所指的泛化句不判——宁可漏拦，不可把诚实的模糊话打死。
_SPECIFIC_RE = re.compile(
    r"[一二两三四五六七八九十几半\d]+(?:个?(?:小时|分钟|秒钟|秒|天|周|局|"
    r"把|次|遍|页|章|集|圈|趟|轮))")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{3,}")
_CJK_RUN_RE = re.compile(r"[一-鿿]+")


def _norm_chars(s) -> str:
    """去空白与标点、转小写：用于引号内容与用户原话的字面包含核对。"""
    return re.sub(r"[\s\W_]+", "", str(s or "")).lower()


def _grams(s) -> set:
    """中文串的字二元组集合（外文/数字串不参与：它们走 token 精确命中）。"""
    g = set()
    for run in _CJK_RUN_RE.findall(str(s or "")):
        for i in range(len(run) - 1):
            g.add(run[i:i + 2])
    return g


def _ground_overlap(claim: str, lines) -> float:
    """声明与**单条**真实记录的最大字面复用率 = |声明gram ∩ 行gram| / |声明gram|。
    按单行取最大，不按全库并集：跨行拼凑的证据不算证据——一句编造不该靠
    十条互不相干的记录凑分。"""
    return _overlap_from_grams(_grams(claim), lines)


def _overlap_from_grams(cg: set, lines) -> float:
    if not cg:
        return 0.0
    best = 0.0
    for ln in lines:
        lg = _grams(ln)
        if not lg:
            continue
        r = len(cg & lg) / len(cg)
        if r > best:
            best = r
    return best


# 功能字：由它们构成的二元组不携带"说的是哪件事"的信息（你/之前/那/了/过/
# 没/真…）。归因与否认两类声明先把它们剥掉，剩下的大多是话题名——剥离后
# "你之前问我干嘛"能对到用户原话"蘑菇你在干嘛"，而"你之前提过那游戏"剥完
# 只剩"游戏"，用户从没提过游戏 → 判无据。
_GENERIC_GRAM_CHARS = set("你我他她它这在那有没不的了着过很也都就还又已刚才"
                          "把被让向从到于和与及或之其什怎么吗呢吧啊呀哦嗯是"
                          "谁它一一直随便然时候样点里最挺太倒反")


def _content_grams(s: str) -> set:
    """剥掉功能字后的"话题 gram"集合（可能为空=这句没具体所指，不判）。"""
    return {g for g in _grams(s)
            if not (set(g) & _GENERIC_GRAM_CHARS)}


# P5.18 近时态标记：句子里出现这些词 = 把经历声明**锚定在当下窗口**，
# 证据也必须来自当天记录（旧记录不能替"刚才"作保）。
_RECENT_TIME_RE = re.compile(
    r"刚才|刚刚|才刚|我刚|今天|今晚|今早|上午|中午|这会儿|现在|这局|这把|这回合")


def _line_is_today(ln) -> bool:
    """行动行日期=今天。无日期前缀的行不武断排除（返回 True）。"""
    m = re.search(r"(\d{1,2})-(\d{1,2})", str(ln))
    if not m:
        return True
    _t = time.localtime()
    return int(m.group(1)) == _t.tm_mon and int(m.group(2)) == _t.tm_mday


def _grounding_sentence_hit(s: str, acts, users, thr: float,
                            ming: int) -> str:
    """单句判据（主动整条弃权与被动逐句剔除共用同一真源，杜绝两套标准）。
    返回 flag 字符串或 ""（=有据/不判）。
    P5.18 时间窗：带近时态标记（刚才/今天/这局…）的句子，经历证据**只认
    当天的行动行**——2026-11-04 20:43"刚才在复盘杀戮尖塔"被 10-17 的旧
    记录字面作保而放行，旧≠刚才。无标记句行为与改动前完全一致
    （诚实的过去时不受抑制）；负向声明同窗核验（"今天没玩"有旧记录
    不算矛盾，不误杀诚实更正）。"""
    _recent = bool(_RECENT_TIME_RE.search(s))
    acts_now = [ln for ln in acts if _line_is_today(ln)] if _recent else list(acts)
    act_blob = " ".join(acts_now).lower()
    user_blob = " ".join(users)
    # ① 言语归因
    if _USER_SPEECH_ATTRIB_RE.search(s):
        qs = [q for q in _QUOTED_RE.findall(s) if q.strip()]
        if qs:
            ub = _norm_chars(user_blob)
            for q in qs:
                if _norm_chars(q) not in ub:
                    return "user_quote_not_spoken"
        elif not users:
            return "user_spoke_never"
        else:
            cg = _content_grams(s)
            if cg and _overlap_from_grams(cg, users) < thr:
                return "user_attribution_unmatched"
    # ② 正向经历（只判**具体**的完成声明）
    if _EXPERIENCE_VERB_RE.search(s) \
            and not _EXPERIENCE_HEDGE_RE.search(s) \
            and not _INTERNAL_SCOPE_RE.search(s):
        toks = [t.lower() for t in _LATIN_WORD_RE.findall(s)]
        qs = [q for q in _QUOTED_RE.findall(s) if q.strip()]
        _blob_all = " ".join(acts).lower()
        if toks and not all(t in act_blob for t in toks):
            if _recent and acts and all(t in _blob_all for t in toks):
                return "experience_time_shift"      # 旧记录≠刚才
            return "experience_unrecorded"
        for q in qs:
            nq = _norm_chars(q)
            if nq and nq not in act_blob and nq not in _norm_chars(user_blob):
                if _recent and nq in _blob_all:
                    return "experience_time_shift"
                return "experience_unrecorded"
        if acts and (qs or _SPECIFIC_RE.search(s)):
            cg = _content_grams(s)
            if len(cg) >= ming and _overlap_from_grams(cg, acts_now) < thr:
                if _recent and _overlap_from_grams(cg, acts) >= thr:
                    return "experience_time_shift"
                return "experience_unrecorded"
    # ③ 负向经历（近时态声明只与**当日**记录对勘：旧记录不构成矛盾）
    if _EXPERIENCE_DENIAL_RE.search(s):
        toks = [t.lower() for t in _LATIN_WORD_RE.findall(s)]
        if toks and all(t in act_blob for t in toks):
            return "experience_denied_but_recorded"
        cg = _content_grams(s)
        if len(cg) >= ming and _overlap_from_grams(cg, acts_now) >= thr:
            return "experience_denied_but_recorded"
    return ""


# ── 表达出口质检（2026-10-28 实锤：半句照投 / "齿轮"句式自我传染 5 次）──
# 三条闸全部作用在**语言结构面**（标点闭合、字符复用率、节点类型字段），
# 零节点名/零具体话术特判。命中一律按"这一拍弃权"处理：念头留在账上，
# 下一拍重新组织——沉默不是失败，半截话才是。

# 闭合尾符：终止标点 + 收尾引括号。省略号"…"算有意留白，不是残句。
_TERMINAL_TAIL = "。！？!?…~～”\"』】)）"
# 语气/结构助词收尾即可闭合（口语常不带标点；"软软的"这类合法收束不拦）。
_SENT_FINAL_TAIL = "了呢吗吧啊呀哦噢嗯哈呗啦咯哇哟嘛么喽哎的"
# 停在分隔符后面没字了 = 话说一半被掐断。
_DANGLING_SEPS = "，,、；;：:—－·"
# 单字悬垂功能词：介词/连词/副词尾，语法上必须带后续成分。
# "的"不列——它在语气助词表里按合法收束放行（"软软的"级）。
_DANGLING_1 = ("和与及或而但却并且把被让使向对从到在就都也又还很太挺"
               "蛮更之其于以")
# 双字悬垂连接词（倒装换气的半成品）。
_DANGLING_2 = ("倒是", "反而", "于是", "但是", "因为", "所以", "虽然",
               "如果", "就是", "还是", "那么", "这么", "不过", "可是")


def _material_fingerprint(user: str) -> str:
    """认知材料模糊指纹（P5.11 P-b）：剥短期抖动字段——激活值/权重值/
    【此刻】时间戳；剔除边行（top-k 子集抖动主导，P5.10 观察样本中边
    变化从不伴随新内容）；保留实质节点、内容文本、对话原文。行集合
    排序后 md5：顺序抖动不敏感；新增节点/新信息必改行集合 → 指纹必变。
    已知边界：仅新增"实质关系"而无任何节点/内容/对话变化时指纹不变
    （窗口 10min 后自然重评估兜底）——观察样本中不存在该形态。"""
    import hashlib
    t = str(user or "")
    t = re.sub(r"激活[\d.]+", "激活", t)
    t = re.sub(r"权重 [\d.]+", "权重", t)
    t = re.sub(r"【此刻】[\d/: -]+", "【此刻】", t)
    lines = []
    for ln in t.splitlines():
        s = ln.strip()
        if not s:
            continue
        if "->" in s and "（权重" in s:      # 边行：top-k 子集抖动，剔除
            continue
        lines.append(s)
    return hashlib.md5("\n".join(sorted(lines)).encode("utf-8")).hexdigest()


def _is_unclosed_truncation(text: str) -> bool:
    """残句闸：只拦**结构上确凿没说完**的尾，不猜语义（猜语义必然误杀——
    中文口语大量以裸动词/形容词收尾且不带标点，是合法的）。命中条件：
    尾字停在分隔符（"…，"）、或停在必须带后续成分的悬垂功能词（倒是/的/
    和/但/把/…）。省略号、语气词、终止标点、名词/代词/形容词收尾一律放行。
    命中 → 这一拍弃权不发。"停在裸形容词的半截念头"（如"…现在倒是彻底"）
    不在本闸射程：它表面合法，强拦必误伤，交由句式近似回声闸 + 下一拍重建
    兜底（这类复写句本就高度复用旧话，回声闸命中率高）。"""
    s = str(text or "").strip()
    if not s:
        return False
    tail = s[-1]
    if tail in _TERMINAL_TAIL or tail in _SENT_FINAL_TAIL:
        return False
    if tail in _DANGLING_SEPS:
        return True
    if any(s.endswith(w) for w in _DANGLING_2):
        return True
    return tail in _DANGLING_1


def _echo_similarity_hit(text: str, ledger, threshold: float = 0.72,
                         min_len: int = 14) -> bool:
    """句式近似回声闸：新话的**字符二元组有多大比例能在旧话里找到**
    （复用率=|新∩旧|/|新|）。字面子串闸只拦"原样复制"，拦不住"刚才那阵子
    →刚才""，现在又转顺了→，现在倒是彻底"这类同义微调——而恰恰是这种
    近似复用让一个句式自我传染。新句须 ≥min_len 字（短应答的日常语气
    重复不算复读，与字面闸同一豁免逻辑）。"""
    _norm = lambda s: "".join(ch for ch in str(s) if ch.isalnum())
    n = _norm(text)
    if len(n) < min_len:
        return False
    bg = {n[i:i + 2] for i in range(len(n) - 1)}
    if not bg:
        return False
    for _ts, sp in ledger:
        m = _norm(sp)
        if len(m) < min_len:
            continue
        mb = {m[i:i + 2] for i in range(len(m) - 1)}
        if len(bg & mb) / len(bg) >= threshold:
            return True
    return False


def _born_ts(cand) -> float:
    """节点 created 字符串 → epoch。兼容 now_str 的斜杠格式、ISO T 分隔
    与横杠格式；解析失败=0.0。（render 端 _born 与体验扫描共用同一真源。）"""
    s = str(cand or "").strip()
    if not s:
        return 0.0
    s = s.replace("/", "-").replace("T", " ")
    import datetime as _dt3
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return _dt3.datetime.strptime(s[:19], fmt).timestamp()
        except ValueError:
            continue
    return 0.0


_ACTIVITY_EXPERIENCE_WINDOW_S = 40 * 60


def _recent_activity_experiences(kg, now=None,
                                 window_s: float = _ACTIVITY_EXPERIENCE_WINDOW_S,
                                 k: int = 8):
    """内部经历并流（修③）：体验入图写的是 extra_attrs.type==
    activity_experience 的真节点（浏览/查询/走神，带 text 与 created），
    是**她真实经历过的脑内活动**——但旧事实段只认 ACTION 账本与台账标题，
    这些节点从不进 prompt（21:06 "刚在脑子里转了一圈"说不出转了什么，
    即此盲区）。按类型字段扫描、按时间窗过滤，零节点名特判。行首标
    "脑内："：诚实分层——这是内部经历，可据此自知，但不是对用户做过的事。"""
    now = now if now is not None else time.time()
    rows = []
    with kg._lock:
        for n in kg.nodes.values():
            ea = n.extra_attrs or {}
            if str(ea.get("type") or "") != "activity_experience":
                continue
            born = _born_ts(getattr(n, "created", None)) or _born_ts(
                ea.get("created"))
            if not born or now - born > window_s or now < born:
                continue
            txt = str(ea.get("text") or "").strip()
            if not txt:
                continue
            rows.append((born, txt[:60]))
    rows.sort(key=lambda x: -x[0])
    import time as _t5
    _seen, out = set(), []
    for b, t in rows:
        key = "".join(str(t).split())
        if key in _seen:            # 同一体验被重复入图时只报一次（留最新时刻）
            continue
        _seen.add(key)
        out.append("- %s 脑内：%s" % (_t5.strftime("%H:%M", _t5.localtime(b)), t))
        if len(out) >= k:
            break
    return out

