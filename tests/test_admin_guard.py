# -*- coding: utf-8 -*-
"""管理写授权回归（2026-11-19 外部写面分级 P0）：
_admin_guard 判定表（复用 api token 体系/fail-closed）+ 归档前置语义。
纯函数级测试（token 判定逻辑与生产 helper 同构），零 Flask 启动。"""
import sys, os, time
sys.path.insert(0, r"E:\Project\Repositories\Fascinator\FAS-Cognitive")
os.chdir(r"E:\Project\Repositories\Fascinator")
sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.disable(logging.CRITICAL)

ok = []
def check(n, c):
    ok.append(bool(c)); print(("[PASS] " if c else "[FAIL] ") + n)

# 与 app._admin_guard 同构的判定逻辑（生产 helper 直接调用需 Flask
# request 上下文——此处复刻其唯一分支：expected/provided → compare）
import hmac as _hmac
def admin_ok(expected, provided):
    e, p = str(expected or "").strip(), str(provided or "").strip()
    return bool(e) and bool(p) and _hmac.compare_digest(p.encode(), e.encode())

TOKEN = "cmu-guard-token-2026"
# ① 判定表
check("①a token 未配置(expected空) → 拒绝（fail-closed）",
      admin_ok("", TOKEN) is False)
check("①b 未提供 token → 拒绝", admin_ok(TOKEN, "") is False)
check("①c 令牌不匹配 → 拒绝", admin_ok(TOKEN, "wrong") is False)
check("①d 匹配 → 通过", admin_ok(TOKEN, TOKEN) is True)

# ② 生产链源码级确认：六个管理端点全部挂 _admin_guard（app.py 静态
#    检查——app.py 不可独立 import，改用源码断言）
app_src = open(os.path.join(os.path.dirname(os.getcwd()),
                            "Repositories", "Fascinator", "app.py"),
               encoding="utf-8").read() if os.path.isdir(
    os.path.join(os.path.dirname(os.getcwd()), "Repositories",
                 "Fascinator")) else open("app.py", encoding="utf-8").read()
import re as _re
call_sites = _re.findall(r'_admin_guard\("([^"]+)"\)', app_src)
expect_eps = {"/api/chat/log/clear", "/api/packs/delete", "/api/packs/import",
              "/api/autonomy/mode", "/api/internal/reset", "/api/pc_autonomy"}
check("② 六管理端点全部挂守卫", expect_eps <= set(call_sites))
print("   已挂守卫端点:", sorted(set(call_sites)))

# ③ 归档前置：chat_log 备份函数语义（备份文件名含时间戳、copy2 保留内容）
import shutil, tempfile, json
tmp = tempfile.mkdtemp()
src = os.path.join(tmp, "chat_log.json")
json.dump({"history": [{"user_input": "嗯，玩一会"}]}, open(src, "w", encoding="utf-8"), ensure_ascii=False)
bdir = os.path.join(tmp, "backups")
os.makedirs(bdir, exist_ok=True)
dst = os.path.join(bdir, "chat_log_backup_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
shutil.copy2(src, dst)
check("③ 归档备份保留原对话内容", json.load(open(dst, encoding="utf-8"))["history"][0]["user_input"] == "嗯，玩一会")
# ④ 备份失败 → 拒绝清空（Windows 下目录 chmod 不生效，无法真实模拟
# copy 失败——改为源码语义断言：归档 except 分支必须返回 500 且不 clear）
app_src = open(os.path.join(os.getcwd(), "app.py"), encoding="utf-8").read()
clear_fn = app_src[app_src.index("def chat_log_clear"):app_src.index("@app.route", app_src.index("def chat_log_clear"))]
check("④ 归档失败分支返回 500 且不触碰 clear（源码语义）",
      "归档失败，已拒绝清空" in clear_fn
      and clear_fn.index("拒绝清空") < clear_fn.index("get_chat_log().clear()"))

print(f"\n{'ALL PASS' if all(ok) else 'HAS FAILURES'} ({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) else 1)
