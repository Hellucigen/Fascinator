# -*- coding: utf-8 -*-
"""R4 吞错留痕回归（2026-11-19）：
① activities_state 写/载失败可观测（A 类治理）
② api token 三级优先级纯函数（P0.2 抽取）
零生产写入（tmpdir）。"""
import sys, os, time, tempfile, json
sys.path.insert(0, r"E:\Project\Repositories\Fascinator")
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging

records = []
class Cap(logging.Handler):
    def emit(self, rec):
        records.append((rec.levelname, rec.getMessage()))
logging.getLogger().addHandler(Cap())
logging.getLogger("activities").setLevel(logging.DEBUG)
import activities as _A

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

TMP = tempfile.mkdtemp()
bad_path = os.path.join(TMP, "state.json")

# ① 写入失败 → error 留痕（A 类：不再静默）
n0 = len([r for r in records if r[0] == "ERROR"])
_A._state_path = lambda: bad_path
os.chmod(bad_path, 0o000) if os.name != "nt" else None
# Windows 模拟：路径指向不存在的深层目录
_A._state_path = lambda: os.path.join(TMP, "no_such_dir", "state.json")
_A._save_state({"browse": {"novelty_discount": 0.5}})
n1 = len([r for r in records if r[0] == "ERROR"])
check("① _save_state 失败 → ERROR 留痕（不再静默）", n1 > n0)

# ② 加载失败 → error 留痕 + 回落空态（不炸主路）
_A._state_path = lambda: os.path.join(TMP, "no_such_dir", "state.json")
n2 = len([r for r in records if r[0] == "ERROR"])
loaded = _A._load_state()
n3 = len([r for r in records if r[0] == "ERROR"])
check("② _load_state 失败 → error 留痕 + 回落空态", loaded == {} and n3 > n2)

# ③ 正常写载往返不受治理影响
_A._state_path = lambda: os.path.join(TMP, "state.json")
_A._save_state({"browse": {"novelty_discount": 0.5}})
back = _A._load_state()
check("③ 正常写载往返无损", back.get("browse", {}).get("novelty_discount") == 0.5)

# ④ api token 三级优先级（P0.2 纯函数抽取）
from config_store import resolve_api_token
tmp2 = tempfile.mkdtemp()
tok_file = os.path.join(tmp2, "api_token.json")
json.dump({"token": "file-token"}, open(tok_file, "w", encoding="utf-8"))
r1 = resolve_api_token({"api_token": "cfg-token"}, "env-token", tok_file)
check("④a config 热键优先", r1 == "cfg-token")
r2 = resolve_api_token({}, "env-token", tok_file)
check("④b env 次之", r2 == "env-token")
r3 = resolve_api_token({}, "", tok_file)
check("④c 文件兜底", r3 == "file-token")
r4 = resolve_api_token({}, "", os.path.join(tmp2, "none.json"))
check("④d 三层全空 → 空串（guard fail-closed 依赖）", r4 == "")

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
